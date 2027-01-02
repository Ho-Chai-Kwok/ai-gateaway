import json
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import NamedTuple

import anthropic
import httpx2

from app.metrics import PROVIDER_ERRORS
from app.router import Size
from app.settings import ProviderName, Settings

logger = logging.getLogger(__name__)


class Done(NamedTuple):
    """The end of a reply, and what it cost."""

    tokens_used: int
    finished: bool  # False when the reply was cut off, e.g. at max_tokens


class LLMResult(NamedTuple):
    text: str
    tokens_used: int
    finished: bool


# A reply as it is written: pieces of text, then one Done
Pieces = AsyncGenerator[str | Done, None]


class ProviderError(Exception):
    """The provider could not answer. Hides which SDK or HTTP client failed."""


class Provider(ABC):
    name: str

    def __init__(self, small_model: str, large_model: str):
        self.models: dict[Size, str] = {"small": small_model, "large": large_model}

    @abstractmethod
    def stream(self, prompt: str, model: str, max_tokens: int) -> Pieces:
        """Yield the reply piece by piece, then Done. Raises ProviderError if it cannot."""

    async def generate(self, prompt: str, model: str, max_tokens: int) -> LLMResult:
        """Return the whole reply at once."""
        text = ""
        async for piece in self.stream(prompt, model, max_tokens):
            if isinstance(piece, Done):
                return LLMResult(text, *piece)
            text += piece
        raise ProviderError(f"{self.name}: the reply ended early")

    async def start_stream(
        self, prompt: str, model: str, max_tokens: int
    ) -> tuple[str | Done, Pieces]:
        """Wait for the first piece, which shows that the provider is working."""
        pieces = self.stream(prompt, model, max_tokens)
        return await anext(pieces), pieces


class MockProvider(Provider):
    """Always gives the same reply. For tests, CI and load tests: no key, no model."""

    name = "mock"

    def __init__(self):
        super().__init__("mock-small", "mock-large")

    async def stream(self, prompt, model, max_tokens):
        for piece in ("This ", "is ", "a ", "mock ", "reply."):
            yield piece
        yield Done(tokens_used=25, finished=True)


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, base_url: str, timeout: float, small_model: str, large_model: str):
        super().__init__(small_model, large_model)
        # Generating can be slow on a CPU, but connecting should not be.
        self.client = httpx2.AsyncClient(
            base_url=base_url, timeout=httpx2.Timeout(timeout, connect=5)
        )

    async def stream(self, prompt, model, max_tokens):
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "options": {"num_predict": max_tokens},
            "stream": True,
        }
        try:
            async with self.client.stream("POST", "/api/chat", json=body) as resp:
                resp.raise_for_status()
                # One JSON object per line. The last one has the token counts.
                async for line in resp.aiter_lines():
                    data = json.loads(line)
                    if text := data["message"]["content"]:
                        yield text
                    if data["done"]:
                        yield Done(
                            tokens_used=data.get("prompt_eval_count", 0)
                            + data.get("eval_count", 0),
                            finished=data.get("done_reason") == "stop",
                        )
                        return
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as e:
            raise ProviderError(f"Ollama: {e!r}") from e
        raise ProviderError("Ollama: the reply ended early")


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

    async def stream(self, prompt, model, max_tokens):
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_completion_tokens": max_tokens,
            "reasoning_effort": "low",
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        tokens_used = finish_reason = None
        try:
            async with self.client.stream("POST", "/chat/completions", json=body) as resp:
                resp.raise_for_status()
                # Server-sent events: "data: {...}" lines, then "data: [DONE]"
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = line.removeprefix("data:").strip()
                    if event == "[DONE]":
                        break
                    data = json.loads(event)
                    if data.get("usage"):
                        tokens_used = data["usage"]["total_tokens"]
                    for choice in data["choices"]:  # empty in the event with the usage
                        finish_reason = choice.get("finish_reason") or finish_reason
                        if text := choice["delta"].get("content"):
                            yield text
        except (httpx2.HTTPError, ValueError, KeyError, TypeError) as e:
            raise ProviderError(f"Groq: {e!r}") from e
        if tokens_used is None or finish_reason is None:
            raise ProviderError("Groq: the reply ended early")
        yield Done(tokens_used, finished=finish_reason == "stop")


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str, small_model: str, large_model: str):
        super().__init__(small_model, large_model)
        if not api_key:
            raise ValueError("The anthropic provider needs ANTHROPIC_API_KEY in .env")
        self.client = anthropic.AsyncAnthropic(api_key=api_key)

    async def stream(self, prompt, model, max_tokens):
        try:
            async with self.client.messages.stream(
                model=model,
                max_tokens=max_tokens,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": prompt}],
            ) as reply:
                async for text in reply.text_stream:
                    yield text
                message = await reply.get_final_message()
        except (anthropic.APIError, httpx2.HTTPError) as e:
            raise ProviderError(f"Anthropic: {e!r}") from e
        yield Done(
            tokens_used=message.usage.input_tokens + message.usage.output_tokens,
            finished=message.stop_reason == "end_turn",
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


async def with_fallback[T](
    providers: list[Provider], call: Callable[[Provider], Awaitable[T]]
) -> tuple[Provider, T]:
    """Try each provider in order. Returns the one that worked and what it gave."""
    for provider in providers:
        try:
            return provider, await call(provider)
        except ProviderError as e:
            PROVIDER_ERRORS.labels(provider.name).inc()
            logger.warning("Provider %s failed: %s", provider.name, e)
    raise ProviderError("Every provider failed")
