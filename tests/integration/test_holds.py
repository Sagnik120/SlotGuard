"""Hold -> confirm, expiry, lazy expiry, sweeper, and the sweeper-vs-confirm race."""

import asyncio

import pytest
from sqlalchemy import text

from app.services.holds import sweep_expired_holds
from tests.conftest import make_resource

pytestmark = pytest.mark.integration

BODY = {"start": "2030-06-01T10:00:00Z", "end": "2030-06-01T11:00:00Z"}


def h(user, key="k"):
    return {"X-User-Id": str(user), "Idempotency-Key": key}


async def expire_now(engine, hold_id):
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE bookings SET expires_at = now() - interval '1 second' WHERE id = :i"), {"i": hold_id})


async def test_hold_blocks_others_and_confirm_writes_outbox(client, engine):
    rid = await make_resource(engine)
    hold = await client.post("/api/v1/holds", json={"resource_id": rid, **BODY}, headers=h(1))
    assert hold.status_code == 201 and hold.json()["status"] == "held" and hold.json()["expires_at"]
    other = await client.post("/api/v1/bookings", json={"resource_id": rid, **BODY}, headers=h(2))
    assert other.status_code == 409

    hid = hold.json()["id"]
    status = (await client.get(f"/api/v1/holds/{hid}", headers={"X-User-Id": "1"})).json()
    assert status["source"] == "redis" and 0 < status["seconds_left"] <= 300

    c1 = await client.post(f"/api/v1/holds/{hid}/confirm", headers={"X-User-Id": "1"})
    c2 = await client.post(f"/api/v1/holds/{hid}/confirm", headers={"X-User-Id": "1"})
    assert c1.status_code == c2.status_code == 200 and c1.json()["status"] == "confirmed"
    async with engine.connect() as conn:
        n = (
            await conn.execute(text("SELECT count(*) FROM outbox WHERE aggregate_id = :i AND topic='booking.confirmed'"), {"i": hid})
        ).scalar()
    assert n == 1  # exactly one event despite the retried confirm


async def test_confirm_after_expiry_is_410(client, engine):
    rid = await make_resource(engine)
    hid = (await client.post("/api/v1/holds", json={"resource_id": rid, **BODY}, headers=h(1))).json()["id"]
    await expire_now(engine, hid)
    r = await client.post(f"/api/v1/holds/{hid}/confirm", headers={"X-User-Id": "1"})
    assert r.status_code == 410 and r.json()["error"]["code"] == "HOLD_EXPIRED"


async def test_expired_hold_is_lazily_released_for_the_next_booker(client, engine):
    rid = await make_resource(engine)
    hid = (await client.post("/api/v1/holds", json={"resource_id": rid, **BODY}, headers=h(1))).json()["id"]
    await expire_now(engine, hid)
    r = await client.post("/api/v1/bookings", json={"resource_id": rid, **BODY}, headers=h(2))
    assert r.status_code == 201  # no sweeper needed
    late = await client.post(f"/api/v1/holds/{hid}/confirm", headers={"X-User-Id": "1"})
    assert late.status_code == 410


async def test_sweeper_expires_in_batches(client, engine):
    rid = await make_resource(engine)
    ids = []
    for i in range(5):
        body = {"resource_id": rid, "start": f"2030-06-0{i + 1}T10:00:00Z", "end": f"2030-06-0{i + 1}T11:00:00Z"}
        ids.append((await client.post("/api/v1/holds", json=body, headers=h(1, f"k{i}"))).json()["id"])
    for i in ids[:3]:
        await expire_now(engine, i)
    assert await sweep_expired_holds(engine, batch=2) == 2
    assert await sweep_expired_holds(engine, batch=2) == 1
    assert await sweep_expired_holds(engine, batch=2) == 0


async def test_release_hold(client, engine):
    rid = await make_resource(engine)
    hid = (await client.post("/api/v1/holds", json={"resource_id": rid, **BODY}, headers=h(1))).json()["id"]
    assert (await client.delete(f"/api/v1/holds/{hid}", headers={"X-User-Id": "1"})).json()["status"] == "cancelled"
    assert (await client.post("/api/v1/bookings", json={"resource_id": rid, **BODY}, headers=h(2))).status_code == 201
    assert (await client.delete(f"/api/v1/holds/{hid}", headers={"X-User-Id": "1"})).status_code == 404


async def test_confirm_racing_sweeper_has_exactly_one_winner(client, engine):
    """Run 30 rounds of: hold expires exactly now; confirm and sweeper fire together."""
    rid = await make_resource(engine)
    for i in range(30):
        body = {"resource_id": rid, "start": f"2031-01-01T{i % 24:02d}:00:00Z", "end": f"2031-01-01T{i % 24:02d}:30:00Z"}
        if i >= 24:
            body = {"resource_id": rid, "start": f"2031-01-02T{i % 24:02d}:00:00Z", "end": f"2031-01-02T{i % 24:02d}:30:00Z"}
        hid = (await client.post("/api/v1/holds", json=body, headers=h(1, f"race{i}"))).json()["id"]
        async with engine.begin() as conn:  # expires ~5ms from now: genuinely racy
            await conn.execute(text("UPDATE bookings SET expires_at = now() + interval '5 milliseconds' WHERE id = :i"), {"i": hid})
        await asyncio.sleep(0.004)
        confirm, swept = await asyncio.gather(
            client.post(f"/api/v1/holds/{hid}/confirm", headers={"X-User-Id": "1"}),
            sweep_expired_holds(engine, batch=100),
        )
        async with engine.connect() as conn:
            final = (await conn.execute(text("SELECT status FROM bookings WHERE id = :i"), {"i": hid})).scalar()
        if confirm.status_code == 200:
            assert final == "confirmed"
        else:
            assert confirm.status_code == 410 and final in ("expired", "held")
