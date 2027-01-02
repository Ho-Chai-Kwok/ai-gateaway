import asyncio
import json

import pytest
from conftest import FakeProvider

from app import main

# What the gateway charges for "hi" plus the "fake " it got before a cut:
# 7 bytes // 3 + 100
CUT_SHORT = 102


def events_of(resp):
    """The stream as a list of (event, data)."""
    events = []
    for block in resp.text.strip().split("\n\n"):
        event, data = block.split("\n")
        events.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def tokens_left(client):
    return client.get("/usage", headers={"X-API-Key": "alice-key"}).json()["tokens_left"]


def test_a_reply_is_streamed_and_the_bill_settled_at_the_end(chat, bucket_of, use_providers):
    bucket_of(5000)
    use_providers(FakeProvider(tokens_used=40))

    resp = chat("hi", stream=True)

    assert resp.headers["content-type"].startswith("text/event-stream")
    assert events_of(resp) == [
        ("text", {"text": "fake "}),
        ("text", {"text": "reply"}),
        (
            "done",
            {
                "provider": "fake",
                "model": "mock-small",
                "cached": False,
                "tokens_used": 40,
                "tokens_left": 4960,
            },
        ),
    ]


def test_streamed_and_plain_replies_share_the_cache(chat, use_providers):
    provider = FakeProvider()
    use_providers(provider)

    chat("hi", stream=True)
    assert chat("hi").json()["reply"] == "fake reply"

    text, done = events_of(chat("hi", stream=True))
    assert text == ("text", {"text": "fake reply"})
    assert (done[1]["cached"], done[1]["tokens_used"]) == (True, 0)
    assert provider.calls == 1


def test_fallback_works_before_the_first_piece(chat, use_providers):
    use_providers(FakeProvider("first", fails=True), FakeProvider("second"))

    assert events_of(chat("hi", stream=True))[-1][1]["provider"] == "second"


def test_no_provider_gives_502_and_a_full_refund(client, chat, bucket_of, use_providers):
    bucket_of(5000)
    use_providers(FakeProvider(fails=True))

    assert chat("hi", stream=True).status_code == 502
    assert tokens_left(client) == 5000


def test_failing_midway_ends_with_an_error_event(client, chat, bucket_of, use_providers):
    bucket_of(5000)
    provider = FakeProvider(fails="midway")
    use_providers(provider, FakeProvider("second"))

    resp = chat("hi", stream=True)

    assert events_of(resp) == [
        ("text", {"text": "fake "}),
        ("error", {"detail": "Upstream LLM error"}),
    ]
    assert tokens_left(client) == 5000 - CUT_SHORT
    # Half a reply is never cached
    chat("hi", stream=True)
    assert provider.calls == 2


@pytest.mark.parametrize("pieces_read", [0, 1])
def test_hanging_up_stops_the_provider_and_settles(
    client, run, bucket_of, use_providers, pieces_read
):
    bucket_of(5000)

    class SlowProvider(FakeProvider):
        stopped = False

        async def stream(self, prompt, model, max_tokens):
            try:
                yield "fake "
                await asyncio.sleep(30)
            finally:
                self.stopped = True

    provider = SlowProvider()
    use_providers(provider)
    body = json.dumps({"prompt": "hi", "stream": True}).encode()

    async def ask_then_hang_up():
        """Talk to the app directly, because TestClient cannot hang up."""
        enough = asyncio.Event()
        received = 0
        request = [{"type": "http.request", "body": body}]

        async def receive():
            if request:
                return request.pop()
            if pieces_read:
                await enough.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal received
            received += message["type"] == "http.response.body"
            if received >= pieces_read:
                enough.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "path": "/chat",
            "query_string": b"",
            "headers": [(b"x-api-key", b"alice-key"), (b"content-type", b"application/json")],
        }
        await asyncio.wait_for(main.app(scope, receive, send), timeout=5)

    run(ask_then_hang_up)

    assert tokens_left(client) in (5000 - CUT_SHORT, 5000 - 100)
    # A generator that was never started past its first piece is closed too
    assert provider.stopped
