import hashlib

import redis
from fastapi import HTTPException


class ApiKeys:
    """Maps API keys to users. Only a hash of each key is stored in Redis."""

    def __init__(self, r: redis.Redis):
        self.r = r

    def _key(self, api_key: str) -> str:
        return f"apikey:{hashlib.sha256(api_key.encode()).hexdigest()}"

    def add(self, api_key: str, user_id: str) -> None:
        self.r.set(self._key(api_key), user_id)

    def user_for(self, api_key: str | None) -> str:
        user_id = self.r.get(self._key(api_key)) if api_key else None
        if user_id is None:
            raise HTTPException(status_code=401, detail="Missing or unknown API key")
        return user_id
