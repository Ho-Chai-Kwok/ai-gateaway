import logging

from fastapi import FastAPI
import redis
from fastapi import HTTPException
from pydantic import BaseModel
from app.limiter import TokenBucket
from app.providers import ProviderError, build_provider
from app.router import pick_route
from app.cache import ResponseCache
from app.settings import settings


logger = logging.getLogger(__name__)

app = FastAPI()
r = redis.Redis.from_url(settings.redis_url, decode_responses=True)

bucket = TokenBucket(r, settings.bucket_capacity, settings.refill_per_sec)
provider = build_provider(settings)
cache = ResponseCache(r, settings.cache_ttl_seconds)

class ChatRequest(BaseModel):
    user_id : str
    prompt : str

@app.get("/health")
def health():
    return {"status" : "ok", "redis" : r.ping()}

@app.post("/chat")
def chat(req:ChatRequest):

    # 1. Pick the model
    route = pick_route(req.prompt)
    model, max_tokens = route.model, route.max_tokens

    # 2. Check for cache hit
    cached = cache.get(model, req.prompt)
    if cached is not None:
        _, left = bucket.consume(req.user_id, 0)
        return {"reply" : cached, "model" : model, "cached" : True, "tokens_used" : 0, "tokens_left" : left}

    # 3. Reserve for the worst case
    reserve = len(req.prompt) // 4 + 20 + max_tokens
    allowed, left = bucket.consume(req.user_id, reserve)
    if not allowed:
        raise HTTPException(status_code=429, detail = "Token limit reached")

    # 4. Call the LLM
    try:
        text, used, finished = provider.generate(req.prompt, model, max_tokens)
    except ProviderError:
        logger.exception("LLM call failed")
        bucket.refund(req.user_id, reserve)
        raise HTTPException(status_code=502, detail = "Upstream LLM Error")

    # 5. Settle the bill and save complete answers only
    left = bucket.refund(req.user_id, max(0, reserve-used))
    if finished and text:
        cache.set(model, req.prompt, text)
    return {"reply" : text, "model" : model, "cached" : False, "token_used" : used, "token_left" : left}
