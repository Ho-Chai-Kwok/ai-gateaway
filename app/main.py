import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response, Security
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from redis.asyncio import BlockingConnectionPool, Redis

from app.auth import Account, ApiKeys
from app.cache import ResponseCache
from app.limiter import TokenBucket
from app.logs import request_id, setup_logging
from app.metrics import LATENCY, REQUESTS, TOKENS
from app.plans import PLANS, PlanName
from app.providers import ProviderError, build_provider, generate_with_fallback
from app.router import pick_route
from app.settings import settings
from app.usage import Usage

setup_logging()
logger = logging.getLogger(__name__)

# When every connection is busy, requests wait for one instead of failing
r = Redis.from_pool(
    BlockingConnectionPool.from_url(settings.redis_url, max_connections=50, decode_responses=True)
)

buckets = {
    name: TokenBucket(r, plan.tokens_per_hour, plan.tokens_per_hour / 3600)
    for name, plan in PLANS.items()
}
cache = ResponseCache(r, settings.cache_ttl_seconds)
providers = [
    build_provider(name, settings) for name in [settings.llm_provider, *settings.llm_fallbacks]
]
primary = providers[0]
api_keys = ApiKeys(r)
usage = Usage(r)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.demo_api_key:
        await api_keys.add(settings.demo_api_key, "demo", "free")
    yield
    await r.aclose()


app = FastAPI(title="AI Gateway", lifespan=lifespan)


@app.middleware("http")
async def observe(request: Request, call_next):
    start = time.perf_counter()
    request_id.set(uuid.uuid4().hex)
    status = 500  # what the client gets if call_next raises
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id.get()
        return response
    finally:
        # The route's own path, so a scanner's random URLs share one label
        route = request.scope.get("route")
        path = route.path if route else "unmatched"
        seconds = time.perf_counter() - start
        REQUESTS.labels(path, status).inc()
        LATENCY.labels(path).observe(seconds)
        if path not in ("/health", "/metrics"):  # polled every few seconds
            fields = {
                "method": request.method,
                "path": path,
                "status": status,
                "duration_ms": round(seconds * 1000, 1),
            }
            logger.info("request", extra={"fields": fields})


api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def current_account(api_key: Annotated[str | None, Security(api_key_header)]) -> Account:
    account = await api_keys.find(api_key)
    if account is None:
        raise HTTPException(status_code=401, detail="Missing or unknown API key")
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


class ChatRequest(BaseModel):
    prompt: str


class ChatResponse(BaseModel):
    reply: str
    provider: str
    model: str
    cached: bool
    tokens_used: int
    tokens_left: int


class UsageResponse(BaseModel):
    name: str
    plan: PlanName
    tokens_per_hour: int
    tokens_left: int
    total_requests: int
    total_tokens_used: int


@app.get("/health")
async def health():
    return {"status": "ok", "redis": await r.ping()}


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/usage")
async def get_usage(account: CurrentAccount) -> UsageResponse:
    _, left = await buckets[account.plan].consume(account.id, 0)
    requests, tokens = await usage.totals(account.id)
    return UsageResponse(
        name=account.name,
        plan=account.plan,
        tokens_per_hour=PLANS[account.plan].tokens_per_hour,
        tokens_left=left,
        total_requests=requests,
        total_tokens_used=tokens,
    )


def log_chat(account: Account, provider: str, model: str, cached: bool, tokens: int):
    # Never the prompt, the reply or the API key: those are private
    fields = {
        "key_name": account.name,
        "plan": account.plan,
        "provider": provider,
        "model": model,
        "cached": cached,
        "tokens_used": tokens,
    }
    logger.info("chat answered", extra={"fields": fields})


@app.post("/chat")
async def chat(req: ChatRequest, account: CurrentAccount) -> ChatResponse:
    bucket = buckets[account.plan]

    # 1. Pick a small or large model
    size, max_tokens = pick_route(req.prompt)

    # 2. A cached answer costs nothing
    model = primary.models[size]
    cached = await cache.get(model, req.prompt)
    if cached is not None:
        _, left = await bucket.consume(account.id, 0)
        await usage.record(account.id, 0)
        log_chat(account, primary.name, model, cached=True, tokens=0)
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
    allowed, _ = await bucket.consume(account.id, reserve)
    if not allowed:
        raise HTTPException(status_code=429, detail="Token limit reached")

    # 4. Call the LLM, falling back to the next provider if one fails
    try:
        provider, result = await generate_with_fallback(providers, req.prompt, size, max_tokens)
    except ProviderError as e:
        logger.exception("LLM call failed")
        await bucket.refund(account.id, reserve)
        raise HTTPException(status_code=502, detail="Upstream LLM error") from e

    # 5. Settle the bill. Save complete answers only, and only from the primary
    #    provider, so a fallback's answer is not served after the primary recovers.
    left = await bucket.settle(account.id, reserve, result.tokens_used)
    await usage.record(account.id, result.tokens_used)
    TOKENS.labels(account.name, account.plan).inc(result.tokens_used)
    log_chat(account, provider.name, provider.models[size], cached=False, tokens=result.tokens_used)
    if result.finished and result.text and provider is primary:
        await cache.set(model, req.prompt, result.text)
    return ChatResponse(
        reply=result.text,
        provider=provider.name,
        model=provider.models[size],
        cached=False,
        tokens_used=result.tokens_used,
        tokens_left=left,
    )
