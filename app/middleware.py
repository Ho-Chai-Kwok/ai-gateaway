import logging
import time
import uuid

from starlette.datastructures import MutableHeaders

from app.logs import request_id
from app.metrics import LATENCY, REQUESTS

logger = logging.getLogger(__name__)


class ObserveRequests:
    """Gives every request an ID, then counts, times and logs it.

    It wraps `send` instead of using @app.middleware, so that a streamed reply is
    timed to its end and not just to its first byte.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        start = time.perf_counter()
        request_id.set(uuid.uuid4().hex)
        status = 500  # what the client gets if the app raises

        async def observed_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id.get()
            await send(message)

        try:
            await self.app(scope, receive, observed_send)
        finally:
            # The route's own path, so a scanner's random URLs share one label
            route = scope.get("route")
            path = route.path if route else "unmatched"
            seconds = time.perf_counter() - start
            REQUESTS.labels(path, status).inc()
            LATENCY.labels(path).observe(seconds)
            if path not in ("/health", "/metrics"):  # polled every few seconds
                fields = {
                    "method": scope["method"],
                    "path": path,
                    "status": status,
                    "duration_ms": round(seconds * 1000, 1),
                }
                logger.info("request", extra={"fields": fields})
