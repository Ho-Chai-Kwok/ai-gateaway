from abc import ABC, abstractmethod
from typing import NamedTuple

import anthropic
import httpx2

from app.settings import Settings


class LLMResult(NamedTuple):
    text: str
    tokens_used: int
    finished: bool  # False when the reply was cut off, e.g. at max_tokens


class ProviderError(Exception):
    """The provider could not answer. Hides which SDK or HTTP client failed."""


class Provider(ABC):
    @abstractmethod
    def generate(self, prompt: str, model: str, max_tokens: int) -> LLMResult:
        """Return the reply, or raise ProviderError."""


class OllamaProvider(Provider):
    def __init__(self, base_url: str, timeout: float):
        self.client = httpx2.Client(base_url=base_url, timeout=timeout)

    def generate(self, prompt, model, max_tokens):
        try:
            resp = self.client.post(
                "/api/chat",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "options": {"num_predict": max_tokens},
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return LLMResult(
                text=data["message"]["content"],
                tokens_used=data.get("prompt_eval_count", 0) + data.get("eval_count", 0),
                finished=data.get("done_reason") == "stop",
            )
        except (httpx2.HTTPError, ValueError, KeyError) as e:
            raise ProviderError(f"Ollama: {e!r}") from e


class AnthropicProvider(Provider):
    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError("LLM_PROVIDER=anthropic needs ANTHROPIC_API_KEY in .env")
        self.client = anthropic.Anthropic(api_key=api_key)

    def generate(self, prompt, model, max_tokens):
        try:
            resp = self.client.messages.create(
                model=model,
                max_tokens=max_tokens,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.APIError as e:
            raise ProviderError(f"Anthropic: {e!r}") from e
        return LLMResult(
            text="".join(b.text for b in resp.content if b.type == "text"),
            tokens_used=resp.usage.input_tokens + resp.usage.output_tokens,
            finished=resp.stop_reason == "end_turn",
        )


def build_provider(settings: Settings) -> Provider:
    if settings.llm_provider == "anthropic":
        return AnthropicProvider(settings.anthropic_api_key)
    return OllamaProvider(settings.ollama_url, settings.ollama_timeout_seconds)
