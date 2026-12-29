from concurrent.futures import ThreadPoolExecutor

import pytest

from app.limiter import TokenBucket

ALMOST_NO_REFILL = 0.001


def pass_time(r, user_id, seconds):
    """Make the bucket look as if it was last touched `seconds` ago."""
    r.hincrbyfloat(f"bucket:{user_id}", "ts", -seconds)


def test_50_parallel_requests_only_10_fit(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=ALMOST_NO_REFILL)

    with ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(lambda _: bucket.consume("alice", 100), range(50)))

    assert sum(allowed for allowed, _ in results) == 10


def test_refills_at_the_configured_rate(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=10)
    bucket.consume("alice", 1000)

    pass_time(r, "alice", 30)

    _, left = bucket.consume("alice", 0)
    assert left == pytest.approx(300, abs=5)


def test_never_refills_above_capacity(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=10)
    bucket.consume("alice", 500)

    pass_time(r, "alice", 10_000)

    assert bucket.consume("alice", 0) == (True, 1000)


def test_a_refused_request_costs_nothing(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    bucket.consume("alice", 600)

    assert bucket.consume("alice", 600) == (False, 400)
    assert bucket.consume("alice", 400) == (True, 0)


def test_refund_never_goes_above_capacity(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    bucket.consume("alice", 100)

    assert bucket.refund("alice", 500) == 1000


def test_settle_gives_back_what_was_not_used(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    bucket.consume("alice", 600)

    assert bucket.settle("alice", reserved=600, used=50) == 950


def test_settle_charges_for_going_over_the_reservation(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=ALMOST_NO_REFILL)
    bucket.consume("alice", 1000)

    assert bucket.settle("alice", reserved=1000, used=1200) == -200
    assert bucket.consume("alice", 1)[0] is False


def test_an_empty_bucket_is_not_forgotten_before_it_is_full(r):
    bucket = TokenBucket(r, capacity=1000, refill_per_sec=10)
    bucket.consume("alice", 1000)
    bucket.settle("alice", reserved=1000, used=1500)

    # 1,500 tokens to earn back at 10 a second
    assert r.ttl("bucket:alice") >= 149


def test_negative_amounts_are_rejected(r):
    bucket = TokenBucket(r)

    with pytest.raises(ValueError):
        bucket.consume("alice", -1)
    with pytest.raises(ValueError):
        bucket.refund("alice", -1)
