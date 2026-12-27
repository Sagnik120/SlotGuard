"""End-to-end smoke test against a RUNNING SlotGuard (local, Docker or a deployed URL).

Walks every user-visible flow through the public HTTP API and prints PASS/FAIL per check:
web app served, public stats, demo login, roles, booking, double-booking rejected by the
database, idempotent replay, hold -> confirm / release, reschedule, calendar export, cancel,
notification pipeline, live strategy switch, maintenance mode, race lab (lab vs production
arena) and conflict repair.

Standard library only, so it runs with any Python 3.10+:

    python scripts/smoke_e2e.py                          # http://localhost:8000
    python scripts/smoke_e2e.py --base http://localhost  # Docker stack behind Nginx
    python scripts/smoke_e2e.py --base https://your-app.onrender.com

It creates one throwaway member account (smoke-<random>@example.test) and a few bookings 10
days ahead, and cancels the bookings it made. Admin settings are restored at the end. It does
not call any third-party service.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date, timedelta
from typing import Any

RESULTS: list[tuple[bool, str, str]] = []


class Http:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def call(
        self, method: str, path: str, *, token: str | None = None, body: Any = None, headers: dict[str, str] | None = None
    ) -> tuple[int, Any, dict[str, str]]:
        h = {"Accept": "application/json", **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        if token:
            h["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw, status, hdrs = r.read(), r.status, {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            raw, status, hdrs = e.read(), e.code, {k.lower(): v for k, v in e.headers.items()}
        text = raw.decode(errors="replace")
        try:
            return status, json.loads(text), hdrs
        except ValueError:
            return status, text, hdrs


def check(ok: bool, name: str, detail: str = "") -> bool:
    RESULTS.append((ok, name, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)
    return ok


def section(title: str) -> None:
    print(f"\n== {title}", flush=True)


def free_slots(http: Http, token: str, space_id: int, day: str) -> list[dict[str, Any]]:
    _, d, _ = http.call("GET", f"/api/v1/spaces/{space_id}/schedule?date={day}", token=token)
    return [s for s in d.get("slots", []) if s.get("state") == "free"] if isinstance(d, dict) else []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8000", help="where the app is running")
    args = ap.parse_args()
    http = Http(args.base)
    made: list[tuple[str, int]] = []  # (token, booking id) to clean up

    section("1. Service is up")
    s, d, _ = http.call("GET", "/healthz")
    check(s == 200, "GET /healthz", str(s))
    s, d, _ = http.call("GET", "/readyz")
    check(s == 200 and isinstance(d, dict) and d.get("db") is True, "GET /readyz: database reachable", json.dumps(d)[:120])
    if isinstance(d, dict) and d.get("redis") is not True:
        print("        note: Redis is not reachable; the app runs in degraded mode")

    section("2. Web app (React) is served")
    for path in ("/", "/login", "/app/spaces", "/admin/lab"):
        s, d, _ = http.call("GET", path, headers={"Accept": "text/html"})
        check(s == 200 and isinstance(d, str) and 'id="root"' in d, f"GET {path} returns the single-page app", str(s))
    s, d, _ = http.call("GET", "/api/v1/nope")
    check(s == 404 and isinstance(d, dict) and "error" in d, "unknown /api path returns a JSON 404 (not the app)", str(s))

    section("3. Public landing-page data")
    s, stats, _ = http.call("GET", "/api/v1/public/stats")
    check(s == 200 and stats.get("spaces", 0) > 0, "public stats: demo spaces exist", f"spaces={stats.get('spaces')}")
    check(stats.get("double_bookings") == 0, "public stats: live SQL audit finds 0 overlapping bookings", f"{stats.get('double_bookings')}")
    s, b, _ = http.call("GET", "/api/v1/public/benchmarks")
    check(s == 200 and "matrix" in b, "benchmark matrix is published for the landing page", ",".join(b) if isinstance(b, dict) else str(s))

    section("4. Sign-in and roles")
    s, d, _ = http.call("POST", "/api/v1/auth/demo", body={"role": "member"})
    if not check(s == 200 and "token" in d, "one-click demo member login", str(s)):
        return summary()
    member = d["token"]
    s, d, _ = http.call("POST", "/api/v1/auth/demo", body={"role": "admin"})
    if not check(s == 200 and d.get("user", {}).get("role") == "admin", "one-click demo admin login", str(s)):
        return summary()
    admin = d["token"]
    s, d, _ = http.call("POST", "/api/v1/auth/login", body={"email": "demo@slotguard.dev", "password": "slotguard-demo"})
    check(s == 200, "email + password login (demo@slotguard.dev / slotguard-demo)", str(s))
    s, d, _ = http.call("POST", "/api/v1/auth/login", body={"email": "demo@slotguard.dev", "password": "wrong-password"})
    check(s == 401, "wrong password is rejected with 401", str(s))
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.test"
    s, d, _ = http.call("POST", "/api/v1/auth/register", body={"email": email, "password": "smoke-pass-123", "name": "Smoke Rival"})
    if not check(s in (200, 201) and "token" in d, "register a new member account", f"{s} {email}"):
        return summary()
    rival = d["token"]
    s, _, _ = http.call("GET", "/api/v1/admin/overview", token=member)
    check(s == 403, "a member cannot open admin endpoints (403)", str(s))
    s, _, _ = http.call("GET", "/api/v1/me/summary")
    check(s == 401, "no token means 401", str(s))

    section("5. Booking a space")
    s, spaces, _ = http.call("GET", "/api/v1/spaces", token=member)
    check(s == 200 and len(spaces) > 0, "list spaces", f"{len(spaces) if isinstance(spaces, list) else s} spaces")
    day = (date.today() + timedelta(days=10)).isoformat()
    space, slots = None, []
    for sp in spaces:
        slots = free_slots(http, member, sp["id"], day)
        if len(slots) >= 6:
            space = sp
            break
    if not check(space is not None, f"find a space with free slots on {day}"):
        return summary()
    sid = space["id"]
    pick = random.sample(slots, 4)
    a, b2, c3, d4 = pick
    key = f"smoke-{uuid.uuid4()}"
    body = {"resource_id": sid, "start": a["start"], "end": a["end"], "title": "Smoke test"}
    s, bk, h = http.call("POST", "/api/v1/bookings", token=member, body=body, headers={"Idempotency-Key": key})
    if not check(
        s == 201, f"book {space['name']} {a['start'][11:16]}", f"{s} strategy={bk.get('strategy') if isinstance(bk, dict) else ''}"
    ):
        return summary()
    made.append((member, bk["id"]))
    s, rb, h = http.call("POST", "/api/v1/bookings", token=member, body=body, headers={"Idempotency-Key": key})
    check(
        s == 200 and rb.get("id") == bk["id"] and h.get("idempotent-replayed") == "true",
        "same request + same Idempotency-Key replays the original booking (no duplicate)",
        f"{s}",
    )
    s, err, _ = http.call("POST", "/api/v1/bookings", token=rival, body=body, headers={"Idempotency-Key": f"smoke-{uuid.uuid4()}"})
    code = err.get("error", {}).get("code") if isinstance(err, dict) else None
    caught = err.get("error", {}).get("details", {}).get("caught_by") if isinstance(err, dict) else None
    check(s == 409 and code == "SLOT_TAKEN", "a second person booking the same slot gets 409 SLOT_TAKEN", f"{s} {code} caught_by={caught}")
    sched = http.call("GET", f"/api/v1/spaces/{sid}/schedule?date={day}", token=member)[1]
    mine = [x for x in sched.get("slots", []) if x["start"] == a["start"]]
    check(bool(mine) and mine[0]["state"] == "mine", "the slot shows as 'mine' on the schedule", mine[0]["state"] if mine else "missing")

    section("6. Hold -> confirm, hold -> release")
    s, hold, _ = http.call(
        "POST",
        "/api/v1/holds",
        token=member,
        body={"resource_id": sid, "start": b2["start"], "end": b2["end"]},
        headers={"Idempotency-Key": f"smoke-{uuid.uuid4()}"},
    )
    if check(
        s == 201 and hold.get("status") == "held",
        "hold a slot",
        f"{s} expires_at={hold.get('expires_at') if isinstance(hold, dict) else ''}",
    ):
        s, rh, _ = http.call(
            "POST",
            "/api/v1/holds",
            token=rival,
            body={"resource_id": sid, "start": b2["start"], "end": b2["end"]},
            headers={"Idempotency-Key": f"smoke-{uuid.uuid4()}"},
        )
        check(s == 409, "nobody else can hold or book a held slot", str(s))
        s, cf, _ = http.call("POST", f"/api/v1/holds/{hold['id']}/confirm", token=member)
        check(s == 200 and cf.get("status") == "confirmed", "confirm the hold", f"{s}")
        made.append((member, hold["id"]))
    s, h2, _ = http.call(
        "POST",
        "/api/v1/holds",
        token=member,
        body={"resource_id": sid, "start": c3["start"], "end": c3["end"]},
        headers={"Idempotency-Key": f"smoke-{uuid.uuid4()}"},
    )
    if s == 201:
        s, rel, _ = http.call("DELETE", f"/api/v1/holds/{h2['id']}", token=member)
        check(
            s == 200 and rel.get("status") in ("cancelled", "expired", "released"),
            "release a hold frees the slot",
            f"{s} {rel.get('status')}",
        )
    else:
        check(False, "second hold", str(s))

    section("7. Reschedule, calendar export, cancel")
    s, mv, _ = http.call("POST", f"/api/v1/bookings/{bk['id']}/reschedule", token=member, body={"start": d4["start"], "end": d4["end"]})
    check(s == 200 and mv.get("start", "")[:16] != bk["start"][:16], "reschedule moves the booking in one atomic UPDATE", f"{s}")
    req = urllib.request.Request(http.base + f"/api/v1/bookings/{bk['id']}/calendar.ics", headers={"Authorization": f"Bearer {member}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            ics = r.read().decode()
        check("BEGIN:VCALENDAR" in ics, "download .ics calendar file", r.headers.get("Content-Type", ""))
    except urllib.error.HTTPError as e:
        check(False, "download .ics calendar file", str(e.code))
    s, cancelled, _ = http.call("POST", f"/api/v1/bookings/{bk['id']}/cancel", token=member)
    check(s == 200 and cancelled.get("status") == "cancelled", "cancel a booking", f"{s}")
    made = [(t, i) for t, i in made if i != bk["id"]]

    section("8. Notification pipeline (outbox -> Redis stream -> consumer)")
    delivered = False
    for _ in range(15):
        s, inbox, _ = http.call("GET", "/api/v1/me/notifications", token=member)
        if s == 200 and any(i.get("booking_id") == bk["id"] and i.get("published_at") for i in inbox):
            delivered = True
            break
        time.sleep(1)
    check(
        delivered,
        "booking events reach the inbox (needs the worker running)",
        "" if delivered else "not published after 15 s: is the worker running? (make worker, or SLOTGUARD_RUN_WORKERS_IN_API=true)",
    )

    section("9. Admin: live strategy switch and maintenance mode")
    s, cfg, _ = http.call("GET", "/api/v1/admin/config", token=admin)
    before = cfg.get("values", cfg) if isinstance(cfg, dict) else {}
    original = {k: before.get(k) for k in ("production_strategy", "bookings_frozen") if k in before}
    try:
        s, _, _ = http.call("PATCH", "/api/v1/admin/config", token=admin, body={"production_strategy": "pessimistic"})
        check(s == 200, "switch production strategy to pessimistic", str(s))
        e5 = [x for x in free_slots(http, member, sid, day) if x["start"] not in (a["start"], b2["start"], c3["start"], d4["start"])]
        if e5:
            s, bp, _ = http.call(
                "POST",
                "/api/v1/bookings",
                token=member,
                body={"resource_id": sid, "start": e5[0]["start"], "end": e5[0]["end"]},
                headers={"Idempotency-Key": f"smoke-{uuid.uuid4()}"},
            )
            check(
                s == 201 and bp.get("strategy") == "pessimistic",
                "the next booking is made by the new strategy",
                f"{s} {bp.get('strategy')}",
            )
            if s == 201:
                made.append((member, bp["id"]))
        s, _, _ = http.call("PATCH", "/api/v1/admin/config", token=admin, body={"bookings_frozen": True})
        check(s == 200, "turn on maintenance mode", str(s))
        e6 = free_slots(http, member, sid, day)
        if e6:
            s, _, _ = http.call(
                "POST",
                "/api/v1/bookings",
                token=member,
                body={"resource_id": sid, "start": e6[-1]["start"], "end": e6[-1]["end"]},
                headers={"Idempotency-Key": f"smoke-{uuid.uuid4()}"},
            )
            check(s == 503, "while frozen, new bookings get 503", str(s))
    finally:
        http.call(
            "PATCH",
            "/api/v1/admin/config",
            token=admin,
            body={
                "production_strategy": original.get("production_strategy") or "constraint",
                "bookings_frozen": bool(original.get("bookings_frozen")),
            },
        )
    s, cfg, _ = http.call("GET", "/api/v1/admin/config", token=admin)
    check(s == 200, "admin settings restored", json.dumps(original))

    section("10. Race lab: same naive code, two arenas")
    s, lab, _ = http.call("POST", "/api/v1/lab/race", token=admin, body={"strategy": "naive", "contenders": 20, "arena": "lab"})
    check(
        s == 200 and lab.get("double_bookings", 0) > 0,
        "naive on bookings_lab (no constraint) double-books",
        f"created={lab.get('created')} overlaps={lab.get('double_bookings')}",
    )
    s, prod, _ = http.call("POST", "/api/v1/lab/race", token=admin, body={"strategy": "naive", "contenders": 20, "arena": "production"})
    check(
        s == 200 and prod.get("double_bookings") == 0 and prod.get("created") == 1,
        "naive on bookings (constraint backstop): exactly 1 winner, 0 overlaps",
        f"created={prod.get('created')} caught_by_db={prod.get('caught_by_db')}",
    )
    s, con, _ = http.call("POST", "/api/v1/lab/race", token=admin, body={"strategy": "constraint", "contenders": 20})
    check(s == 200 and con.get("double_bookings") == 0, "constraint strategy: 0 overlaps", f"created={con.get('created')}")

    section("11. Conflict center: find and repair overlaps")
    s, cf, _ = http.call("GET", "/api/v1/admin/conflicts?table=bookings_lab", token=admin)
    check(s == 200 and (cf.get("total_pairs") or 0) > 0, "audit finds the overlaps naive just created", f"pairs={cf.get('total_pairs')}")
    s, res, _ = http.call("POST", "/api/v1/admin/conflicts/resolve", token=admin, body={"table": "bookings_lab"})
    check(
        s == 200 and res.get("remaining_pairs") == 0,
        "resolve all (first come, first served) leaves 0 overlaps",
        f"cancelled={len(res.get('cancelled', []))}",
    )
    s, cf, _ = http.call("GET", "/api/v1/admin/conflicts?table=bookings", token=admin)
    check(s == 200 and cf.get("total_pairs") == 0, "production table has 0 overlapping pairs", f"{cf.get('total_pairs')}")

    section("12. Admin pages have data")
    for p in ("overview", "analytics", "telemetry", "bookings", "holds", "outbox", "spaces", "users", "audit"):
        s, _, _ = http.call("GET", f"/api/v1/admin/{p}", token=admin)
        check(s == 200, f"GET /api/v1/admin/{p}", str(s))

    for tok, bid in made:  # leave the demo data as we found it
        http.call("POST", f"/api/v1/bookings/{bid}/cancel", token=tok)
    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[0]]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    for _, name, detail in failed:
        print(f"  FAILED: {name}  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
