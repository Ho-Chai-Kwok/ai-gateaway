import logging
from contextlib import asynccontextmanager
from typing import Annotated

import redis
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from app.auth import ApiKeys
from app.cache import ResponseCache
from app.limiter import TokenBucket
from app.providers import ProviderError, build_provider, generate_with_fallback
from app.router import pick_route
from app.settings import settings

logger = logging.getLogger(__name__)

r = redis.Redis.from_url(settings.redis_url, decode_responses=True)

bucket = TokenBucket(r, settings.bucket_capacity, settings.refill_per_sec)
cache = ResponseCache(r, settings.cache_ttl_seconds)
providers = [
    build_provider(name, settings) for name in [settings.llm_provider, *settings.llm_fallbacks]
]
primary = providers[0]
api_keys = ApiKeys(r)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.demo_api_key:
        api_keys.add(settings.demo_api_key, "demo")
    yield


app = FastAPI(title="AI Gateway", lifespan=lifespan)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def current_user(api_key: Annotated[str | None, Security(api_key_header)]) -> str:
    return api_keys.user_for(api_key)


class ChatRequest(BaseModel):
    prompt: str


class ChatResponse(BaseModel):
    reply: str
    provider: str
    model: str
    cached: bool
    tokens_used: int
    tokens_left: int


@app.get("/health")
def health():
    return {"status": "ok", "redis": r.ping()}


@app.post("/chat")
def chat(req: ChatRequest, user_id: Annotated[str, Depends(current_user)]) -> ChatResponse:
    # 1. Pick a small or large model
    size, max_tokens = pick_route(req.prompt)

    # 2. A cached answer costs nothing
    model = primary.models[size]
    cached = cache.get(model, req.prompt)
    if cached is not None:
        _, left = bucket.consume(user_id, 0)
        return ChatResponse(
            reply=cached,
            provider=primary.name,
            model=model,
            cached=True,
            tokens_used=0,
            tokens_left=left,
        )

    # 3. Reserve for the worst case: about 3 bytes per prompt token (this also
    #    fits languages such as Chinese, at 3 bytes a character), 100 for hidden
    #    tokens the provider adds, and the longest reply allowed
    reserve = len(req.prompt.encode()) // 3 + 100 + max_tokens
    allowed, _ = bucket.consume(user_id, reserve)
    if not allowed:
        raise HTTPException(status_code=429, detail="Token limit reached")

    # 4. Call the LLM, falling back to the next provider if one fails
    try:
        provider, result = generate_with_fallback(providers, req.prompt, size, max_tokens)
    except ProviderError as e:
        logger.exception("LLM call failed")
        bucket.refund(user_id, reserve)
        raise HTTPException(status_code=502, detail="Upstream LLM error") from e

    # 5. Settle the bill. Save complete answers only, and only from the primary
    #    provider, so a fallback's answer is not served after the primary recovers.
    left = bucket.settle(user_id, reserve, result.tokens_used)
    if result.finished and result.text and provider is primary:
        cache.set(model, req.prompt, result.text)
    return ChatResponse(
        reply=result.text,
        provider=provider.name,
        model=provider.models[size],
        cached=False,
        tokens_used=result.tokens_used,
        tokens_left=left,
    )
