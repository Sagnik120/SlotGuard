import random

import pytest

from app.util.backoff import full_jitter_ms, sleep_backoff


def test_full_jitter_bounded_by_exponential_ceiling():
    rng = random.Random(42)
    for attempt in range(10):
        ceiling = min(200, 5 * 2**attempt)
        samples = [full_jitter_ms(attempt, 5, 200, rng) for _ in range(500)]
        assert all(0 <= s <= ceiling for s in samples)


def test_full_jitter_respects_cap():
    rng = random.Random(1)
    assert max(full_jitter_ms(30, 5, 200, rng) for _ in range(1000)) <= 200


def test_jitter_actually_spreads_retries():
    rng = random.Random(7)
    samples = [round(full_jitter_ms(5, 5, 200, rng)) for _ in range(200)]
    assert len(set(samples)) > 50  # not synchronized: this is what prevents retry storms


def test_negative_attempt_rejected():
    with pytest.raises(ValueError):
        full_jitter_ms(-1, 5, 200)


async def test_sleep_backoff_returns_delay():
    d = await sleep_backoff(0, 1, 2)
    assert 0 <= d <= 1
