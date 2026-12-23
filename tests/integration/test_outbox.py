"""Transactional outbox: atomic with the booking, retry with backoff, dead letter, idempotent consumer."""

import pytest
from sqlalchemy import text

from app.workers.outbox import InMemoryPublisher, NotificationConsumer, RedisStreamPublisher, consume_stream_once, relay_once
from tests.conftest import make_resource

pytestmark = pytest.mark.integration


async def confirmed_booking(client, engine, n=1):
    rid = await make_resource(engine)
    for i in range(n):
        r = await client.post(
            "/api/v1/bookings",
            json={"resource_id": rid, "start": f"2030-07-0{i + 1}T10:00:00Z", "end": f"2030-07-0{i + 1}T11:00:00Z"},
            headers={"X-User-Id": "1", "Idempotency-Key": f"o{i}"},
        )
        assert r.status_code == 201


async def test_booking_and_event_commit_atomically(client, engine):
    await confirmed_booking(client, engine, 3)
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM outbox"))).scalar() == 3
    # a rejected booking must NOT leave an event behind
    rid = (await client.get("/api/v1/resources")).json()["items"][0]["id"]
    r = await client.post(
        "/api/v1/bookings",
        json={"resource_id": rid, "start": "2030-07-01T10:00:00Z", "end": "2030-07-01T11:00:00Z"},
        headers={"X-User-Id": "2", "Idempotency-Key": "dup"},
    )
    assert r.status_code == 409
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM outbox"))).scalar() == 3


async def test_relay_publishes_and_marks(client, engine):
    await confirmed_booking(client, engine, 2)
    pub = InMemoryPublisher()
    assert (await relay_once(engine, pub))["published"] == 2
    assert (await relay_once(engine, pub))["published"] == 0  # nothing re-sent
    assert {e["topic"] for e in pub.events} == {"booking.confirmed"}


async def test_relay_backs_off_then_dead_letters(client, engine):
    await confirmed_booking(client, engine, 1)
    pub = InMemoryPublisher(fail_times=100)
    for attempt in range(3):
        async with engine.begin() as conn:  # skip the backoff wait
            await conn.execute(text("UPDATE outbox SET next_attempt_at = now()"))
        stats = await relay_once(engine, pub, max_attempts=3)
        assert stats["dead" if attempt == 2 else "failed"] == 1
    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT attempts, dead_at, last_error, next_attempt_at > now() AS backoff FROM outbox"))).one()
    assert row.attempts == 3 and row.dead_at is not None and "broker" in row.last_error


async def test_failure_schedules_backoff(client, engine):
    await confirmed_booking(client, engine, 1)
    await relay_once(engine, InMemoryPublisher(fail_times=1))
    assert (await relay_once(engine, InMemoryPublisher()))["published"] == 0  # not due yet
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE outbox SET next_attempt_at = now()"))
    assert (await relay_once(engine, InMemoryPublisher()))["published"] == 1


async def test_consumer_dedupes_redelivery(client, engine):
    await confirmed_booking(client, engine, 1)
    pub = InMemoryPublisher()
    await relay_once(engine, pub)
    sent = []

    async def sender(p):
        sent.append(p["booking_id"])

    consumer = NotificationConsumer(engine, sender)
    event = pub.events[0]
    assert await consumer.handle(event) is True
    assert await consumer.handle(event) is False  # at-least-once delivery, effect once
    assert await consumer.handle(event) is False
    assert sent == [event["payload"]["booking_id"]]


async def test_consumer_failure_rolls_back_dedupe_row(client, engine):
    await confirmed_booking(client, engine, 1)
    pub = InMemoryPublisher()
    await relay_once(engine, pub)

    async def broken(_):
        raise RuntimeError("smtp down")

    with pytest.raises(RuntimeError):
        await NotificationConsumer(engine, broken).handle(pub.events[0])
    assert await NotificationConsumer(engine).handle(pub.events[0]) is True  # redelivery succeeds


async def test_end_to_end_through_redis_stream(client, engine, redis_gw):
    await confirmed_booking(client, engine, 2)
    await relay_once(engine, RedisStreamPublisher(redis_gw))
    handled = await consume_stream_once(redis_gw, NotificationConsumer(engine))
    assert handled == 2
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM notifications"))).scalar() == 2
