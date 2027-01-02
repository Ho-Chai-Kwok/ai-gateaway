import asyncio
import json

import httpx2
import pytest

from app.providers import GroqProvider, OllamaProvider, ProviderError
from app.settings import Settings


def ollama():
    return OllamaProvider("http://test", 1, "small", "large")


def groq():
    return GroqProvider("http://test", "key", "small", "large")


def answer_with(provider, handler):
    """Send the provider's requests to `handler` instead of the network."""
    provider.client = httpx2.AsyncClient(
        base_url="http://test", transport=httpx2.MockTransport(handler)
    )
    return provider


def generate(provider):
    return asyncio.run(provider.generate("hi", "small", 50))


def ollama_reply(done_reason):
    return {
        "message": {"role": "assistant", "content": "hello"},
        "done_reason": done_reason,
        "prompt_eval_count": 11,
        "eval_count": 18,
    }


def groq_reply(finish_reason):
    return {
        "choices": [
            {
                "message": {"role": "assistant", "content": "hello"},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {"prompt_tokens": 11, "completion_tokens": 18, "total_tokens": 29},
    }


@pytest.mark.parametrize(
    ("provider", "body", "limit"),
    [
        (ollama, ollama_reply, lambda sent: sent["options"]["num_predict"]),
        (groq, groq_reply, lambda sent: sent["max_completion_tokens"]),
    ],
)
@pytest.mark.parametrize(("reason", "finished"), [("stop", True), ("length", False)])
def test_reads_the_reply(provider, body, limit, reason, finished):
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx2.Response(200, json=body(reason))

    result = generate(answer_with(provider(), handler))

    assert result == ("hello", 29, finished)
    assert sent["model"] == "small"
    assert limit(sent) == 50


@pytest.mark.parametrize("provider", [ollama, groq])
@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(429),
        httpx2.Response(500),
        httpx2.Response(200, text="not json"),
        httpx2.Response(200, json={"unexpected": "shape"}),
    ],
)
def test_every_bad_answer_becomes_a_provider_error(provider, response):
    with pytest.raises(ProviderError):
        generate(answer_with(provider(), lambda request: response))


def test_no_connection_becomes_a_provider_error():
    def refuse(request):
        raise httpx2.ConnectError("refused")

    with pytest.raises(ProviderError):
        generate(answer_with(ollama(), refuse))


def test_fallbacks_are_read_as_a_comma_separated_list(monkeypatch):
    monkeypatch.setenv("LLM_FALLBACKS", "groq, mock")

    assert Settings(_env_file=None).llm_fallbacks == ["groq", "mock"]
