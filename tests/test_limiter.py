import asyncio

import pytest
from conftest import REDIS_URL
from redis.asyncio import Redis

from app.limiter import TokenBucket

ALMOST_NO_REFILL = 0.001

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def make_bucket():
    async with Redis.from_url(REDIS_URL, decode_responses=True) as async_redis:
        yield lambda capacity, refill_per_sec: TokenBucket(async_redis, capacity, refill_per_sec)


def pass_time(r, user_id, seconds):
    """Make the bucket look as if it was last touched `seconds` ago."""
    r.hincrbyfloat(f"bucket:{user_id}", "ts", -seconds)


async def test_50_parallel_requests_only_10_fit(make_bucket):
    bucket = make_bucket(capacity=1000, refill_per_sec=ALMOST_NO_REFILL)

    results = await asyncio.gather(*(bucket.consume("alice", 100) for _ in range(50)))

    assert sum(allowed for allowed, _ in results) == 10


async def test_refills_at_the_configured_rate(make_bucket, r):
    bucket = make_bucket(capacity=1000, refill_per_sec=10)
    await bucket.consume("alice", 1000)

    pass_time(r, "alice", 30)

    _, left = await bucket.consume("alice", 0)
    assert left == pytest.approx(300, abs=5)


async def test_never_refills_above_capacity(make_bucket, r):
    bucket = make_bucket(capacity=1000, refill_per_sec=10)
    await bucket.consume("alice", 500)

    pass_time(r, "alice", 10_000)

    assert await bucket.consume("alice", 0) == (True, 1000)


async def test_a_refused_request_costs_nothing(make_bucket):
    bucket = make_bucket(capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    await bucket.consume("alice", 600)

    assert await bucket.consume("alice", 600) == (False, 400)
    assert await bucket.consume("alice", 400) == (True, 0)


async def test_refund_never_goes_above_capacity(make_bucket):
    bucket = make_bucket(capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    await bucket.consume("alice", 100)

    assert await bucket.refund("alice", 500) == 1000


async def test_settle_gives_back_what_was_not_used(make_bucket):
    bucket = make_bucket(capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    await bucket.consume("alice", 600)

    assert await bucket.settle("alice", reserved=600, used=50) == 950


async def test_settle_charges_for_going_over_the_reservation(make_bucket):
    bucket = make_bucket(capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    await bucket.consume("alice", 1000)

    assert await bucket.settle("alice", reserved=1000, used=1200) == -200
    assert (await bucket.consume("alice", 1))[0] is False


async def test_an_empty_bucket_is_not_forgotten_before_it_is_full(make_bucket, r):
    bucket = make_bucket(capacity=1000, refill_per_sec=10)
    await bucket.consume("alice", 1000)
    await bucket.settle("alice", reserved=1000, used=1500)

    # 1,500 tokens to earn back at 10 a second
    assert r.ttl("bucket:alice") >= 149


async def test_negative_amounts_are_rejected(make_bucket):
    bucket = make_bucket(1000, 10)

    with pytest.raises(ValueError):
        await bucket.consume("alice", -1)
    with pytest.raises(ValueError):
        await bucket.refund("alice", -1)
