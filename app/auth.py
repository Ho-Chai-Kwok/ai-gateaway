import hashlib
import secrets
from typing import NamedTuple

from redis.asyncio import Redis

from app.plans import PlanName


class Account(NamedTuple):
    id: str  # from the key's hash, so every key has its own budget
    name: str
    plan: PlanName


class ApiKeys:
    """API keys and their plans. Redis only ever sees a hash of each key."""

    def __init__(self, r: Redis):
        self.r = r

    def _hash(self, api_key: str) -> str:
        return hashlib.sha256(api_key.encode()).hexdigest()

    async def create(self, name: str, plan: PlanName) -> str:
        """Make a new random key. This is the only time it can be read."""
        api_key = f"gw_{secrets.token_urlsafe(32)}"
        await self.add(api_key, name, plan)
        return api_key

    async def add(self, api_key: str, name: str, plan: PlanName) -> None:
        await self.r.hset(f"key:{self._hash(api_key)}", mapping={"name": name, "plan": plan})

    async def revoke(self, api_key: str) -> bool:
        return await self.r.delete(f"key:{self._hash(api_key)}") == 1

    async def find(self, api_key: str | None) -> Account | None:
        if not api_key:
            return None
        digest = self._hash(api_key)
        found = await self.r.hgetall(f"key:{digest}")
        return Account(id=digest[:16], **found) if found else None
