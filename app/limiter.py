import time

class TokenBucket:
    def __init__(self, r, capacity = 1000, refil_per_sec= 10 ):
        self.r = r
        self.capacity = capacity
        self.refil_per_sec = refil_per_sec

    def consume(self, user_id, token):
        key = f"bucket : {user_id}"
        now = time.time()

        data = self.r.hgetall(key)
        current = float(data.get("tokens", self.capacity))
        last = float(data.get("ts",now))

        current = min(self.capacity, current + (now - last) * self.refil_per_sec)

        allowed = current >= token
        if allowed:
            current -= token

        self.r.hset(key, mapping = {"tokens" : current, "ts" : now})
        self.r.expire(key, 3600)

        return allowed, int(current)