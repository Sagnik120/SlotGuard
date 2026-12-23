"""Background workers: hold sweeper, outbox relay, notification consumer, lock sampler.

Run as its own process (`python -m app.workers.runner`) so API latency is never affected by
housekeeping, or inside the API with SLOTGUARD_RUN_WORKERS_IN_API=true for small demos.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import metrics
from app.config import Settings, get_settings
from app.db.engine import make_engine, pool_stats
from app.services.availability import AvailabilityService
from app.services.holds import sweep_expired_holds
from app.services.redis_client import RedisGateway
from app.workers.outbox import NotificationConsumer, RedisStreamPublisher, consume_stream_once, relay_once

log = logging.getLogger("slotguard.workers")

LOCK_SAMPLE_SQL = text(
    """
    SELECT count(*) AS waiters,
           coalesce(extract(epoch FROM max(now() - query_start)), 0) AS max_wait
    FROM pg_stat_activity
    WHERE wait_event_type = 'Lock' AND datname = current_database()
    """
)


async def _loop(name: str, interval: float, fn: Callable[[], Awaitable[object]], stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await fn()
        except Exception:  # noqa: BLE001 - a worker loop must survive transient failures
            log.exception("worker %s iteration failed", name)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass


async def sample_locks(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        row = (await conn.execute(LOCK_SAMPLE_SQL)).one()
    metrics.DB_LOCK_WAITERS.set(row.waiters)
    metrics.DB_LOCK_WAIT_MAX.set(float(row.max_wait))
    stats = pool_stats(engine)
    metrics.DB_POOL_CHECKED_OUT.set(stats["checked_out"])


async def _send_email(payload: dict) -> None:
    log.info("notify user=%s booking=%s", payload.get("user_id"), payload.get("booking_id"))


def worker_tasks(settings: Settings, engine: AsyncEngine, redis: RedisGateway, stop: asyncio.Event) -> list[asyncio.Task]:
    availability = AvailabilityService(engine, redis, settings.availability_cache_ttl_s)
    publisher = RedisStreamPublisher(redis)
    consumer = NotificationConsumer(engine, _send_email)
    return [
        asyncio.create_task(
            _loop("sweeper", settings.sweeper_interval_s, lambda: sweep_expired_holds(engine, settings.sweeper_batch, availability), stop)
        ),
        asyncio.create_task(
            _loop(
                "outbox",
                settings.outbox_interval_s,
                lambda: relay_once(engine, publisher, batch=settings.outbox_batch, max_attempts=settings.outbox_max_attempts),
                stop,
            )
        ),
        asyncio.create_task(_loop("consumer", 0.1, lambda: consume_stream_once(redis, consumer), stop)),
        asyncio.create_task(_loop("lock_sampler", 1.0, lambda: sample_locks(engine), stop)),
    ]


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    engine = make_engine(settings, pool_size=5)
    redis = RedisGateway(settings.redis_url, socket_timeout=2.0)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    tasks = worker_tasks(settings, engine, redis, stop)
    log.info("workers started: %d loops", len(tasks))
    await stop.wait()
    await asyncio.gather(*tasks, return_exceptions=True)
    await redis.close()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
