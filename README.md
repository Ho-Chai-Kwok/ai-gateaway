# AI Gateway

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
