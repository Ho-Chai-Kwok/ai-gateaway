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
from app.providers import ProviderError, build_provider
from app.router import pick_route
from app.settings import settings

logger = logging.getLogger(__name__)

r = redis.Redis.from_url(settings.redis_url, decode_responses=True)

bucket = TokenBucket(r, settings.bucket_capacity, settings.refill_per_sec)
cache = ResponseCache(r, settings.cache_ttl_seconds)
provider = build_provider(settings)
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
    model: str
    cached: bool
    tokens_used: int
    tokens_left: int


@app.get("/health")
def health():
    return {"status": "ok", "redis": r.ping()}


@app.post("/chat")
def chat(req: ChatRequest, user_id: Annotated[str, Depends(current_user)]) -> ChatResponse:
    # 1. Pick the model
    size, max_tokens = pick_route(req.prompt)
    model = provider.models[size]

    # 2. A cached answer costs nothing
    cached = cache.get(model, req.prompt)
    if cached is not None:
        _, left = bucket.consume(user_id, 0)
        return ChatResponse(reply=cached, model=model, cached=True, tokens_used=0, tokens_left=left)

    # 3. Reserve for the worst case: about 4 characters per prompt token,
    #    100 for hidden tokens the provider adds, and the longest reply allowed
    reserve = len(req.prompt) // 4 + 100 + max_tokens
    allowed, _ = bucket.consume(user_id, reserve)
    if not allowed:
        raise HTTPException(status_code=429, detail="Token limit reached")

    # 4. Call the LLM
    try:
        text, used, finished = provider.generate(req.prompt, model, max_tokens)
    except ProviderError:
        logger.exception("LLM call failed")
        bucket.refund(user_id, reserve)
        raise HTTPException(status_code=502, detail="Upstream LLM error")

    # 5. Settle the bill and save complete answers only
    left = bucket.refund(user_id, max(0, reserve - used))
    if finished and text:
        cache.set(model, req.prompt, text)
    return ChatResponse(reply=text, model=model, cached=False, tokens_used=used, tokens_left=left)
