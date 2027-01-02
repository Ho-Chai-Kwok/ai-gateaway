# Every script is LOAD, then one step, then SAVE. Redis runs a whole script
# without interruption, so two requests can never both spend the same tokens.

# Load the bucket and add the tokens that have refilled since it was last
# touched. The time comes from Redis, so every gateway uses the same clock.
LOAD = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local amount = tonumber(ARGV[3])

local time = redis.call('TIME')
local now = tonumber(time[1]) + tonumber(time[2]) / 1000000

local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1]) or capacity
local last = tonumber(data[2]) or now
tokens = math.min(capacity, tokens + math.max(0, now - last) * rate)
local allowed = 1
"""

CONSUME_STEP = """
if tokens >= amount then
    tokens = tokens - amount
else
    allowed = 0
end
"""

# A negative amount takes tokens even if that leaves the bucket below zero.
ADJUST_STEP = """
tokens = math.min(capacity, tokens + amount)
"""

# The key expires once the bucket would be full again: a missing key means full.
SAVE = """
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil((capacity - tokens) / rate) + 1)
return {allowed, math.floor(tokens)}
"""


class TokenBucket:
    def __init__(self, r, capacity=1000, refill_per_sec=10):
        self.capacity = capacity
        self.refill_per_sec = refill_per_sec
        self.consume_script = r.register_script(LOAD + CONSUME_STEP + SAVE)
        self.adjust_script = r.register_script(LOAD + ADJUST_STEP + SAVE)

    async def _run(self, script, user_id, amount):
        allowed, left = await script(
            keys=[f"bucket:{user_id}"],
            args=[self.capacity, self.refill_per_sec, amount],
        )
        return bool(allowed), left

    async def consume(self, user_id, tokens):
        """Take tokens if there are enough. Returns (allowed, tokens_left)."""
        if tokens < 0:
            raise ValueError("tokens must not be negative")
        return await self._run(self.consume_script, user_id, tokens)

    async def refund(self, user_id, tokens):
        """Give tokens back, never above capacity. Returns tokens_left."""
        if tokens < 0:
            raise ValueError("tokens must not be negative")
        _, left = await self._run(self.adjust_script, user_id, tokens)
        return left

    async def settle(self, user_id, reserved, used):
        """Replace a reservation with the real cost. Returns tokens_left.

        If the call used more than was reserved, the extra is charged too. The
        bucket can then go below zero, and the user waits until it refills.
        """
        _, left = await self._run(self.adjust_script, user_id, reserved - used)
        return left
