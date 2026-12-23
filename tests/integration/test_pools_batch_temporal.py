"""Capacity counters, multi-resource atomic batches (deadlock-free), and PG18 temporal cancel."""

import asyncio

import pytest
from sqlalchemy import text

from app.db.sql import audit_double_bookings
from app.domain import BookingRequest, TimeRange
from app.services.booking import BookingService
from app.strategies.temporal import TemporalPKStrategy
from tests.conftest import ADMIN, make_resource

pytestmark = pytest.mark.integration


async def test_counter_pool_never_oversells(client, engine):
    pool = (await client.post("/api/v1/pools", json={"name": "Hall A", "capacity": 5}, headers=ADMIN)).json()
    results = await asyncio.gather(
        *[client.post(f"/api/v1/pools/{pool['id']}/claims", headers={"X-User-Id": str(u)}) for u in range(1, 31)]
    )
    codes = [r.status_code for r in results]
    assert codes.count(200) == 5 and codes.count(409) == 25
    async with engine.connect() as conn:
        booked, claims = (await conn.execute(text("SELECT booked, (SELECT count(*) FROM seat_claims) FROM seat_pools"))).one()
    assert booked == claims == 5


async def test_counter_claim_is_idempotent_and_404(client):
    pool = (await client.post("/api/v1/pools", json={"name": "Lab", "capacity": 3}, headers=ADMIN)).json()
    a = await client.post(f"/api/v1/pools/{pool['id']}/claims", headers={"X-User-Id": "1"})
    b = await client.post(f"/api/v1/pools/{pool['id']}/claims", headers={"X-User-Id": "1"})
    assert a.json()["booked"] == b.json()["booked"] == 1 and b.json()["replayed"] is True
    assert (await client.post("/api/v1/pools/999/claims", headers={"X-User-Id": "1"})).status_code == 404


async def test_batch_is_all_or_nothing(client, engine):
    r1, r2 = await make_resource(engine), await make_resource(engine)
    slot = {"start": "2030-09-01T10:00:00Z", "end": "2030-09-01T11:00:00Z"}
    await client.post("/api/v1/bookings", json={"resource_id": r2, **slot}, headers={"X-User-Id": "2", "Idempotency-Key": "x"})
    r = await client.post(
        "/api/v1/bookings/batch",
        json={"items": [{"resource_id": r1, **slot}, {"resource_id": r2, **slot}]},
        headers={"X-User-Id": "1", "Idempotency-Key": "batch"},
    )
    assert r.status_code == 409
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM bookings WHERE resource_id = :r"), {"r": r1})).scalar() == 0


async def test_batch_success_and_replay(client, engine):
    r1, r2 = await make_resource(engine), await make_resource(engine)
    body = {
        "items": [
            {"resource_id": r2, "start": "2030-09-01T10:00:00Z", "end": "2030-09-01T11:00:00Z"},
            {"resource_id": r1, "start": "2030-09-01T10:00:00Z", "end": "2030-09-01T11:00:00Z"},
        ]
    }
    a = await client.post("/api/v1/bookings/batch", json=body, headers={"X-User-Id": "1", "Idempotency-Key": "b"})
    b = await client.post("/api/v1/bookings/batch", json=body, headers={"X-User-Id": "1", "Idempotency-Key": "b"})
    assert a.status_code == 201 and [x["id"] for x in a.json()] == [x["id"] for x in b.json()]


async def test_opposite_order_batches_never_deadlock(engine):
    """40 batches over the same two resources, half listing them A,B and half B,A.

    Sorted lock acquisition means no hold-and-wait cycle, so no 40P01 and no errors."""
    a, b = await make_resource(engine), await make_resource(engine)
    svc = BookingService(engine)
    base = 0

    async def batch(i):
        start = f"2032-01-{1 + i // 20:02d}T{i % 20:02d}:00:00+00:00"
        from datetime import datetime, timedelta

        s = datetime.fromisoformat(start)
        rng = TimeRange(s, s + timedelta(minutes=30))
        order = [(a, rng), (b, rng)] if i % 2 else [(b, rng), (a, rng)]
        return await svc.book_many(1000 + i, order, f"dl{i}")

    results = await asyncio.gather(*[batch(i + base) for i in range(40)], return_exceptions=True)
    assert [r for r in results if isinstance(r, Exception)] == []
    async with engine.connect() as conn:
        assert await audit_double_bookings(conn, "bookings") == 0


async def test_temporal_pk_cancel_deletes_and_frees(engine):
    rid = await make_resource(engine)
    from datetime import UTC, datetime

    rng = TimeRange(datetime(2030, 1, 1, 10, tzinfo=UTC), datetime(2030, 1, 1, 11, tzinfo=UTC))
    strat = TemporalPKStrategy()
    svc = BookingService(engine)
    first = await svc.book(strat, BookingRequest(1, rid, rng, "t1"))
    assert (await svc.book(strat, BookingRequest(2, rid, rng, "t2"))).outcome.value == "conflict"
    await svc.cancel_temporal(first.booking.id, 1)
    assert (await svc.book(strat, BookingRequest(2, rid, rng, "t3"))).outcome.value == "created"
