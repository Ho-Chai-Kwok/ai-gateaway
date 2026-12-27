from fastapi import FastAPI
import redis
from fastapi import HTTPException
from pydantic import BaseModel
from app.limiter import TokenBucket
from anthropic import APIError
from app.llm import call_llm
from app.router import pick_route
from app.cache import ResponseCache


app = FastAPI()
r = redis.Redis(host = "localhost", port = 6379, decode_responses=True)

bucket = TokenBucket(r, capacity=5000)
cache = ResponseCache(r)

class ChatRequest(BaseModel):
    user_id : str
    prompt : str

@app.get("/health")
def health():
    return {"status" : "ok", "redis" : r.ping()}

@app.get("/count")
def count():
    return {"visits" : r.incr("visit")}


@app.post("/chat")
def chat(req:ChatRequest):

    # 1. Pick the model
    route = pick_route(req.prompt)
    model, max_tokens = route["model"], route["max_tokens"]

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

    # 4. Call claude
    try:
        text, used, finished = call_llm(req.prompt, model, max_tokens)
    except:
        bucket.refund(req.user_id, reserve)
        raise HTTPException(status_code=502, detail = "Upstream LLM Error")

    # 5. Settle the bill and save complete answers only
    _, left = bucket.refund(req.user_id, max(0, reserve-used))
    if finished and text:
        cache.set(model, req.prompt, text)
    return {"reply" : text, "model" : model, "cached" : False, "token_used" : used, "token_left" : left}




    '''
    # Input token esimate : 4 character per token + Hidden token + Worse case of reponse tokens
    reserve = len(req.prompt) // 4 + 20 + MAX_TOKENS
    allowed, left = bucket.consume(req.user_id, reserve)
    if not allowed:
        raise HTTPException(status_code=429, detail = "Token limit reached")

    try:
        text, tin, tout = call_llm(req.prompt, max_tokens=MAX_TOKENS)
    except APIError:
        bucket.refund(req.user_id, reserve)
        raise HTTPException(status_code=502, detail="Upstream LLM Error")

    used = tin + tout
    _, left = bucket.refund(req.user_id, max(0, reserve - used))
    return {"reply" : text, "token_used" : used, "tokens_left" : left}
    '''

