"""Exponential backoff with *full jitter* (AWS Architecture Blog, 2015).

Without jitter, N clients that conflicted together retry together and conflict again:
a retry storm. Full jitter spreads the retries uniformly in [0, min(cap, base * 2^attempt)].
"""

from __future__ import annotations

import asyncio
import random


def full_jitter_ms(attempt: int, base_ms: float, cap_ms: float, rng: random.Random | None = None) -> float:
    if attempt < 0:
        raise ValueError("attempt must be >= 0")
    ceiling = min(cap_ms, base_ms * (2**attempt))
    return (rng or random).uniform(0, ceiling)


async def sleep_backoff(attempt: int, base_ms: float, cap_ms: float) -> float:
    delay = full_jitter_ms(attempt, base_ms, cap_ms)
    await asyncio.sleep(delay / 1000)
    return delay
