import time

LUA = '''
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])
 
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1]) or capacity
local last = tonumber(data[2]) or now

tokens = math.min(capacity, (now-last) * rate + tokens)
local allowed = 0
if tokens >= cost then
    tokens = math.min(capacity,tokens - cost)
    allowed = 1
end

redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('Expire', key, 3600)
return {allowed, math.floor(tokens)}
'''


class TokenBucket:
    def __init__(self, r, capacity = 1000, refil_per_sec= 10 ):
        self.capacity = capacity
        self.refil_per_sec = refil_per_sec
        self.script = r.register_script(LUA)

    def consume(self, user_id, token):
        allowed, left = self.script(
            keys = [f"bucket:{user_id}"],
            args = [self.capacity, self.refil_per_sec, time.time(), token]
        )

        return allowed, left

    def refund(self, user_id,token):
        return self.consume (user_id, -token)