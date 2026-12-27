import hashlib

HITS_KEY = "stats:cache_hits"
MISSES_KEY = "stats:cache_misses"


class ResponseCache:
    def __init__(self, r, ttl=3600):
        self.r = r
        self.ttl = ttl

    def _key(self, model, prompt):
        digest = hashlib.sha256(f"{model}:{prompt.strip()}".encode()).hexdigest()
        return f"cache:{digest}"

    def get(self, model, prompt):
        reply = self.r.get(self._key(model, prompt))
        self.r.incr(MISSES_KEY if reply is None else HITS_KEY)
        return reply

    def set(self, model, prompt, reply):
        self.r.set(self._key(model, prompt), reply, ex=self.ttl)
