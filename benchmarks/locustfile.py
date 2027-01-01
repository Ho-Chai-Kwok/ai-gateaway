"""Load tests for the gateway. See benchmarks/README.md for how to run them."""

import os
import time
import uuid

import gevent
import requests
from locust import FastHttpUser, between, events, task
from locust.exception import StopUser

KEY = {"X-API-Key": os.environ["GATEWAY_KEY"]}


class ChatUser(FastHttpUser):
    """Half new prompts, half repeated ones that the cache can answer."""

    # Average seconds each user waits between requests. 0 means no wait. The wait
    # is random, so the users do not fall into step and send in bursts.
    pause = float(os.environ.get("PAUSE", "0"))
    wait_time = between(0, 2 * pause)

    def on_start(self):
        self.client.post("/chat", json={"prompt": "repeated"}, headers=KEY, name="warm up")

    @task
    def new_prompt(self):
        self.client.post(
            "/chat", json={"prompt": str(uuid.uuid4())}, headers=KEY, name="new prompt"
        )

    @task
    def cached_prompt(self):
        self.client.post("/chat", json={"prompt": "repeated"}, headers=KEY, name="cache hit")


class OverspendUser(FastHttpUser):
    """Everyone spends one key's budget at once. A 429 is a correct answer here."""

    total = 10_000
    sent = 0
    answered = 0

    @task
    def spend(self):
        if OverspendUser.sent >= self.total:
            raise StopUser
        OverspendUser.sent += 1
        with self.client.post(
            "/chat", json={"prompt": str(uuid.uuid4())}, headers=KEY, catch_response=True
        ) as resp:
            if resp.status_code in (200, 429):
                resp.success()
        OverspendUser.answered += 1
        if OverspendUser.answered == self.total:
            # quit() stops this user too, so it has to run outside of it
            gevent.spawn(self.environment.runner.quit)


def usage(environment):
    return requests.get(f"{environment.host}/usage", headers=KEY, timeout=10).json()


@events.test_start.add_listener
def note_the_start(environment, **_):
    environment.started = time.time()


@events.test_stop.add_listener
def check_the_budget(environment, **_):
    """Compare what the key was charged with the most it was allowed to spend."""
    if OverspendUser.sent == 0:
        return
    spent = usage(environment)
    seconds = time.time() - environment.started
    hourly = spent["tokens_per_hour"]
    # A full bucket, plus what refilled while the test ran
    allowed = hourly + hourly / 3600 * seconds
    over = max(0, spent["total_tokens_used"] - allowed)
    print(
        f"\n{OverspendUser.sent} requests, {spent['total_requests']} within budget. "
        f"Budget {allowed:.0f} tokens, charged {spent['total_tokens_used']}, overspend {over:.0f}"
    )
    if over:
        environment.process_exit_code = 1
