"""Availability search with multirange algebra and generation-stamped cache-aside."""

from datetime import UTC, datetime

import pytest

from app.domain import TimeRange
from app.services.availability import AvailabilityService
from app.services.redis_client import RedisGateway
from tests.conftest import make_resource

pytestmark = pytest.mark.integration


def dt(s):
    return datetime.fromisoformat(s).replace(tzinfo=UTC)


async def book(client, rid, s, e, user=1, key=None):
    r = await client.post(
        "/api/v1/bookings",
        json={"resource_id": rid, "start": s + "Z", "end": e + "Z"},
        headers={"X-User-Id": str(user), "Idempotency-Key": key or f"{rid}-{s}"},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_free_gaps_computed_by_postgres(client, engine):
    rid = await make_resource(engine)
    await book(client, rid, "2030-05-01T09:00:00", "2030-05-01T10:00:00")
    await book(client, rid, "2030-05-01T12:00:00", "2030-05-01T13:30:00")
    r = await client.get(f"/api/v1/resources/{rid}/availability", params={"from": "2030-05-01T08:00:00Z", "to": "2030-05-01T14:00:00Z"})
    free = [(f["start"][11:16], f["end"][11:16]) for f in r.json()["free"]]
    assert free == [("08:00", "09:00"), ("10:00", "12:00"), ("13:30", "14:00")]


async def test_cancelled_and_expired_do_not_block(client, engine):
    rid = await make_resource(engine)
    b = await book(client, rid, "2030-05-01T09:00:00", "2030-05-01T10:00:00")
    await client.post(f"/api/v1/bookings/{b['id']}/cancel", headers={"X-User-Id": "1"})
    r = await client.get(f"/api/v1/resources/{rid}/availability", params={"from": "2030-05-01T08:00:00Z", "to": "2030-05-01T11:00:00Z"})
    assert len(r.json()["free"]) == 1


async def test_cache_hit_then_invalidated_by_write(engine, redis_gw, client):
    rid = await make_resource(engine)
    svc = AvailabilityService(engine, redis_gw, ttl_s=60)
    w = TimeRange(dt("2030-05-01T00:00:00"), dt("2030-05-02T00:00:00"))
    first = await svc.free_slots(rid, w)
    assert first == [(w.start, w.end)]
    assert await redis_gw.client.keys(f"avail:v1:{rid}:*")  # populated
    # simulate a write through the API path -> generation bump
    await svc.invalidate(rid)
    async with engine.begin() as conn:
        from sqlalchemy import text

        await conn.execute(
            text("INSERT INTO bookings (resource_id,user_id,during,idem_key,request_hash) VALUES (:r,1,tstzrange(:s,:e),'x','h')"),
            {"r": rid, "s": dt("2030-05-01T10:00:00"), "e": dt("2030-05-01T11:00:00")},
        )
    await svc.invalidate(rid)
    after = await svc.free_slots(rid, w)
    assert len(after) == 2  # fresh, not the stale cached full-day value


async def test_api_write_invalidates_cache(client, engine):
    rid = await make_resource(engine)
    params = {"from": "2030-05-01T00:00:00Z", "to": "2030-05-02T00:00:00Z"}
    assert len((await client.get(f"/api/v1/resources/{rid}/availability", params=params)).json()["free"]) == 1
    await book(client, rid, "2030-05-01T10:00:00", "2030-05-01T11:00:00")
    assert len((await client.get(f"/api/v1/resources/{rid}/availability", params=params)).json()["free"]) == 2


async def test_multi_day_window_merges_across_midnight(engine, redis_gw):
    rid = await make_resource(engine)
    svc = AvailabilityService(engine, redis_gw)
    w = TimeRange(dt("2030-05-01T20:00:00"), dt("2030-05-03T04:00:00"))
    assert await svc.free_slots(rid, w) == [(w.start, w.end)]  # 3 cached day pieces, one merged gap


async def test_redis_down_falls_back_to_db(engine):
    rid = await make_resource(engine)
    dead = RedisGateway("redis://localhost:1/0", socket_timeout=0.05)
    svc = AvailabilityService(engine, dead)
    w = TimeRange(dt("2030-05-01T00:00:00"), dt("2030-05-01T06:00:00"))
    assert await svc.free_slots(rid, w) == [(w.start, w.end)]
    await dead.close()


async def test_window_limits_and_404(client, engine):
    rid = await make_resource(engine)
    too_big = await client.get(
        f"/api/v1/resources/{rid}/availability", params={"from": "2030-01-01T00:00:00Z", "to": "2030-03-01T00:00:00Z"}
    )
    assert too_big.status_code == 422
    missing = await client.get(
        "/api/v1/resources/424242/availability", params={"from": "2030-01-01T00:00:00Z", "to": "2030-01-02T00:00:00Z"}
    )
    assert missing.status_code == 404
