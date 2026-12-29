from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import FakeProvider

from app import main
from app.limiter import TokenBucket

# What /chat reserves for a two-letter prompt: 0 for the prompt + 100 + 500
SHORT_PROMPT_RESERVE = 600


@pytest.fixture
def bucket_of(monkeypatch, r):
    """Swap in a bucket that hardly refills, so the sums in a test are exact."""

    def make(capacity):
        monkeypatch.setattr(main, "bucket", TokenBucket(r, capacity, refill_per_sec=0.001))

    return make


def test_50_parallel_chats_only_10_fit(chat, bucket_of, use_providers):
    bucket_of(10 * SHORT_PROMPT_RESERVE)
    provider = FakeProvider(tokens_used=SHORT_PROMPT_RESERVE)
    use_providers(provider)

    with ThreadPoolExecutor(max_workers=50) as pool:
        # Different prompts, so none of them is a cache hit
        codes = [resp.status_code for resp in pool.map(chat, [f"{i:02}" for i in range(50)])]

    assert codes.count(200) == 10
    assert codes.count(429) == 40
    assert provider.calls == 10


def test_only_the_tokens_used_are_charged(chat, bucket_of, use_providers):
    bucket_of(5000)
    use_providers(FakeProvider(tokens_used=40))

    body = chat("hi").json()

    assert body["tokens_used"] == 40
    assert body["tokens_left"] == 4960


def test_upstream_failure_returns_502_and_refunds_everything(chat, bucket_of, use_providers):
    bucket_of(5000)
    use_providers(FakeProvider(fails=True))

    assert chat("hi").status_code == 502
    assert main.bucket.consume("alice", 0) == (True, 5000)


def test_repeated_prompt_comes_from_the_cache_for_free(chat, bucket_of, use_providers):
    bucket_of(5000)
    provider = FakeProvider(tokens_used=40)
    use_providers(provider)

    first, second = chat("hi").json(), chat("hi").json()

    assert (first["cached"], second["cached"]) == (False, True)
    assert second["reply"] == first["reply"]
    assert second["tokens_used"] == 0
    assert second["tokens_left"] == first["tokens_left"]
    assert provider.calls == 1


def test_unfinished_answers_are_not_cached(chat, use_providers):
    provider = FakeProvider(finished=False)
    use_providers(provider)

    chat("hi")

    assert chat("hi").json()["cached"] is False
    assert provider.calls == 2


@pytest.mark.parametrize("key", [None, "", "wrong-key"])
def test_missing_or_unknown_key_returns_401(client, key):
    headers = {} if key is None else {"X-API-Key": key}

    resp = client.post("/chat", json={"prompt": "hi"}, headers=headers)

    assert resp.status_code == 401


def test_one_key_cannot_spend_anothers_budget(chat, bucket_of, use_providers):
    bucket_of(SHORT_PROMPT_RESERVE)
    use_providers(FakeProvider(tokens_used=SHORT_PROMPT_RESERVE))

    assert chat("a1", key="alice-key").status_code == 200
    assert chat("a2", key="alice-key").status_code == 429
    assert chat("b1", key="bob-key").status_code == 200


def test_fallback_answers_when_the_primary_fails(chat, use_providers):
    use_providers(FakeProvider("first", fails=True), FakeProvider("second"))

    resp = chat("hi")

    assert resp.status_code == 200
    assert resp.json()["provider"] == "second"


def test_a_fallback_answer_is_not_cached(chat, use_providers):
    primary = FakeProvider("first", fails=True)
    use_providers(primary, FakeProvider("second"))
    chat("hi")

    primary.fails = False

    body = chat("hi").json()
    assert (body["provider"], body["cached"]) == ("first", False)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "redis": True}
