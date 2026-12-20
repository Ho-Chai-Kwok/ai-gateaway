from fastapi import FastAPI
import redis
from fastapi import HTTPException
from pydantic import BaseModel
from app.limiter import TokenBucket
from anthropic import APIError
from app.llm import call_llm

app = FastAPI()
r = redis.Redis(host = "localhost", port = 6379, decode_responses=True)
MAX_TOKENS = 200

bucket = TokenBucket(r)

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

