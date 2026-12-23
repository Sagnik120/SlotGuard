"""Product layer: accounts, catalog + schedule, rules, titles, reschedule, calendar, inbox."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.db.sql import GUARDED, audit_double_bookings
from app.workers.outbox import InMemoryPublisher, NotificationConsumer, relay_once
from tests.conftest import auth, make_space

pytestmark = pytest.mark.integration
IST = ZoneInfo("Asia/Kolkata")
DAY = datetime(2030, 7, 1, tzinfo=IST)  # a Monday far in the future


def at(h, m=0, days=0):
    return (DAY + timedelta(days=days, hours=h, minutes=m)).isoformat()


async def _signup(client, email="asha@example.com", name="Asha", password="hunter2hunter2"):
    r = await client.post("/api/v1/auth/register", json={"email": email, "name": name, "password": password})
    assert r.status_code == 201, r.text
    return r.json()


def bearer(tok):
    return {"Authorization": f"Bearer {tok['token']}"}


# ------------------------------------------------------------------------------- auth
async def test_register_login_me_and_profile(client):
    tok = await _signup(client)
    assert tok["user"]["role"] == "member" and tok["token_type"] == "bearer"
    me = (await client.get("/api/v1/auth/me", headers=bearer(tok))).json()
    assert me["email"] == "asha@example.com"
    dup = await client.post("/api/v1/auth/register", json={"email": "ASHA@example.com", "name": "x", "password": "12345678"})
    assert dup.status_code == 409  # case-insensitive unique index decides, not a pre-check
    good = await client.post("/api/v1/auth/login", json={"email": "Asha@Example.com", "password": "hunter2hunter2"})
    assert good.status_code == 200 and good.json()["user"]["id"] == tok["user"]["id"]
    bad = await client.post("/api/v1/auth/login", json={"email": "asha@example.com", "password": "nope"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "UNAUTHORIZED"
    renamed = await client.patch("/api/v1/auth/me", json={"name": "Asha K"}, headers=bearer(tok))
    assert renamed.json()["name"] == "Asha K"


async def test_bad_tokens_and_weak_passwords(client):
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.def.ghi"})).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": "Basic Zm9v"})).status_code == 401
    weak = await client.post("/api/v1/auth/register", json={"email": "a@b.co", "name": "A", "password": "short"})
    assert weak.status_code == 422


async def test_login_is_throttled_after_repeated_failures(client_factory, engine):
    async with client_factory(login_max_failures=3) as (c, _app):
        await _signup(c, "t@example.com")
        for _ in range(3):
            assert (await c.post("/api/v1/auth/login", json={"email": "t@example.com", "password": "wrongwrong"})).status_code == 401
        blocked = await c.post("/api/v1/auth/login", json={"email": "t@example.com", "password": "hunter2hunter2"})
        assert blocked.status_code == 429 and "Retry-After" in blocked.headers


async def test_user_header_is_ignored_unless_benchmark_mode(client_factory, engine):
    async with client_factory(allow_user_header=False) as (c, _app):
        r = await c.get("/api/v1/me/bookings", headers={"X-User-Id": "1"})
        assert r.status_code == 401


async def test_demo_login_seeds_and_signs_in(client, engine):
    member = (await client.post("/api/v1/auth/demo", json={"role": "member"})).json()
    admin = (await client.post("/api/v1/auth/demo", json={"role": "admin"})).json()
    assert member["user"]["is_demo"] and member["user"]["role"] == "member"
    assert admin["user"]["role"] == "admin"
    spaces = (await client.get("/api/v1/spaces")).json()
    assert len(spaces) >= 10 and {"room", "gpu", "desk"} <= {s["kind"] for s in spaces}
    async with engine.connect() as conn:
        assert await audit_double_bookings(conn, GUARDED) == 0  # seeded data respects the invariant too
    summary = (await client.get("/api/v1/me/summary", headers=bearer(member))).json()
    assert summary["upcoming"] + summary["completed"] > 0


# --------------------------------------------------------------------------- catalog
async def test_catalog_filters_badges_and_hides_internal(client, engine):
    a = await make_space(engine, name="Everest", kind="room", capacity=12, features=["video_conf"], location="Tower A")
    await make_space(engine, name="Desk 1", kind="desk", capacity=1)
    await make_space(engine, name="Closed", kind="room", is_active=False)
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO resources (kind, name, internal) VALUES ('gpu', 'lab-x', true)"))
    names = lambda r: sorted(s["name"] for s in r.json())  # noqa: E731
    assert names(await client.get("/api/v1/spaces")) == ["Desk 1", "Everest"]
    assert names(await client.get("/api/v1/spaces", params={"kind": "room"})) == ["Everest"]
    assert names(await client.get("/api/v1/spaces", params={"q": "tower"})) == ["Everest"]
    assert names(await client.get("/api/v1/spaces", params={"feature": "video_conf", "min_capacity": 10})) == ["Everest"]
    card = (await client.get("/api/v1/spaces")).json()[1]
    assert card["id"] == a and card["free_now"] is True and card["next_free_at"] is not None and card["busy_today_pct"] == 0
    meta = (await client.get("/api/v1/meta")).json()
    assert meta["timezone"] == "Asia/Kolkata" and "video_conf" in meta["features"] and meta["kinds"]["gpu"] == "GPU node"


async def test_schedule_marks_mine_and_others(client, engine):
    rid = await make_space(engine, open_minute=8 * 60, close_minute=12 * 60, slot_minutes=60)
    me, other = auth(1), auth(2)
    for hdrs, h, key in ((me, 9, "a"), (other, 10, "b")):
        r = await client.post(
            "/api/v1/bookings", json={"resource_id": rid, "start": at(h), "end": at(h + 1)}, headers=hdrs | {"Idempotency-Key": key}
        )
        assert r.status_code == 201, r.text
    hold = await client.post(
        "/api/v1/holds", json={"resource_id": rid, "start": at(11), "end": at(12)}, headers=me | {"Idempotency-Key": "h"}
    )
    assert hold.status_code == 201
    sched = (await client.get(f"/api/v1/spaces/{rid}/schedule", params={"date": "2030-07-01"}, headers=me)).json()
    assert [s["state"] for s in sched["slots"]] == ["free", "mine", "booked", "mine_held"]
    assert sched["slots"][2].get("booking_id") is None
    anon = (await client.get(f"/api/v1/spaces/{rid}/schedule", params={"date": "2030-07-01"})).json()
    assert [s["state"] for s in anon["slots"]] == ["free", "booked", "booked", "held"]


# ----------------------------------------------------------------------------- rules
async def test_booking_rules_are_enforced_before_the_strategy(client, engine):
    rid = await make_space(engine, open_minute=9 * 60, close_minute=18 * 60, max_minutes=120)
    h = auth(1) | {"Idempotency-Key": "r1"}
    early = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": at(8), "end": at(10)}, headers=h)
    assert early.status_code == 422 and "open 09:00-18:00" in early.json()["error"]["message"]
    long = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(12)}, headers=h)
    assert "120 minutes" in long.json()["error"]["message"]
    past = await client.post(
        "/api/v1/bookings",
        json={"resource_id": rid, "start": "2020-01-01T10:00:00+05:30", "end": "2020-01-01T11:00:00+05:30"},
        headers=h,
    )
    assert past.status_code == 422 and "past" in past.json()["error"]["message"]
    closed = await make_space(engine, name="Closed", is_active=False)
    r = await client.post("/api/v1/bookings", json={"resource_id": closed, "start": at(9), "end": at(10)}, headers=h)
    assert r.status_code == 422 and "not accepting" in r.json()["error"]["message"]


async def test_titles_list_scopes_and_detail(client, engine):
    rid = await make_space(engine, name="Kaveri", location="Tower B")
    h = auth(3)
    ok = await client.post(
        "/api/v1/bookings",
        json={"resource_id": rid, "start": at(9), "end": at(10), "title": "Design review"},
        headers=h | {"Idempotency-Key": "t1"},
    )
    assert ok.status_code == 201 and ok.headers["X-Booking-Table"] == "bookings"
    bid = ok.json()["id"]
    upcoming = (await client.get("/api/v1/me/bookings", headers=h)).json()
    assert upcoming[0]["title"] == "Design review" and upcoming[0]["space_name"] == "Kaveri" and upcoming[0]["location"] == "Tower B"
    await client.post(f"/api/v1/bookings/{bid}/cancel", headers=h)
    assert (await client.get("/api/v1/me/bookings", headers=h)).json() == []
    assert [b["id"] for b in (await client.get("/api/v1/me/bookings", params={"scope": "cancelled"}, headers=h)).json()] == [bid]
    assert (await client.get(f"/api/v1/me/bookings/{bid}", headers=auth(4))).status_code == 404


async def test_recurring_batch_is_all_or_nothing_with_titles(client, engine):
    rid = await make_space(engine)
    items = [{"resource_id": rid, "start": at(9, days=7 * w), "end": at(10, days=7 * w)} for w in range(4)]
    await client.post("/api/v1/bookings", json=items[2], headers=auth(2) | {"Idempotency-Key": "block"})
    clash = await client.post(
        "/api/v1/bookings/batch", json={"items": items, "title": "Weekly 1:1"}, headers=auth(1) | {"Idempotency-Key": "w"}
    )
    assert clash.status_code == 409
    assert (await client.get("/api/v1/me/bookings", headers=auth(1))).json() == []  # nothing half-booked
    ok = await client.post(
        "/api/v1/bookings/batch", json={"items": items[:2] + items[3:], "title": "Weekly 1:1"}, headers=auth(1) | {"Idempotency-Key": "w2"}
    )
    assert ok.status_code == 201 and len(ok.json()) == 3
    assert {b["title"] for b in (await client.get("/api/v1/me/bookings", headers=auth(1))).json()} == {"Weekly 1:1"}


# ------------------------------------------------------------------------ reschedule
async def test_reschedule_is_atomic_and_constraint_checked(client, engine):
    rid = await make_space(engine)
    mine = (
        await client.post(
            "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "m"}
        )
    ).json()
    await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(11), "end": at(12)}, headers=auth(2) | {"Idempotency-Key": "o"}
    )
    clash = await client.post(f"/api/v1/bookings/{mine['id']}/reschedule", json={"start": at(10, 30), "end": at(11, 30)}, headers=auth(1))
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "SLOT_TAKEN"
    still = (await client.get(f"/api/v1/me/bookings/{mine['id']}", headers=auth(1))).json()
    assert datetime.fromisoformat(still["start"]) == datetime.fromisoformat(at(9))  # unchanged after the failed move
    # moving onto a range that overlaps your OWN old slot is fine (the row is compared with others only)
    moved = await client.post(f"/api/v1/bookings/{mine['id']}/reschedule", json={"start": at(9, 30), "end": at(10, 30)}, headers=auth(1))
    assert moved.status_code == 200 and datetime.fromisoformat(moved.json()["start"]) == datetime.fromisoformat(at(9, 30))
    assert (
        await client.post(f"/api/v1/bookings/{mine['id']}/reschedule", json={"start": at(13), "end": at(14)}, headers=auth(2))
    ).status_code == 404
    async with engine.connect() as conn:
        topics = (
            (await conn.execute(text("SELECT topic FROM outbox WHERE aggregate_id = :b ORDER BY id"), {"b": mine["id"]})).scalars().all()
        )
    assert topics == ["booking.confirmed", "booking.rescheduled"]


async def test_calendar_export(client, engine):
    rid = await make_space(engine, name="Everest, 9F")
    b = (
        await client.post(
            "/api/v1/bookings",
            json={"resource_id": rid, "start": at(9), "end": at(10), "title": "Q3; review"},
            headers=auth(1) | {"Idempotency-Key": "c"},
        )
    ).json()
    r = await client.get(f"/api/v1/bookings/{b['id']}/calendar.ics", headers=auth(1))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    body = r.text
    assert "DTSTART:20300701T033000Z" in body and "DTEND:20300701T043000Z" in body
    assert "SUMMARY:Q3\\; review" in body and "LOCATION:Everest\\, 9F" in body


async def test_inbox_follows_the_outbox_pipeline(client, engine):
    rid = await make_space(engine, name="Huddle")
    b = (
        await client.post(
            "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "i"}
        )
    ).json()
    first = (await client.get("/api/v1/me/notifications", headers=auth(1))).json()
    assert first[0]["topic"] == "booking.confirmed" and first[0]["published_at"] is None
    pub = InMemoryPublisher()
    await relay_once(engine, pub)
    await NotificationConsumer(engine).handle(pub.events[0])
    after = (await client.get("/api/v1/me/notifications", headers=auth(1))).json()
    assert after[0]["published_at"] and after[0]["delivered_at"] and after[0]["booking_id"] == b["id"]
    assert (await client.get("/api/v1/me/notifications", headers=auth(2))).json() == []


# --------------------------------------------------------------------------- backstop
@pytest.mark.parametrize("strategy", ["naive", "pessimistic", "optimistic", "serializable", "constraint"])
async def test_production_arena_never_double_books(client, strategy):
    """The same strategies, on the guarded table: even naive is safe because the DB catches it."""
    r = (
        await client.post("/api/v1/lab/race", json={"strategy": strategy, "contenders": 15, "race_window_ms": 40, "arena": "production"})
    ).json()
    assert r["table"] == "bookings" and r["double_bookings"] == 0 and r["created"] == 1
    if strategy == "naive":
        assert r["caught_by_db"] >= 1  # the app layer let races through; the constraint caught every one
    if strategy in ("pessimistic", "constraint"):
        assert r["caught_by_db"] == (14 if strategy == "constraint" else 0)


async def test_lab_arena_naive_still_double_books(client):
    r = (await client.post("/api/v1/lab/race", json={"strategy": "naive", "contenders": 10, "race_window_ms": 40})).json()
    assert r["table"] == "bookings_lab" and r["double_bookings"] > 0


async def test_public_stats_and_benchmarks(client, engine):
    rid = await make_space(engine)
    await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(1) | {"Idempotency-Key": "p"}
    )
    await client.post(
        "/api/v1/bookings", json={"resource_id": rid, "start": at(9), "end": at(10)}, headers=auth(2) | {"Idempotency-Key": "p"}
    )
    stats = (await client.get("/api/v1/public/stats")).json()
    assert stats["bookings"] == 1 and stats["double_bookings"] == 0 and stats["conflicts_prevented"] == 1
    bench = (await client.get("/api/v1/public/benchmarks")).json()
    assert "matrix" in bench and all("runs" not in cell for cell in bench["matrix"]["cells"].values())


async def test_spa_fallback_and_api_404(client):
    assert (await client.get("/app/spaces/3")).status_code == 200  # deep link -> index.html (or the not-built page)
    r = await client.get("/api/v1/definitely-not-here")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
