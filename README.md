# AI Gateway

[![CI](https://github.com/Ho-Chai-Kwok/ai-gateaway/actions/workflows/ci.yml/badge.svg)](https://github.com/Ho-Chai-Kwok/ai-gateaway/actions/workflows/ci.yml)

A rate-limiting, cost-controlling gateway in front of any LLM API.

## Quick start

Needs only Docker. No paid API key. The first start downloads two small models (about 3.3 GB).

```bash
git clone https://github.com/Ho-Chai-Kwok/ai-gateaway.git
cd ai-gateaway
cp .env.example .env
docker compose up
```

Then, in another terminal:

```bash
curl localhost:8000/chat \
  -H "X-API-Key: demo-key" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "What is Redis?"}'
```

Interactive API docs: http://localhost:8000/docs

## Providers

Set these in `.env`, then run `docker compose up` again. The `/chat` call stays the same.

| `LLM_PROVIDER` | Cost | Needs |
| --- | --- | --- |
| `ollama` (default) | Free, runs locally | Nothing |
| `groq` | Free tier, hosted | `GROQ_API_KEY` from [console.groq.com](https://console.groq.com) |
| `mock` | Free, fixed replies | Nothing |
| `anthropic` | Paid | `ANTHROPIC_API_KEY` |

`LLM_FALLBACKS=groq,mock` sets which providers to try, in order, if the first one fails. Each response names the provider and model that answered.

## API keys and budgets

Every key has its own budget. A `free` key gets 5,000 tokens an hour and a `pro` key 50,000. Change both in `.env`. Redis stores only a hash of each key, so a new key is printed once.

```bash
docker compose exec gateway python -m app.keys create alice --plan pro
docker compose exec gateway python -m app.keys revoke PASTE_KEY
curl localhost:8000/usage -H "X-API-Key: demo-key"
```

## Monitoring

- `/metrics` has Prometheus metrics: requests by status (including 429s), response times, cache hits and misses, tokens per key and provider failures. It needs no key, so do not expose it publicly.
- Logs are JSON, one object per line. Each request has an ID, also sent back in the `X-Request-ID` header. Prompts, replies and API keys are never logged.

## Tests

The tests need a Redis on `localhost:6379` and use its database 15. They use the mock provider, so no key is needed.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```
