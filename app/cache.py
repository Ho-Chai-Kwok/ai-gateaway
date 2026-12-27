import hashlib

class ResponseCache:
    def __init__ (self, r, ttl = 3600):
        self.r = r
        self.ttl = ttl

    def _key(self, model, prompt):
        digest = hashlib.sha256(f"{model} : {prompt.strip()}".encode()).hexdigest()
        return f"cache:{digest}"

    def get(self, model, prompt):
        return self.r.get(self._key(model, prompt))

    def set(self, model, prompt, reply):
        self.r.set(self._key(model,prompt), reply, ex = self.ttl)