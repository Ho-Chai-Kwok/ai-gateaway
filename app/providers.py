import logging
from abc import ABC, abstractmethod
from typing import NamedTuple

import anthropic
import httpx2

from app.metrics import PROVIDER_ERRORS
from app.router import Size
from app.settings import ProviderName, Settings

logger = logging.getLogger(__name__)


class LLMResult(NamedTuple):
    text: str
    tokens_used: int
    finished: bool  # False when the reply was cut off, e.g. at max_tokens


class ProviderError(Exception):
    """The provider could not answer. Hides which SDK or HTTP client failed."""


class Provider(ABC):
    name: str

    def __init__(self, small_model: str, large_model: str):
        self.models: dict[Size, str] = {"small": small_model, "large": large_model}

    @abstractmethod
    async def generate(self, prompt: str, model: str, max_tokens: int) -> LLMResult:
        """Return the reply, or raise ProviderError."""


class MockProvider(Provider):
    """Always gives the same reply. For tests, CI and load tests: no key, no model."""

    name = "mock"

    def __init__(self):
        super().__init__("mock-small", "mock-large")

    async def generate(self, prompt, model, max_tokens):
        return LLMResult(text="This is a mock reply.", tokens_used=25, finished=True)


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, base_url: str, timeout: float, small_model: str, large_model: str):
        super().__init__(small_model, large_model)
        # Generating can be slow on a CPU, but connecting should not be.
        self.client = httpx2.AsyncClient(
            base_url=base_url, timeout=httpx2.Timeout(timeout, connect=5)
        )

    async def generate(self, prompt, model, max_tokens):
        try:
            resp = await self.client.post(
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


class GroqProvider(Provider):
    name = "groq"

    def __init__(self, base_url: str, api_key: str, small_model: str, large_model: str):
        super().__init__(small_model, large_model)
        if not api_key:
            raise ValueError("The groq provider needs GROQ_API_KEY in .env")
        self.client = httpx2.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx2.Timeout(60, connect=5),
        )

    async def generate(self, prompt, model, max_tokens):
        try:
            resp = await self.client.post(
                "/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_completion_tokens": max_tokens,
                    "reasoning_effort": "low",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            choice = data["choices"][0]
            return LLMResult(
                text=choice["message"]["content"] or "",
                tokens_used=data["usage"]["total_tokens"],
                finished=choice["finish_reason"] == "stop",
            )
        except (httpx2.HTTPError, ValueError, KeyError, IndexError) as e:
            raise ProviderError(f"Groq: {e!r}") from e


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str, small_model: str, large_model: str):
        super().__init__(small_model, large_model)
        if not api_key:
            raise ValueError("The anthropic provider needs ANTHROPIC_API_KEY in .env")
        self.client = anthropic.AsyncAnthropic(api_key=api_key)

    async def generate(self, prompt, model, max_tokens):
        try:
            resp = await self.client.messages.create(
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


def build_provider(name: ProviderName, settings: Settings) -> Provider:
    match name:
        case "ollama":
            return OllamaProvider(
                settings.ollama_url,
                settings.ollama_timeout_seconds,
                settings.ollama_small_model,
                settings.ollama_large_model,
            )
        case "groq":
            return GroqProvider(
                settings.groq_url,
                settings.groq_api_key,
                settings.groq_small_model,
                settings.groq_large_model,
            )
        case "anthropic":
            return AnthropicProvider(
                settings.anthropic_api_key,
                settings.anthropic_small_model,
                settings.anthropic_large_model,
            )
        case "mock":
            return MockProvider()


async def generate_with_fallback(
    providers: list[Provider], prompt: str, size: Size, max_tokens: int
) -> tuple[Provider, LLMResult]:
    """Try each provider in order. Returns the one that answered and its reply."""
    for provider in providers:
        try:
            return provider, await provider.generate(prompt, provider.models[size], max_tokens)
        except ProviderError as e:
            PROVIDER_ERRORS.labels(provider.name).inc()
            logger.warning("Provider %s failed: %s", provider.name, e)
    raise ProviderError("Every provider failed")
