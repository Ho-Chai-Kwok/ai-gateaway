import json
from collections.abc import AsyncIterator, Awaitable, Callable

import anyio
from fastapi.responses import StreamingResponse


def sse(event: str, data: dict) -> str:
    """One server-sent event."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


class EventStream(StreamingResponse):
    """Server-sent events, and a cleanup that runs however the stream ends.

    A client can hang up at any moment, even before the first event is sent, so
    the cleanup cannot be left to the code that makes the events.
    """

    media_type = "text/event-stream"

    def __init__(
        self, events: AsyncIterator[str], cleanup: Callable[[], Awaitable[None]] | None = None
    ):
        super().__init__(events, headers={"Cache-Control": "no-cache"})
        self.cleanup = cleanup

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            if self.cleanup:
                # Hanging up cancels this task. The shield lets the cleanup finish.
                with anyio.CancelScope(shield=True):
                    await self.cleanup()
