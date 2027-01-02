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
import redis  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.limiter import TokenBucket  # noqa: E402
from app.providers import Done, MockProvider, ProviderError  # noqa: E402


@pytest.fixture(autouse=True)
def r():
    """The gateway's Redis, emptied before every test."""
    with redis.Redis.from_url(REDIS_URL, decode_responses=True) as r:
        r.flushdb()
        yield r
        r.flushdb()


@pytest.fixture(scope="session")
def gateway():
    # One for all tests, because the gateway's Redis connections belong to the
    # event loop they were opened in
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def run(gateway):
    """Call one of the gateway's own async functions from a test."""
    return gateway.portal.call


@pytest.fixture
def client(gateway, run):
    run(main.api_keys.add, "alice-key", "alice", "free")
    run(main.api_keys.add, "bob-key", "bob", "pro")
    return gateway


@pytest.fixture
def chat(client):
    def send(prompt, key="alice-key", **options):
        body = {"prompt": prompt, **options}
        return client.post("/chat", json=body, headers={"X-API-Key": key})

    return send


class FakeProvider(MockProvider):
    """A mock whose cost, outcome and name the test chooses. Counts its calls."""

    def __init__(self, name="fake", tokens_used=25, finished=True, fails=False):
        super().__init__()
        self.name = name
        self.done = Done(tokens_used, finished)
        self.fails = fails  # True, or "midway" to fail after the first piece
        self.calls = 0

    async def stream(self, prompt, model, max_tokens):
        self.calls += 1
        if self.fails is True:
            raise ProviderError("down")
        yield "fake "
        if self.fails == "midway":
            raise ProviderError("down")
        yield "reply"
        yield self.done


@pytest.fixture
def bucket_of(monkeypatch):
    """Swap in a bucket that hardly refills, so the sums in a test are exact."""

    def make(capacity):
        bucket = TokenBucket(main.r, capacity, refill_per_sec=0.001)
        monkeypatch.setattr(main, "buckets", {"free": bucket, "pro": bucket})

    return make


@pytest.fixture
def use_providers(monkeypatch):
    def use(*providers):
        monkeypatch.setattr(main, "providers", list(providers))
        monkeypatch.setattr(main, "primary", providers[0])

    return use
