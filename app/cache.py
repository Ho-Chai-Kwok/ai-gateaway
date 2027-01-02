import hashlib

from app.metrics import CACHE


class ResponseCache:
    def __init__(self, r, ttl=3600):
        self.r = r
        self.ttl = ttl

    def _key(self, model, prompt):
        digest = hashlib.sha256(f"{model}:{prompt.strip()}".encode()).hexdigest()
        return f"cache:{digest}"

    async def get(self, model, prompt):
        reply = await self.r.get(self._key(model, prompt))
        CACHE.labels("miss" if reply is None else "hit").inc()
        return reply

    async def set(self, model, prompt, reply):
        await self.r.set(self._key(model, prompt), reply, ex=self.ttl)
