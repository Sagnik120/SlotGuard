"""End-to-end API contract: idempotency, error envelope, overlap semantics, cancel, pagination."""

import pytest

from tests.conftest import ADMIN, auth, make_resource

pytestmark = pytest.mark.integration

S, E = "2030-03-01T10:00:00Z", "2030-03-01T11:00:00Z"


def hdr(user=1, key="k1", strategy=None):
    h = {"X-User-Id": str(user), "Idempotency-Key": key}
    if strategy:
        h["X-Strategy"] = strategy
    return h


async def test_book_then_conflict_with_error_envelope(client, engine):
    rid = await make_resource(engine)
    r1 = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": S, "end": E}, headers=hdr(1, "a"))
    assert r1.status_code == 201, r1.text
    assert r1.json()["status"] == "confirmed" and r1.json()["strategy"] == "constraint"

    r2 = await client.post(
        "/api/v1/bookings",
        json={"resource_id": rid, "start": "2030-03-01T10:30:00Z", "end": "2030-03-01T11:30:00Z"},
        headers=hdr(2, "b") | {"X-Request-ID": "trace-123"},
    )
    assert r2.status_code == 409
    err = r2.json()["error"]
    assert err["code"] == "SLOT_TAKEN" and err["request_id"] == "trace-123"
    assert r2.headers["X-Request-ID"] == "trace-123"


async def test_back_to_back_slots_are_allowed(client, engine):
    rid = await make_resource(engine)
    a = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": S, "end": E}, headers=hdr(1, "a"))
    b = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": E, "end": "2030-03-01T12:00:00Z"}, headers=hdr(2, "b"))
    assert a.status_code == b.status_code == 201


async def test_idempotent_replay_returns_original(client, engine):
    rid = await make_resource(engine)
    body = {"resource_id": rid, "start": S, "end": E}
    r1 = await client.post("/api/v1/bookings", json=body, headers=hdr(1, "same"))
    r2 = await client.post("/api/v1/bookings", json=body, headers=hdr(1, "same"))
    assert r1.status_code == 201 and r2.status_code == 200
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert r1.json()["id"] == r2.json()["id"]


async def test_idempotency_key_reuse_with_different_body_rejected(client, engine):
    rid = await make_resource(engine)
    await client.post("/api/v1/bookings", json={"resource_id": rid, "start": S, "end": E}, headers=hdr(1, "k"))
    r = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": E, "end": "2030-03-01T12:00:00Z"}, headers=hdr(1, "k"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


async def test_same_key_different_users_are_independent(client, engine):
    rid = await make_resource(engine)
    a = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": S, "end": E}, headers=hdr(1, "k"))
    b = await client.post("/api/v1/bookings", json={"resource_id": rid, "start": E, "end": "2030-03-01T12:00:00Z"}, headers=hdr(2, "k"))
    assert a.status_code == b.status_code == 201


@pytest.mark.parametrize("strategy", ["naive", "pessimistic", "pessimistic_advisory", "optimistic", "serializable", "temporal_pk"])
async def test_every_strategy_books_and_detects_sequential_conflict(client, engine, strategy):
    rid = await make_resource(engine)
    body = {"resource_id": rid, "start": S, "end": E}
    r1 = await client.post("/api/v1/bookings", json=body, headers=hdr(1, f"{strategy}-1", strategy))
    r2 = await client.post("/api/v1/bookings", json=body, headers=hdr(2, f"{strategy}-2", strategy))
    assert r1.status_code == 201, r1.text
    assert r1.headers["X-Strategy"] == strategy
    assert r2.status_code == 409


@pytest.mark.parametrize(
    "headers,body,code",
    [
        ({"X-User-Id": "1"}, {"resource_id": 1, "start": S, "end": E}, "VALIDATION_FAILED"),  # no Idempotency-Key
        ({"Idempotency-Key": "x"}, {"resource_id": 1, "start": S, "end": E}, "UNAUTHORIZED"),  # no user
        (hdr(), {"resource_id": 1, "start": E, "end": S}, "VALIDATION_FAILED"),  # inverted range
        (hdr(), {"resource_id": 1, "start": "2030-03-01T10:00:00", "end": E}, "VALIDATION_FAILED"),  # naive datetime
        (hdr(strategy="yolo"), {"resource_id": 1, "start": S, "end": E}, "VALIDATION_FAILED"),
    ],
)
async def test_validation_errors_use_envelope(client, engine, headers, body, code):
    await make_resource(engine)
    r = await client.post("/api/v1/bookings", json=body, headers=headers)
    assert r.status_code == (401 if code == "UNAUTHORIZED" else 422), r.text
    assert r.json()["error"]["code"] == code


async def test_unknown_resource_404(client, engine):
    r = await client.post("/api/v1/bookings", json={"resource_id": 999999, "start": S, "end": E}, headers=hdr())
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


async def test_get_booking_hides_other_users(client, engine):
    rid = await make_resource(engine)
    bid = (await client.post("/api/v1/bookings", json={"resource_id": rid, "start": S, "end": E}, headers=hdr(1, "a"))).json()["id"]
    assert (await client.get(f"/api/v1/bookings/{bid}", headers={"X-User-Id": "1"})).status_code == 200
    assert (await client.get(f"/api/v1/bookings/{bid}", headers={"X-User-Id": "2"})).status_code == 404


async def test_cancel_frees_the_slot_and_is_idempotent(client, engine):
    rid = await make_resource(engine)
    body = {"resource_id": rid, "start": S, "end": E}
    bid = (await client.post("/api/v1/bookings", json=body, headers=hdr(1, "a"))).json()["id"]
    c1 = await client.post(f"/api/v1/bookings/{bid}/cancel", headers={"X-User-Id": "1"})
    c2 = await client.post(f"/api/v1/bookings/{bid}/cancel", headers={"X-User-Id": "1"})
    assert c1.status_code == c2.status_code == 200 and c2.json()["status"] == "cancelled"
    again = await client.post("/api/v1/bookings", json=body, headers=hdr(2, "b"))
    assert again.status_code == 201  # partial constraint: cancelled rows don't block


async def test_my_bookings_keyset_pagination(client, engine):
    rid = await make_resource(engine)
    for i in range(5):
        await client.post(
            "/api/v1/bookings",
            json={"resource_id": rid, "start": f"2030-03-0{i + 1}T10:00:00Z", "end": f"2030-03-0{i + 1}T11:00:00Z"},
            headers=hdr(7, f"k{i}"),
        )
    seen, cursor = [], None
    while True:
        url = "/api/v1/users/me/bookings?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = (await client.get(url, headers={"X-User-Id": "7"})).json()
        seen += [b["id"] for b in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == [5, 4, 3, 2, 1]


async def test_resources_crud_and_pagination(client):
    assert (await client.post("/api/v1/resources", json={"kind": "exam_seat", "name": "x"})).status_code == 401
    assert (await client.post("/api/v1/resources", json={"kind": "exam_seat", "name": "x"}, headers=auth(5))).status_code == 403
    ids = [
        (await client.post("/api/v1/resources", json={"kind": "exam_seat", "name": f"S{i}"}, headers=ADMIN)).json()["id"] for i in range(3)
    ]
    p1 = (await client.get("/api/v1/resources?limit=2&kind=exam_seat")).json()
    p2 = (await client.get(f"/api/v1/resources?limit=2&kind=exam_seat&cursor={p1['next_cursor']}")).json()
    assert [r["id"] for r in p1["items"] + p2["items"]] == ids and p2["next_cursor"] is None
    assert (await client.get(f"/api/v1/resources/{ids[0]}")).json()["name"] == "S0"
    bad = await client.post("/api/v1/resources", json={"kind": "spaceship", "name": "x"}, headers=ADMIN)
    assert bad.status_code == 422


async def test_ops_endpoints(client):
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = (await client.get("/readyz")).json()
    assert ready["db"] and ready["redis"] and ready["status"] == "ready"
    m = (await client.get("/metrics")).text
    assert "http_requests_total" in m
    assert (await client.get("/openapi.json")).status_code == 200
    assert (await client.get("/")).status_code == 200
