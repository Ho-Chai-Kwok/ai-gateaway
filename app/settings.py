from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every value can be overridden by an environment variable or a line in .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    redis_url: str = "redis://localhost:6379"

    bucket_capacity: int = Field(default=5000, gt=0)
    refill_per_sec: float = Field(default=10, gt=0)
    cache_ttl_seconds: int = Field(default=3600, gt=0)


settings = Settings()
