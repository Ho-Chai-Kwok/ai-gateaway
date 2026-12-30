import os

# Settings are read when app.main is imported, so the test values go first.
# Database 15 keeps the tests away from real data in a local Redis.
REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ.update(
    REDIS_URL=REDIS_URL,
    LLM_PROVIDER="mock",
    LLM_FALLBACKS="",
    DEMO_API_KEY="",
    FREE_TOKENS_PER_HOUR="5000",
    PRO_TOKENS_PER_HOUR="50000",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.limiter import TokenBucket  # noqa: E402
from app.providers import LLMResult, MockProvider, ProviderError  # noqa: E402


@pytest.fixture(autouse=True)
def r():
    """The Redis the gateway uses, emptied before every test."""
    main.r.flushdb()
    yield main.r
    main.r.flushdb()


@pytest.fixture
def client():
    main.api_keys.add("alice-key", "alice", "free")
    main.api_keys.add("bob-key", "bob", "pro")
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def chat(client):
    def send(prompt, key="alice-key"):
        return client.post("/chat", json={"prompt": prompt}, headers={"X-API-Key": key})

    return send


class FakeProvider(MockProvider):
    """A mock whose cost, outcome and name the test chooses. Counts its calls."""

    def __init__(self, name="fake", tokens_used=25, finished=True, fails=False):
        super().__init__()
        self.name = name
        self.result = LLMResult("fake reply", tokens_used, finished)
        self.fails = fails
        self.calls = 0

    def generate(self, prompt, model, max_tokens):
        self.calls += 1
        if self.fails:
            raise ProviderError("down")
        return self.result


@pytest.fixture
def bucket_of(monkeypatch, r):
    """Swap in a bucket that hardly refills, so the sums in a test are exact."""

    def make(capacity):
        bucket = TokenBucket(r, capacity, refill_per_sec=0.001)
        monkeypatch.setattr(main, "buckets", {"free": bucket, "pro": bucket})

    return make


@pytest.fixture
def use_providers(monkeypatch):
    def use(*providers):
        monkeypatch.setattr(main, "providers", list(providers))
        monkeypatch.setattr(main, "primary", providers[0])

    return use
