import math

# Shared first half of both scripts: load the bucket and add the tokens that
# have refilled since it was last touched. The time comes from Redis, so every
# gateway instance uses the same clock.
LOAD_AND_REFILL = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local amount = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])

local time = redis.call('TIME')
local now = tonumber(time[1]) + tonumber(time[2]) / 1000000

local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1]) or capacity
local last = tonumber(data[2]) or now
tokens = math.min(capacity, tokens + math.max(0, now - last) * rate)
"""

SAVE = """
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, ttl)
"""

CONSUME = LOAD_AND_REFILL + """
local allowed = 0
if tokens >= amount then
    tokens = tokens - amount
    allowed = 1
end
""" + SAVE + """
return {allowed, math.floor(tokens)}
"""

REFUND = LOAD_AND_REFILL + """
tokens = math.min(capacity, tokens + amount)
""" + SAVE + """
return math.floor(tokens)
"""


class TokenBucket:
    def __init__(self, r, capacity=1000, refill_per_sec=10):
        self.capacity = capacity
        self.refill_per_sec = refill_per_sec
        # After this long an idle bucket is full again, so Redis can forget it.
        self.ttl = math.ceil(capacity / refill_per_sec) + 1
        self.consume_script = r.register_script(CONSUME)
        self.refund_script = r.register_script(REFUND)

    def _run(self, script, user_id, amount):
        if amount < 0:
            raise ValueError("amount must not be negative")
        return script(
            keys=[f"bucket:{user_id}"],
            args=[self.capacity, self.refill_per_sec, amount, self.ttl],
        )

    def consume(self, user_id, tokens):
        """Take tokens if there are enough. Returns (allowed, tokens_left)."""
        allowed, left = self._run(self.consume_script, user_id, tokens)
        return bool(allowed), left

    def refund(self, user_id, tokens):
        """Give tokens back, never above capacity. Returns tokens_left."""
        return self._run(self.refund_script, user_id, tokens)
