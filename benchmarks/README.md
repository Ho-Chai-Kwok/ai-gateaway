# Benchmarks

These commands produced the numbers in the main README. They need Redis on `localhost:6379`, and use its database 3.

Start the gateway with the mock provider, and a pro plan too big to run out:

```bash
source .venv/bin/activate
pip install -r requirements.txt locust==2.49.0
export REDIS_URL=redis://localhost:6379/3 LLM_PROVIDER=mock PRO_TOKENS_PER_HOUR=1000000000
uvicorn app.main:app --port 8101 2> /dev/null
```

In a second terminal, set the same `REDIS_URL` and run the tests:

```bash
source .venv/bin/activate
export REDIS_URL=redis://localhost:6379/3
locust_run="locust -f benchmarks/locustfile.py --headless --only-summary --host http://localhost:8101"

# As fast as possible
GATEWAY_KEY=$(python -m app.keys create bench --plan pro) sh -c "$locust_run ChatUser -u 50 -r 50 -t 20s"

# About 100 requests a second
GATEWAY_KEY=$(python -m app.keys create bench --plan pro) PAUSE=0.2 sh -c "$locust_run ChatUser -u 20 -r 20 -t 20s"

# 10,000 requests against one free key's budget
GATEWAY_KEY=$(python -m app.keys create bench --plan free) sh -c "$locust_run OverspendUser -u 200 -r 200"
```

The last one fails (exit code 1) if the key was charged more than its budget.
