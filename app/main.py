from fastapi import FastAPI
import redis
from fastapi import HTTPException
from pydantic import BaseModel
from app.limiter import TokenBucket

app = FastAPI()
r = redis.Redis(host = "localhost", port = 6379, decode_responses=True)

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
    tokens = len(req.prompt.split())
    allowed, left = bucket.consume(req.user_id, tokens)
    if not allowed:
        raise HTTPException(status_code=429, detail = "Token limit reached")
    return {"reply" : "fake answer", "token_used" : tokens, "tokens_left" : left}

