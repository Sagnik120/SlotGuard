"""Redis is an *accelerator*, never the source of truth.

Every call goes through `safe()` with a short socket timeout: if Redis is down or slow
the caller gets `None` and degrades (cache miss, fail-open admission) while correctness
stays with Postgres. A small circuit breaker stops us paying the timeout on every request
during an outage.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

import redis.asyncio as aioredis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)
T = TypeVar("T")


class CircuitBreaker:
    """closed -> (N consecutive failures) -> open for `cooldown_s` -> half-open (one probe)."""

    def __init__(self, failure_threshold: int = 5, cooldown_s: float = 5.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_s = cooldown_s
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if self.clock() - self.opened_at >= self.cooldown_s else "open"

    def allow(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold or self.state == "half_open":
            self.opened_at = self.clock()


class RedisGateway:
    def __init__(self, url: str, *, socket_timeout: float = 0.25) -> None:
        self.client: aioredis.Redis = aioredis.from_url(
            url, decode_responses=True, socket_timeout=socket_timeout, socket_connect_timeout=socket_timeout
        )
        self.socket_timeout = socket_timeout
        self.breaker = CircuitBreaker()

    async def safe(self, fn: Callable[[aioredis.Redis], Awaitable[T]], default: T | None = None) -> T | None:
        if not self.breaker.allow():
            return default
        try:
            out = await fn(self.client)
        except (RedisError, OSError, TimeoutError) as exc:
            self.breaker.record_failure()
            log.warning("redis degraded: %s (breaker=%s)", exc.__class__.__name__, self.breaker.state)
            return default
        self.breaker.record_success()
        return out

    async def ping(self) -> bool:
        return bool(await self.safe(lambda r: r.ping(), default=False))

    async def close(self) -> None:
        await self.client.aclose()
