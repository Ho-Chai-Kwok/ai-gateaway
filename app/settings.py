from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ProviderName = Literal["ollama", "groq", "mock", "anthropic"]


class Settings(BaseSettings):
    """Every value can be overridden by an environment variable or a line in .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    redis_url: str = "redis://localhost:6379"

    # When set, this key is registered on the free plan, as "demo", at startup
    demo_api_key: str = ""

    llm_provider: ProviderName = "ollama"
    # Tried in order when llm_provider fails, e.g. LLM_FALLBACKS=groq,mock
    llm_fallbacks: Annotated[list[ProviderName], NoDecode] = []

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

    free_tokens_per_hour: int = Field(default=5000, gt=0)
    pro_tokens_per_hour: int = Field(default=50_000, gt=0)

    cache_ttl_seconds: int = Field(default=3600, gt=0)

    @field_validator("llm_fallbacks", mode="before")
    @classmethod
    def split_commas(cls, value):
        if isinstance(value, str):
            return [name.strip() for name in value.split(",") if name.strip()]
        return value


settings = Settings()
