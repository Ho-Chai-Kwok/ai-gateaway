import asyncio

import pytest
from conftest import FakeProvider
from prometheus_client import REGISTRY


@pytest.fixture
def grew_by():
    """How much a counter has grown since the test started."""
    before = {}
    for metric in REGISTRY.collect():
        for sample in metric.samples:
            before[sample.name, tuple(sorted(sample.labels.items()))] = sample.value

    def grew(name, **labels):
        now = REGISTRY.get_sample_value(name, labels) or 0
        return now - before.get((name, tuple(sorted(labels.items()))), 0)

    return grew


def test_cache_hits_and_misses_are_counted(chat, grew_by):
    chat("hi")
    chat("hi")
    chat("hi")

    assert grew_by("gateway_cache_requests_total", result="miss") == 1
    assert grew_by("gateway_cache_requests_total", result="hit") == 2


def test_requests_are_counted_by_status(chat, bucket_of, use_providers, grew_by):
    bucket_of(600)
    use_providers(FakeProvider(tokens_used=600))

    chat("a1")
    chat("a2")

    assert grew_by("gateway_requests_total", path="/chat", status="200") == 1
    assert grew_by("gateway_requests_total", path="/chat", status="429") == 1
    assert grew_by("gateway_request_seconds_count", path="/chat") == 2


def test_tokens_are_counted_per_key(chat, grew_by):
    chat("a", key="alice-key")
    chat("b", key="bob-key")
    chat("c", key="bob-key")

    assert grew_by("gateway_tokens_total", key_name="alice", plan="free") == 25
    assert grew_by("gateway_tokens_total", key_name="bob", plan="pro") == 50


def test_provider_failures_are_counted(chat, use_providers, grew_by):
    use_providers(FakeProvider("first", fails=True), FakeProvider("second"))

    chat("hi")

    assert grew_by("gateway_provider_errors_total", provider="first") == 1


def test_unknown_paths_share_one_label(client, grew_by):
    client.get("/wp-admin")
    client.get("/.env")

    assert grew_by("gateway_requests_total", path="unmatched", status="404") == 2


def test_metrics_page_is_in_prometheus_format(client, chat):
    chat("hi")

    resp = client.get("/metrics")

    assert resp.headers["content-type"].startswith("text/plain")
    assert 'gateway_cache_requests_total{result="miss"}' in resp.text


def test_a_stream_is_timed_to_its_end(chat, use_providers, grew_by):
    class SlowProvider(FakeProvider):
        async def stream(self, *args):
            async for piece in super().stream(*args):
                yield piece
                await asyncio.sleep(0.05)

    use_providers(SlowProvider())

    chat("hi", stream=True)

    assert grew_by("gateway_request_seconds_sum", path="/chat") > 0.1
