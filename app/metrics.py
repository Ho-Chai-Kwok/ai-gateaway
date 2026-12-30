from prometheus_client import Counter, Histogram

REQUESTS = Counter("gateway_requests_total", "Requests by status code", ["path", "status"])
LATENCY = Histogram(
    "gateway_request_seconds",
    "Time to answer a request",
    ["path"],
    # From a cache hit (about a millisecond) to a slow local model
    buckets=[0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.5, 1, 5, 10, 30, 60, 120],
)
CACHE = Counter("gateway_cache_requests_total", "Cache lookups", ["result"])
TOKENS = Counter("gateway_tokens_total", "Tokens charged, by key name", ["key_name", "plan"])
PROVIDER_ERRORS = Counter("gateway_provider_errors_total", "Failed provider calls", ["provider"])
