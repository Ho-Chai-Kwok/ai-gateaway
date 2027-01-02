# AI Gateway

[![CI](https://github.com/Ho-Chai-Kwok/ai-gateaway/actions/workflows/ci.yml/badge.svg)](https://github.com/Ho-Chai-Kwok/ai-gateaway/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![MIT licence](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

A rate-limiting, cost-controlling gateway in front of any LLM API. It runs for free on local models.

![Three prompts are answered, a repeated prompt comes from the cache for 0 tokens, and a burst of 15 gets some 429s](docs/demo.gif)

Under load, **10,000 requests from 200 concurrent users sharing one key spent 0 tokens over its budget** ([benchmarks](#benchmarks)).

## Why it exists

LLM calls are billed by the token, and one long prompt can cost as much as a hundred short ones. Limiting the number of requests does not limit the bill, so this gateway limits tokens.

- **Token budgets:** every API key has a plan with its own hourly budget.
- **Model routing:** short, simple prompts go to a small model and hard ones to a large model.
- **Caching:** a repeated prompt is answered from Redis, for 0 tokens.
- **Fallback:** if a provider fails, the next one answers.
- **Streaming:** replies can be sent piece by piece as the model writes them.
- **Monitoring:** Prometheus metrics and JSON logs with request IDs.

## How a request flows

```mermaid
flowchart TD
    A[POST /chat] --> B{Known API key?}
    B -- no --> E1[401]
    B -- yes --> C[Pick small or large model]
    C --> D{In the cache?}
    D -- yes --> E2[200, 0 tokens]
    D -- no --> F{Reserve the worst-case cost}
    F -- not enough tokens --> E3[429]
    F -- reserved --> G[Call the provider, then its fallbacks]
    G -- all failed --> H[Refund everything] --> E4[502]
    G -- answered --> I[Charge the real cost, refund the rest]
    I --> J[Cache the answer if it is complete] --> E5[200]
```

## Design decisions

- **The budget check is one Lua script.** Checking and then deducting in Python would let two requests spend the same tokens. Redis runs a script without interruption, so they cannot. A test sends 50 requests at once to a bucket that fits 10, and exactly 10 succeed.
- **Reserve first, settle after.** The length of a reply is unknown until it is finished. The gateway holds the most a call could cost, then refunds what was not used. A failed call gets everything back.
- **Streams are billed however they end.** The bill is settled when the last piece arrives. If the client hangs up first, the gateway stops the model and charges an estimate for the prompt and the text so far, so hanging up does not make a reply free.
- **Redis keeps the time.** Clocks on different servers drift apart. The script uses Redis's own `TIME`, so every gateway refills a bucket at the same rate.
- **Only complete answers are cached.** A reply cut off at the token limit would otherwise be served cut off until it expired. Answers from a fallback are not cached either, so they do not outlive the outage.
- **Redis stores only a hash of each API key.** Someone who reads the database cannot use the keys.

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

The first prompt is slow while the model loads. To skip the download, set `LLM_PROVIDER=mock` in `.env` and get fixed replies.

## Benchmarks

Measured with [Locust](https://locust.io) and the mock provider, so the numbers are the gateway's own cost and not the model's. One gateway process, Redis and Locust shared a 4-core cloud machine (Intel Xeon, 2.1 GHz).

| Test | Requests/s | p50 | p95 |
| --- | --- | --- | --- |
| About 100 requests/s, new prompts | 47 | 3 ms | 4 ms |
| About 100 requests/s, cache hits | 51 | 3 ms | 4 ms |
| As fast as possible, 50 users | 847 | 57 ms | 78 ms |

| Overspend test | Result |
| --- | --- |
| Requests, from 200 concurrent users on one key | 10,000 |
| Answered, the rest got 429 | 177 |
| Budget, including refill during the test | 5,013 tokens |
| Charged | 4,425 tokens |
| **Overspend** | **0 tokens** |

To run them yourself, see [benchmarks](benchmarks/README.md).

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

A `free` key gets 5,000 tokens an hour and a `pro` key 50,000. Change both in `.env`. A new key is printed once and cannot be read again.

```bash
docker compose exec gateway python -m app.keys create alice --plan pro
docker compose exec gateway python -m app.keys revoke PASTE_KEY
curl localhost:8000/usage -H "X-API-Key: demo-key"
```

## API reference

With the gateway running, open [localhost:8000/docs](http://localhost:8000/docs) for interactive docs.

| Endpoint | What it does |
| --- | --- |
| `POST /chat` | Answer a prompt. Add `"stream": true` to get the reply as it is written |
| `GET /usage` | What your key has spent and has left |
| `GET /metrics` | Prometheus metrics: requests by status, response times, cache hits, tokens per key, provider failures. Needs no key, so do not expose it publicly |
| `GET /health` | Whether the gateway can reach Redis |

To watch a reply arrive piece by piece:

```bash
curl -N localhost:8000/chat \
  -H "X-API-Key: demo-key" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Tell me a joke", "stream": true}'
```

The stream is made of [server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events): a `text` event for each piece, then `done` with the provider, model and tokens used, or `error` if the provider fails partway.

Logs are JSON, one object per line. Each request has an ID, also sent back in the `X-Request-ID` header. Prompts, replies and API keys are never logged.

## Tests

The tests need a Redis on `localhost:6379` and use its database 15. They use the mock provider, so no key is needed.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Limitations and next steps

- Routing looks at length and keywords, which is crude. A small classifier would judge difficulty better.
- The cache only matches identical prompts. A semantic cache would also catch rephrased ones.
- A provider that fails partway through a stream ends it with an error. Falling back only works before the first piece is sent.
- A single Redis is a single point of failure. Redis Sentinel or Cluster would fix that.

## Licence

[MIT](LICENSE)
