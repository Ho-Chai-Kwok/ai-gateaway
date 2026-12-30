import hashlib
import secrets
from typing import NamedTuple

import redis

from app.plans import PlanName


class Account(NamedTuple):
    id: str  # from the key's hash, so every key has its own budget
    name: str
    plan: PlanName


class ApiKeys:
    """API keys and their plans. Redis only ever sees a hash of each key."""

    def __init__(self, r: redis.Redis):
        self.r = r

    def _hash(self, api_key: str) -> str:
        return hashlib.sha256(api_key.encode()).hexdigest()

    def create(self, name: str, plan: PlanName) -> str:
        """Make a new random key. This is the only time it can be read."""
        api_key = f"gw_{secrets.token_urlsafe(32)}"
        self.add(api_key, name, plan)
        return api_key

    def add(self, api_key: str, name: str, plan: PlanName) -> None:
        self.r.hset(f"key:{self._hash(api_key)}", mapping={"name": name, "plan": plan})

    def revoke(self, api_key: str) -> bool:
        return self.r.delete(f"key:{self._hash(api_key)}") == 1

    def find(self, api_key: str | None) -> Account | None:
        if not api_key:
            return None
        digest = self._hash(api_key)
        found = self.r.hgetall(f"key:{digest}")
        return Account(id=digest[:16], **found) if found else None
