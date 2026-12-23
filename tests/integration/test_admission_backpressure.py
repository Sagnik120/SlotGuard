"""Token bucket, virtual waiting room (FIFO fairness), and pool-exhaustion backpressure."""

import asyncio

import pytest

from app.services.admission import TokenBucket, WaitingRoom
from tests.conftest import make_resource

pytestmark = pytest.mark.integration


async def test_token_bucket_allows_burst_then_rejects(redis_gw):
    tb = TokenBucket(redis_gw, capacity=5, refill_per_s=1, key="rl:test")
    decisions = [await tb.take() for _ in range(8)]
    assert [d.allowed for d in decisions] == [True] * 5 + [False] * 3
    assert 0 < decisions[-1].retry_after_s <= 1


async def test_token_bucket_refills(redis_gw):
    tb = TokenBucket(redis_gw, capacity=2, refill_per_s=50, key="rl:refill")
    assert (await tb.take()).allowed and (await tb.take()).allowed
    assert not (await tb.take()).allowed
    await asyncio.sleep(0.05)
    assert (await tb.take()).allowed


async def test_token_bucket_is_atomic_under_concurrency(redis_gw):
    tb = TokenBucket(redis_gw, capacity=20, refill_per_s=0.001, key="rl:atomic")
    results = await asyncio.gather(*[tb.take() for _ in range(100)])
    assert sum(d.allowed for d in results) == 20  # Lua script: no lost updates


async def test_token_bucket_fails_open_when_redis_down():
    from app.services.redis_client import RedisGateway

    dead = RedisGateway("redis://localhost:1/0", socket_timeout=0.05)
    d = await TokenBucket(dead, 1, 1).take()
    assert d.allowed and d.degraded
    await dead.close()


async def test_waiting_room_admits_in_fifo_order(redis_gw):
    room = WaitingRoom(redis_gw, admit_per_s=20, secret="s")
    tickets = [await room.join("exam", uid) for uid in range(1, 41)]
    assert [t.ticket for t in tickets] == list(range(1, 41))
    assert (await room.join("exam", 5)).ticket == 5  # re-join keeps your place
    admitted_order = []
    for _ in range(60):
        for t in tickets:
            if t.user_id not in admitted_order and (await room.status("exam", t.user_id, t.ticket)).admitted:
                admitted_order.append(t.user_id)
        if len(admitted_order) == 40:
            break
        await asyncio.sleep(0.1)
    assert admitted_order == list(range(1, 41))  # strictly first come, first served


async def test_waiting_room_does_not_bank_idle_credit(redis_gw):
    room = WaitingRoom(redis_gw, admit_per_s=100, secret="s")
    await room.join("idle", 1)
    await asyncio.sleep(0.3)  # 30 tickets of credit would accrue if uncapped
    burst = [await room.join("idle", u) for u in range(2, 40)]
    assert sum(t.admitted for t in burst) < 10


async def test_booking_requires_admission_token_when_waiting_room_on(client_factory, engine):
    async with client_factory(waiting_room_enabled=True, waiting_room_admit_per_s=1000) as (c, _app):
        rid = await make_resource(engine)
        body = {"resource_id": rid, "start": "2030-08-01T10:00:00Z", "end": "2030-08-01T11:00:00Z"}
        h = {"X-User-Id": "9", "Idempotency-Key": "w1"}
        assert (await c.post("/api/v1/bookings", json=body, headers=h)).json()["error"]["code"] == "ADMISSION_REQUIRED"
        t = (await c.post("/api/v1/queue/registration/join", headers={"X-User-Id": "9"})).json()
        for _ in range(20):
            if t["admitted"]:
                break
            await asyncio.sleep(0.05)
            t = (await c.get(f"/api/v1/queue/registration/status?ticket={t['ticket']}", headers={"X-User-Id": "9"})).json()
        r = await c.post("/api/v1/bookings", json=body, headers=h | {"X-Admission-Token": t["admission_token"]})
        assert r.status_code == 201, r.text


async def test_rate_limited_booking_returns_429_with_retry_after(client_factory, engine):
    async with client_factory(rate_limit_enabled=True, rate_limit_capacity=3, rate_limit_refill_per_s=0.5) as (c, _app):
        rid = await make_resource(engine)
        codes = []
        for i in range(6):
            r = await c.post(
                "/api/v1/bookings",
                json={"resource_id": rid, "start": f"2030-08-0{i + 1}T10:00:00Z", "end": f"2030-08-0{i + 1}T11:00:00Z"},
                headers={"X-User-Id": "1", "Idempotency-Key": f"r{i}"},
            )
            codes.append(r.status_code)
        assert codes[:3] == [201, 201, 201] and set(codes[3:]) == {429}
        assert int(r.headers["Retry-After"]) >= 1 and r.json()["error"]["code"] == "TOO_BUSY"


async def test_pool_exhaustion_sheds_load_fast_with_429(client_factory, engine):
    async with client_factory(db_pool_size=2, db_pool_timeout_s=0.2) as (c, app):
        rid = await make_resource(engine)
        eng = app.state.ctx.engine
        held = [await eng.connect() for _ in range(2)]  # occupy the whole pool
        try:
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            r = await c.post(
                "/api/v1/bookings",
                json={"resource_id": rid, "start": "2030-08-01T10:00:00Z", "end": "2030-08-01T11:00:00Z"},
                headers={"X-User-Id": "1", "Idempotency-Key": "p"},
            )
            elapsed = loop.time() - t0
        finally:
            for conn in held:
                await conn.close()
        assert r.status_code == 429 and r.headers["Retry-After"] == "1"
        assert elapsed < 1.0  # fails fast instead of hanging
        metrics = (await c.get("/metrics")).text
        assert "db_pool_timeouts_total" in metrics
