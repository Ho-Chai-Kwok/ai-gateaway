from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every value can be overridden by an environment variable or a line in .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    redis_url: str = "redis://localhost:6379"

    # When set, this key is registered for the user "demo" at startup
    demo_api_key: str = ""

    llm_provider: Literal["ollama", "groq", "mock", "anthropic"] = "ollama"

    ollama_url: str = "http://localhost:11434"
    ollama_timeout_seconds: float = Field(default=300, gt=0)
    ollama_small_model: str = "llama3.2:1b"
    ollama_large_model: str = "llama3.2:3b"

    groq_url: str = "https://api.groq.com/openai/v1"
    groq_api_key: str = ""
    groq_small_model: str = "openai/gpt-oss-20b"
    groq_large_model: str = "openai/gpt-oss-120b"

    anthropic_api_key: str = ""
    anthropic_small_model: str = "claude-haiku-5-5"
    anthropic_large_model: str = "claude-sonnet-5-5"

    bucket_capacity: int = Field(default=5000, gt=0)
    refill_per_sec: float = Field(default=10, gt=0)
    cache_ttl_seconds: int = Field(default=3600, gt=0)


settings = Settings()
