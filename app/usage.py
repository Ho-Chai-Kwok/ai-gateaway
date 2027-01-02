class Usage:
    """Running totals per API key, kept in Redis so every gateway adds to them."""

    def __init__(self, r):
        self.r = r

    async def record(self, account_id, tokens):
        async with self.r.pipeline() as pipe:
            pipe.hincrby(f"usage:{account_id}", "requests", 1)
            pipe.hincrby(f"usage:{account_id}", "tokens", tokens)
            await pipe.execute()

    async def totals(self, account_id):
        """Returns (requests, tokens)."""
        requests, tokens = await self.r.hmget(f"usage:{account_id}", "requests", "tokens")
        return int(requests or 0), int(tokens or 0)
