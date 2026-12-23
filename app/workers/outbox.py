"""Transactional outbox relay + idempotent consumer.

Producer: the booking INSERT and the outbox INSERT commit in ONE transaction (no
dual-write problem: there is no moment where the booking exists but the event doesn't).

Relay: claims a batch with FOR UPDATE SKIP LOCKED (several relays can run side by
side), publishes, marks published_at. A crash after publish but before marking means
the event is published AGAIN on restart, so delivery is **at-least-once**.

Failures: attempts++, next_attempt_at = now() + base * 2^attempts (capped). After
`max_attempts` the row is parked (dead_at) as a dead letter for manual replay.

Consumer: dedupes on booking_id (INSERT ... ON CONFLICT DO NOTHING). Duplicate
deliveries become no-ops, so the *effect* happens once. We never claim "exactly-once".
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import metrics
from app.services.redis_client import RedisGateway

log = logging.getLogger(__name__)
STREAM = "slotguard:notifications"
GROUP = "notifier"


class Publisher(Protocol):
    async def publish(self, event: dict[str, Any]) -> None: ...


class RedisStreamPublisher:
    def __init__(self, redis: RedisGateway) -> None:
        self.redis = redis

    async def publish(self, event: dict[str, Any]) -> None:
        # Bypass `safe()`: the relay WANTS the exception so it can back off and retry.
        await self.redis.client.xadd(STREAM, {"data": json.dumps(event, default=str)}, maxlen=100_000, approximate=True)


class InMemoryPublisher:
    """Test double. `fail_times` simulates a flaky broker."""

    def __init__(self, fail_times: int = 0) -> None:
        self.events: list[dict[str, Any]] = []
        self.fail_times = fail_times

    async def publish(self, event: dict[str, Any]) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("broker unavailable")
        self.events.append(event)


async def relay_once(engine: AsyncEngine, publisher: Publisher, *, batch: int = 100, max_attempts: int = 5) -> dict[str, int]:
    stats = {"published": 0, "failed": 0, "dead": 0}
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT id, topic, aggregate_id, payload, attempts FROM outbox "
                    "WHERE published_at IS NULL AND dead_at IS NULL AND next_attempt_at <= now() "
                    "ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED"
                ),
                {"n": batch},
            )
        ).all()
        for row in rows:
            event = {"outbox_id": row.id, "topic": row.topic, "aggregate_id": row.aggregate_id, "payload": row.payload}
            try:
                await publisher.publish(event)
            except Exception as exc:  # noqa: BLE001 - any broker failure is retryable
                attempts = row.attempts + 1
                dead = attempts >= max_attempts
                await conn.execute(
                    text(
                        "UPDATE outbox SET attempts = CAST(:a AS int), last_error = :e, "
                        "next_attempt_at = now() + make_interval(secs => LEAST(60.0, power(2.0, CAST(:a AS int)))), "
                        "dead_at = CASE WHEN CAST(:dead AS boolean) THEN now() END WHERE id = :i"
                    ),
                    {"a": attempts, "e": str(exc)[:500], "dead": dead, "i": row.id},
                )
                stats["dead" if dead else "failed"] += 1
                (metrics.OUTBOX_DEAD if dead else metrics.OUTBOX_FAILED).inc()
                continue
            await conn.execute(text("UPDATE outbox SET published_at = now(), attempts = attempts + 1 WHERE id = :i"), {"i": row.id})
            stats["published"] += 1
            metrics.OUTBOX_PUBLISHED.inc()
        backlog = (await conn.execute(text("SELECT count(*) FROM outbox WHERE published_at IS NULL AND dead_at IS NULL"))).scalar_one()
        metrics.OUTBOX_LAG.set(backlog)
    return stats


class NotificationConsumer:
    """Idempotent consumer. `sender` is the side effect (email/webhook); called at most once per booking."""

    def __init__(self, engine: AsyncEngine, sender: Callable[[dict[str, Any]], Awaitable[None]] | None = None) -> None:
        self.engine = engine
        self.sender = sender

    async def handle(self, event: dict[str, Any]) -> bool:
        if event.get("topic") != "booking.confirmed":
            return False
        payload = event["payload"] if isinstance(event["payload"], dict) else json.loads(event["payload"])
        async with self.engine.begin() as conn:
            first = (
                await conn.execute(
                    text(
                        "INSERT INTO notifications (booking_id, outbox_id) VALUES (:b, :o) "
                        "ON CONFLICT (booking_id) DO NOTHING RETURNING booking_id"
                    ),
                    {"b": payload["booking_id"], "o": event["outbox_id"]},
                )
            ).first()
            if first is None:
                metrics.NOTIFICATIONS.labels("duplicate").inc()
                return False
            # Side effect inside the dedupe transaction: if sending raises, the dedupe row
            # rolls back too and the redelivered event will try again.
            if self.sender:
                await self.sender(payload)
        metrics.NOTIFICATIONS.labels("sent").inc()
        return True


async def consume_stream_once(redis: RedisGateway, consumer: NotificationConsumer, name: str = "worker-1", count: int = 100) -> int:
    r = redis.client
    try:
        await r.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    except Exception:  # noqa: BLE001 - BUSYGROUP: already exists
        pass
    # BLOCK must finish inside the socket timeout, or every idle poll surfaces as a TimeoutError
    # (the API process shares its 250 ms gateway with the in-process workers).
    block_ms = max(10, min(1000, int(getattr(redis, "socket_timeout", 2.0) * 1000 * 0.6)))
    resp = await r.xreadgroup(GROUP, name, {STREAM: ">"}, count=count, block=block_ms)
    handled = 0
    for _stream, messages in resp or []:
        for msg_id, fields in messages:
            await consumer.handle(json.loads(fields["data"]))
            await r.xack(STREAM, GROUP, msg_id)  # ack AFTER the dedupe commit
            handled += 1
    return handled
