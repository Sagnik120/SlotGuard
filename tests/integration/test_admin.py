"""Operator console: role gate, runtime switches, analytics, conflict repair, outbox ops, audit."""

import pytest
from sqlalchemy import text

from app.db.sql import LAB, audit_double_bookings
from app.workers.outbox import InMemoryPublisher, relay_once
from tests.conftest import ADMIN, auth, make_space
from tests.integration.test_product import at

pytestmark = pytest.mark.integration


async def test_admin_routes_require_admin_role(client):
    for path in ("/api/v1/admin/overview", "/api/v1/admin/config", "/api/v1/admin/telemetry", "/api/v1/admin/audit"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=auth(1))).status_code == 403
        assert (await client.get(path, headers=ADMIN)).status_code == 200, path


async def test_switching_the_production_strategy_takes_effect_and_is_audited(client, engine):
    rid = await make_space(engine)
    cfg = (await client.get("/api/v1/admin/config", headers=ADMIN)).json()
    assert {s["name"] for s in cfg["strategies"]} >= {"constraint", "optimistic", "naive"}
    changed = await client.patch("/api/v1/admin/config", json={"production_strategy": "optimistic"}, headers=ADMIN)
    assert changed.status_code == 200 and changed.json()["production_strategy"] == "optimistic"
    r = await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "s"}
    )
    assert r.status_code == 201 and r.headers["X-Strategy"] == "optimistic" and r.headers["X-Booking-Table"] == "bookings"
    bad = await client.patch("/api/v1/admin/config", json={"production_strategy": "temporal_pk"}, headers=ADMIN)
    assert bad.status_code == 422
    log = (await client.get("/api/v1/admin/audit", headers=ADMIN)).json()
    assert log[0]["action"] == "config.update" and log[0]["details"]["production_strategy"] == {"from": "constraint", "to": "optimistic"}


async def test_maintenance_freeze_blocks_writes_not_reads(client, engine):
    rid = await make_space(engine)
    await client.patch("/api/v1/admin/config", json={"bookings_frozen": True}, headers=ADMIN)
    r = await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "f"}
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "UNAVAILABLE"
    assert (await client.get("/api/v1/spaces")).status_code == 200
    assert (await client.get("/api/v1/meta")).json()["bookings_frozen"] is True
    await client.patch("/api/v1/admin/config", json={"bookings_frozen": False}, headers=ADMIN)
    r = await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "f"}
    )
    assert r.status_code == 201


async def test_hold_ttl_switch_applies_to_new_holds(client, engine):
    rid = await make_space(engine)
    await client.patch("/api/v1/admin/config", json={"hold_ttl_s": 60}, headers=ADMIN)
    hold = (
        await client.post(
            "/api/v1/holds", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "h"}
        )
    ).json()
    status = (await client.get(f"/api/v1/holds/{hold['id']}", headers=auth(1))).json()
    assert 50 <= status["seconds_left"] <= 60


async def test_overview_analytics_and_telemetry(client, engine):
    rid = await make_space(engine, name="Everest", open_minute=8 * 60, close_minute=20 * 60)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO bookings (resource_id, user_id, during, status, idem_key, request_hash) "
                "VALUES (:r, 1, tstzrange(now() + interval '1 day', now() + interval '1 day 2 hours'), 'confirmed', 'a', 'h')"
            ),
            {"r": rid},
        )
    ov = (await client.get("/api/v1/admin/overview", headers=ADMIN)).json()
    assert ov["kpis"]["spaces_active"] == 1 and ov["kpis"]["upcoming_7d"] == 1
    assert ov["integrity"]["bookings"] == 0 and ov["config"]["production_strategy"] == "constraint"
    an = (await client.get("/api/v1/admin/analytics", headers=ADMIN)).json()
    assert len(an["daily"]) == 29 and sum(d["confirmed"] for d in an["daily"]) == 1
    u = an["utilization"][0]
    assert u["name"] == "Everest" and u["booked_hours"] == 2.0 and u["utilization_pct"] == pytest.approx(round(100 * 120 / (720 * 14), 1))
    await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "t"}
    )
    tel = (await client.get("/api/v1/admin/telemetry", headers=ADMIN)).json()
    assert tel["strategies"]["constraint"]["outcomes"]["created"] >= 1
    assert "POST /api/v1/bookings" in tel["routes"]


async def test_conflict_center_finds_and_repairs_lab_double_bookings(client, engine):
    race = (await client.post("/api/v1/lab/race", json={"strategy": "naive", "contenders": 8, "race_window_ms": 40})).json()
    assert race["double_bookings"] > 0
    found = (await client.get("/api/v1/admin/conflicts", params={"table": "bookings_lab"}, headers=ADMIN)).json()
    assert found["total_pairs"] == race["double_bookings"] and found["pairs"]
    fixed = (await client.post("/api/v1/admin/conflicts/resolve", json={"table": "bookings_lab"}, headers=ADMIN)).json()
    assert fixed["remaining_pairs"] == 0 and len(fixed["cancelled"]) == race["created"] - 1
    async with engine.connect() as conn:
        assert await audit_double_bookings(conn, LAB) == 0
        kept = (await conn.execute(text("SELECT count(*) FROM bookings_lab WHERE status = 'confirmed'"))).scalar_one()
    assert kept == 1  # first-come-first-served: exactly the earliest booking survives
    assert (await client.get("/api/v1/admin/conflicts", params={"table": "bookings"}, headers=ADMIN)).json()["total_pairs"] == 0


async def test_manual_resolution_cancels_exactly_the_chosen_rows(client, engine):
    await client.post("/api/v1/lab/race", json={"strategy": "naive", "contenders": 3, "race_window_ms": 40})
    pairs = (await client.get("/api/v1/admin/conflicts", headers=ADMIN)).json()["pairs"]
    victim = pairs[0]["b_id"]
    out = (
        await client.post("/api/v1/admin/conflicts/resolve", json={"table": "bookings_lab", "cancel_ids": [victim]}, headers=ADMIN)
    ).json()
    assert out["cancelled"] == [victim]


async def test_hotspots_count_conflicts_per_space(client, engine):
    rid = await make_space(engine, name="H100")
    body = {"resource_id": rid, "start": at(9), "end": at(10)}
    for u in range(1, 5):
        await client.post("/api/v1/bookings", json=body, headers=auth(u) | {"Idempotency-Key": "x"})
    hs = (await client.get("/api/v1/admin/conflicts", headers=ADMIN)).json()["hotspots"]
    assert hs[0] == {"resource_id": rid, "name": "H100", "kind": "room", "conflicts": 3}


async def test_outbox_dead_letter_requeue_and_relay(client, engine):
    rid = await make_space(engine)
    await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "o"}
    )
    flaky = InMemoryPublisher(fail_times=10)
    for _ in range(3):
        await relay_once(engine, flaky, max_attempts=2)
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE outbox SET next_attempt_at = now() - interval '1 second'"))
    dead = (await client.get("/api/v1/admin/outbox", params={"status": "dead"}, headers=ADMIN)).json()
    assert dead["counts"]["dead"] == 1 and dead["events"][0]["last_error"] == "broker unavailable"
    assert (await client.post("/api/v1/admin/outbox/retry", headers=ADMIN)).json() == {"requeued": 1}
    stats = (await client.post("/api/v1/admin/outbox/relay", headers=ADMIN)).json()
    assert stats["published"] == 1
    assert (await client.get("/api/v1/admin/outbox", headers=ADMIN)).json()["counts"]["published"] == 1


async def test_admin_cancel_holds_list_and_sweep(client, engine):
    rid = await make_space(engine)
    b = (
        await client.post(
            "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(7) | {"Idempotency-Key": "c"}
        )
    ).json()
    out = await client.post(f"/api/v1/admin/bookings/{b['id']}/cancel", json={"reason": "room maintenance"}, headers=ADMIN)
    assert out.status_code == 200 and out.json()["status"] == "cancelled"
    assert (await client.post(f"/api/v1/admin/bookings/{b['id']}/cancel", json={}, headers=ADMIN)).status_code == 404
    listed = (await client.get("/api/v1/admin/bookings", params={"status": "cancelled"}, headers=ADMIN)).json()
    assert [x["id"] for x in listed] == [b["id"]]
    h = (
        await client.post(
            "/api/v1/holds", json={"resource_id": rid, "start": at(11), "end": at(12)}, headers=auth(7) | {"Idempotency-Key": "h"}
        )
    ).json()
    assert [x["id"] for x in (await client.get("/api/v1/admin/holds", headers=ADMIN)).json()] == [h["id"]]
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE bookings SET expires_at = now() - interval '1 second' WHERE id = :i"), {"i": h["id"]})
    assert (await client.post("/api/v1/admin/holds/sweep", headers=ADMIN)).json() == {"expired": 1}


async def test_space_management_and_validation(client, engine):
    body = {"kind": "studio", "name": "Podcast", "capacity": 3, "features": ["microphone"], "open_minute": 540, "close_minute": 1260}
    created = await client.post("/api/v1/admin/spaces", json=body, headers=ADMIN)
    assert created.status_code == 201
    sid = created.json()["id"]
    upd = await client.patch(f"/api/v1/admin/spaces/{sid}", json={"is_active": False, "max_minutes": 90}, headers=ADMIN)
    assert upd.json()["is_active"] is False and upd.json()["max_minutes"] == 90
    assert sid not in [s["id"] for s in (await client.get("/api/v1/spaces")).json()]
    assert sid in [s["id"] for s in (await client.get("/api/v1/admin/spaces", headers=ADMIN)).json()]
    bad = await client.patch(f"/api/v1/admin/spaces/{sid}", json={"close_minute": 500}, headers=ADMIN)
    assert bad.status_code == 422
    half = await client.post("/api/v1/admin/spaces", json=body | {"close_minute": None}, headers=ADMIN)
    assert half.status_code == 422


async def test_users_roles_and_self_demotion_guard(client, engine):
    tok = (await client.post("/api/v1/auth/register", json={"email": "z@example.com", "name": "Zed", "password": "12345678"})).json()
    uid = tok["user"]["id"]
    rows = (await client.get("/api/v1/admin/users", headers=ADMIN)).json()
    assert rows[0]["email"] == "z@example.com" and rows[0]["confirmed"] == 0
    promoted = await client.patch(f"/api/v1/admin/users/{uid}", json={"role": "admin"}, headers=ADMIN)
    assert promoted.json()["role"] == "admin"
    me_admin = {
        "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'email': 'z@example.com', 'password': '12345678'})).json()['token']}"
    }
    assert (await client.patch(f"/api/v1/admin/users/{uid}", json={"role": "member"}, headers=me_admin)).status_code == 422


async def test_demo_reset_regenerates_bookings(client, engine):
    await client.post("/api/v1/auth/demo", json={"role": "member"})
    async with engine.connect() as conn:
        before = (await conn.execute(text("SELECT count(*) FROM bookings"))).scalar_one()
    out = (await client.post("/api/v1/admin/demo/reset", headers=ADMIN)).json()
    assert out["deleted"] == before and out["bookings_created"] > 0


async def test_interactive_audit_is_scoped_but_bench_audit_is_not(client, engine):
    """The console audit skips old benchmark resources (so it stays fast on 5M rows); bench/audit.sql does not."""
    from app.db.sql import AUDIT_SCOPES, RECENT_RESOURCES

    async with engine.begin() as conn:
        old = (
            await conn.execute(text("INSERT INTO resources (kind, name, internal) VALUES ('gpu', 'seed-old', true) RETURNING id"))
        ).scalar_one()
        for i in range(2):  # an overlapping pair on an old internal resource, straight into the lab table
            await conn.execute(
                text(
                    "INSERT INTO bookings_lab (resource_id, user_id, during, status, idem_key, request_hash) "
                    "VALUES (:r, :u, tstzrange('2031-01-01 10:00+00', '2031-01-01 11:00+00'), 'confirmed', :k, 'h')"
                ),
                {"r": old, "u": 900_000_100 + i, "k": f"old-{i}"},
            )
        await conn.execute(
            text("INSERT INTO resources (kind, name, internal) SELECT 'gpu', 'race-' || g, true FROM generate_series(1, :n) g"),
            {"n": RECENT_RESOURCES},
        )
    async with engine.connect() as conn:
        assert await audit_double_bookings(conn, LAB) == 1  # full audit sees it
        assert await audit_double_bookings(conn, LAB, scope=AUDIT_SCOPES["recent"]) == 0  # console scope does not
    body = (await client.get("/api/v1/admin/conflicts", params={"table": "bookings_lab"}, headers=ADMIN)).json()
    assert body["total_pairs"] == 0 and "most recent" in body["scope"]
