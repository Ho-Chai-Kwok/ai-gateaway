import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, NamedTuple

import anyio
from fastapi import Depends, FastAPI, HTTPException, Response, Security
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from redis.asyncio import BlockingConnectionPool, Redis

from app.auth import Account, ApiKeys
from app.cache import ResponseCache
from app.limiter import TokenBucket
from app.logs import setup_logging
from app.metrics import PROVIDER_ERRORS, TOKENS
from app.middleware import ObserveRequests
from app.plans import PLANS, PlanName
from app.providers import (
    Done,
    LLMResult,
    Pieces,
    Provider,
    ProviderError,
    build_provider,
    with_fallback,
)
from app.router import Size, pick_route
from app.settings import settings
from app.streaming import EventStream, sse
from app.usage import Usage

setup_logging()
logger = logging.getLogger(__name__)

# When all 200 connections are busy, requests wait for one instead of failing
r = Redis.from_pool(
    BlockingConnectionPool.from_url(settings.redis_url, max_connections=200, decode_responses=True)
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


app.add_middleware(ObserveRequests)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def current_account(api_key: Annotated[str | None, Security(api_key_header)]) -> Account:
    account = await api_keys.find(api_key)
    if account is None:
        raise HTTPException(status_code=401, detail="Missing or unknown API key")
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


class ChatRequest(BaseModel):
    prompt: str
    stream: bool = False


class ChatSummary(BaseModel):
    provider: str
    model: str
    cached: bool
    tokens_used: int
    tokens_left: int


class ChatResponse(ChatSummary):
    reply: str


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


def worst_case(prompt: str, reply_tokens: int) -> int:
    """The most a call could cost: about 3 bytes per prompt token (this also fits
    languages such as Chinese, at 3 bytes a character), 100 for hidden tokens the
    provider adds, and the reply."""
    return len(prompt.encode()) // 3 + 100 + reply_tokens


def log_chat(account: Account, chat: ChatSummary):
    # Never the prompt, the reply or the API key: those are private
    fields = {
        "key_name": account.name,
        "plan": account.plan,
        "provider": chat.provider,
        "model": chat.model,
        "cached": chat.cached,
        "tokens_used": chat.tokens_used,
    }
    logger.info("chat answered", extra={"fields": fields})


class Call(NamedTuple):
    """One prompt on its way to a provider, with its tokens already reserved."""

    account: Account
    prompt: str
    size: Size
    reserved: int

    async def refund(self) -> None:
        await buckets[self.account.plan].refund(self.account.id, self.reserved)

    async def settle(self, provider: Provider, result: LLMResult) -> ChatSummary:
        """Charge the real cost, give back the rest, and cache the answer.

        Only complete answers are cached, and only from the primary provider, so a
        fallback's answer is not served after the primary recovers.
        """
        account, used = self.account, result.tokens_used
        left = await buckets[account.plan].settle(account.id, self.reserved, used)
        await usage.record(account.id, used)
        TOKENS.labels(account.name, account.plan).inc(used)
        model = provider.models[self.size]
        if result.finished and result.text and provider is primary:
            await cache.set(model, self.prompt, result.text)
        summary = ChatSummary(
            provider=provider.name, model=model, cached=False, tokens_used=used, tokens_left=left
        )
        log_chat(account, summary)
        return summary


class StreamedReply:
    """Passes a provider's reply on piece by piece, and settles the bill at the end."""

    def __init__(self, call: Call, provider: Provider, first: str | Done, rest: Pieces):
        self.call = call
        self.provider = provider
        self.first = first
        self.rest = rest
        self.text = ""
        self.settled = False

    async def settle(self, done: Done) -> ChatSummary:
        self.settled = True
        # If the client hangs up now, the bill is still settled
        with anyio.CancelScope(shield=True):
            return await self.call.settle(self.provider, LLMResult(self.text, *done))

    async def events(self) -> AsyncIterator[str]:
        try:
            piece = self.first
            while not isinstance(piece, Done):
                self.text += piece
                yield sse("text", {"text": piece})
                piece = await anext(self.rest)
            yield sse("done", (await self.settle(piece)).model_dump())
        except ProviderError:
            # Too late for a fallback: the client already has half a reply
            PROVIDER_ERRORS.labels(self.provider.name).inc()
            logger.exception("LLM call failed while streaming")
            yield sse("error", {"detail": "Upstream LLM error"})

    async def close(self) -> None:
        try:
            await self.rest.aclose()  # stops the provider if it is still writing
        finally:
            if not self.settled:
                # Cut short, so the real cost is unknown. Charge for the prompt and the
                # text so far, by the same careful estimate as the reservation.
                estimate = worst_case(self.call.prompt + self.text, 0)
                await self.settle(Done(min(estimate, self.call.reserved), finished=False))


async def cached_events(reply: str, summary: ChatSummary) -> AsyncIterator[str]:
    yield sse("text", {"text": reply})
    yield sse("done", summary.model_dump())


@app.post(
    "/chat",
    response_model=ChatResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "JSON, or a stream"}},
)
async def chat(req: ChatRequest, account: CurrentAccount):
    bucket = buckets[account.plan]

    # 1. Pick a small or large model
    size, max_tokens = pick_route(req.prompt)

    # 2. A cached answer costs nothing
    model = primary.models[size]
    cached = await cache.get(model, req.prompt)
    if cached is not None:
        _, left = await bucket.consume(account.id, 0)
        await usage.record(account.id, 0)
        summary = ChatSummary(
            provider=primary.name, model=model, cached=True, tokens_used=0, tokens_left=left
        )
        log_chat(account, summary)
        if req.stream:
            return EventStream(cached_events(cached, summary))
        return ChatResponse(reply=cached, **summary.model_dump())

    # 3. Reserve for the worst case
    call = Call(account, req.prompt, size, worst_case(req.prompt, max_tokens))
    allowed, _ = await bucket.consume(account.id, call.reserved)
    if not allowed:
        raise HTTPException(status_code=429, detail="Token limit reached")

    # 4. Call the LLM, falling back to the next provider if one fails
    def ask(provider: Provider):
        send = provider.start_stream if req.stream else provider.generate
        return send(req.prompt, provider.models[size], max_tokens)

    try:
        provider, result = await with_fallback(providers, ask)
    except ProviderError as e:
        logger.exception("LLM call failed")
        await call.refund()
        raise HTTPException(status_code=502, detail="Upstream LLM error") from e

    # 5. Settle the bill: now, or when the stream ends
    if req.stream:
        streamed = StreamedReply(call, provider, *result)
        return EventStream(streamed.events(), streamed.close)
    summary = await call.settle(provider, result)
    return ChatResponse(reply=result.text, **summary.model_dump())
