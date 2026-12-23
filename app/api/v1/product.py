"""Product surface: accounts, the space catalog, a member's bookings, public landing-page data."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from sqlalchemy import text

from app.api.deps import Ctx, MaybeMe, Me, User, Writable
from app.api.v1.schemas import (
    DemoIn,
    InboxItem,
    LoginIn,
    MyBookingOut,
    ProfileIn,
    RegisterIn,
    RescheduleIn,
    ScheduleOut,
    SpaceOut,
    TokenOut,
    UserOut,
)
from app.db.sql import GUARDED
from app.domain import TimeRange
from app.errors import NotFound, SlotTaken
from app.security import encode_token
from app.services.admin import CONFLICTS_KEY, record_conflict
from app.services.catalog import KINDS
from app.services.users import DEMO_ADMIN_EMAIL, DEMO_MEMBER_EMAIL
from app.services.users import User as Account

router = APIRouter(prefix="/api/v1")
RESULTS = Path(__file__).resolve().parents[3] / "bench" / "results"


def _asdict(u: Account) -> dict[str, Any]:
    return {f: getattr(u, f) for f in ("id", "email", "name", "role", "is_demo", "created_at", "last_login_at")}


def _out(u: Account) -> UserOut:
    return UserOut(**_asdict(u))


# ---------------------------------------------------------------------------------- auth
@router.post("/auth/register", response_model=TokenOut, status_code=201, tags=["auth"])
async def register(body: RegisterIn, c: Ctx) -> TokenOut:
    u = await c.users.register(body.email, body.name, body.password)
    return TokenOut(token=_sign(c, u), expires_in=c.settings.jwt_ttl_s, user=_out(u))


@router.post("/auth/login", response_model=TokenOut, tags=["auth"], responses={401: {"description": "UNAUTHORIZED"}})
async def login(body: LoginIn, c: Ctx) -> TokenOut:
    u = await c.users.authenticate(body.email, body.password)
    return TokenOut(token=_sign(c, u), expires_in=c.settings.jwt_ttl_s, user=_out(u))


@router.post("/auth/demo", response_model=TokenOut, tags=["auth"])
async def demo_login(body: DemoIn, c: Ctx) -> TokenOut:
    """One click into the shared demo member or demo admin account."""
    if not c.settings.demo_enabled:
        raise NotFound("demo accounts are disabled on this deployment")
    u = await c.users.by_email(DEMO_ADMIN_EMAIL if body.role == "admin" else DEMO_MEMBER_EMAIL)
    if u is None:
        from app.demo import seed

        await seed(c.engine, c.settings.site_timezone)
        u = await c.users.by_email(DEMO_ADMIN_EMAIL if body.role == "admin" else DEMO_MEMBER_EMAIL)
    assert u is not None
    await c.users.touch_login(u.id)
    return TokenOut(token=_sign(c, u), expires_in=c.settings.jwt_ttl_s, user=_out(u))


@router.get("/auth/me", response_model=UserOut, tags=["auth"])
async def me(c: Ctx, p: Me) -> UserOut:
    return _out(await c.users.get(p.id))


@router.patch("/auth/me", response_model=UserOut, tags=["auth"])
async def update_me(body: ProfileIn, c: Ctx, p: Me) -> UserOut:
    return _out(await c.users.rename(p.id, body.name))


def _sign(c: Ctx, u: Account) -> str:
    return encode_token({"sub": str(u.id), "role": u.role, "name": u.name}, c.settings.jwt_secret, c.settings.jwt_ttl_s)


# --------------------------------------------------------------------------------- meta
@router.get("/meta", tags=["public"])
async def meta(c: Ctx) -> dict[str, Any]:
    cfg = await c.runtime.get()
    async with c.engine.connect() as conn:
        feats = (
            (await conn.execute(text("SELECT DISTINCT unnest(features) AS f FROM resources WHERE NOT internal AND is_active ORDER BY 1")))
            .scalars()
            .all()
        )
    return {
        "timezone": c.settings.site_timezone,
        "kinds": KINDS,
        "features": list(feats),
        "demo_enabled": c.settings.demo_enabled,
        "hold_ttl_s": cfg["hold_ttl_s"],
        "waiting_room_enabled": cfg["waiting_room_enabled"],
        "bookings_frozen": cfg["bookings_frozen"],
        "production_strategy": cfg["production_strategy"],
        "now": datetime.now(UTC),
    }


# ------------------------------------------------------------------------------- spaces
@router.get("/spaces", response_model=list[SpaceOut], tags=["spaces"])
async def list_spaces(
    c: Ctx,
    kind: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    feature: str | None = None,
    min_capacity: Annotated[int | None, Query(ge=1, le=10_000)] = None,
) -> list[SpaceOut]:
    return [SpaceOut(**s) for s in await c.catalog.list(kind=kind, q=q, feature=feature, min_capacity=min_capacity)]


@router.get("/spaces/{space_id}", response_model=SpaceOut, tags=["spaces"])
async def get_space(space_id: int, c: Ctx) -> SpaceOut:
    s = await c.catalog.get(space_id)
    if s["internal"]:
        raise NotFound(f"space {space_id} not found")
    return SpaceOut(**s)


@router.get("/spaces/{space_id}/schedule", response_model=ScheduleOut, tags=["spaces"])
async def schedule(space_id: int, c: Ctx, me: MaybeMe, day: Annotated[date | None, Query(alias="date")] = None) -> ScheduleOut:
    """The day grid in the site timezone. Slots you own are marked `mine` (others are anonymous)."""
    out = await c.catalog.schedule(space_id, day or c.catalog.today(), me=me.id if me else None)
    return ScheduleOut(**out)


# ------------------------------------------------------------------------------- member
@router.get("/me/bookings", response_model=list[MyBookingOut], tags=["me"])
async def my_bookings(
    c: Ctx, user: User, scope: Annotated[str, Query(pattern="^(upcoming|past|cancelled|all)$")] = "upcoming"
) -> list[MyBookingOut]:
    return [MyBookingOut(**b) for b in await c.bookings.list_enriched(user, scope)]


@router.get("/me/summary", tags=["me"])
async def my_summary(c: Ctx, user: User) -> dict[str, Any]:
    out = await c.bookings.summary(user)
    upcoming = await c.bookings.list_enriched(user, "upcoming", limit=1)
    out["next"] = MyBookingOut(**upcoming[0]).model_dump() if upcoming else None
    return out


@router.get("/me/notifications", response_model=list[InboxItem], tags=["me"])
async def my_notifications(c: Ctx, user: User) -> list[InboxItem]:
    items = []
    for r in await c.bookings.inbox(user):
        if isinstance(r.get("payload"), str):
            r["payload"] = json.loads(r["payload"])
        items.append(InboxItem(**r))
    return items


@router.get("/me/bookings/{booking_id}", response_model=MyBookingOut, tags=["me"])
async def my_booking(booking_id: int, c: Ctx, user: User) -> MyBookingOut:
    return MyBookingOut(**await c.bookings.detail(booking_id, user))


@router.post("/bookings/{booking_id}/reschedule", response_model=MyBookingOut, tags=["bookings"], dependencies=[Writable])
async def reschedule(booking_id: int, body: RescheduleIn, c: Ctx, user: User) -> MyBookingOut:
    """Atomic move: one UPDATE, re-checked by the exclusion constraint against every other live booking.

    Naturally idempotent (moving to the same range twice is a no-op), so no Idempotency-Key.
    """
    current = await c.bookings.detail(booking_id, user)
    rng = TimeRange(body.start, body.end)
    await c.catalog.check_bookable(current["resource_id"], rng)
    try:
        await c.bookings.reschedule(booking_id, user, rng)
    except SlotTaken:
        await record_conflict(c.redis, current["resource_id"])
        raise
    return MyBookingOut(**await c.bookings.detail(booking_id, user))


@router.get("/bookings/{booking_id}/calendar.ics", tags=["bookings"], response_class=Response)
async def calendar(booking_id: int, c: Ctx, user: User) -> Response:
    b = await c.bookings.detail(booking_id, user)

    def stamp(d: datetime) -> str:
        return d.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    body = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//SlotGuard//Bookings//EN",
            "BEGIN:VEVENT",
            f"UID:booking-{b['id']}@slotguard",
            f"DTSTAMP:{stamp(datetime.now(UTC))}",
            f"DTSTART:{stamp(b['start'])}",
            f"DTEND:{stamp(b['end'])}",
            f"SUMMARY:{esc(b['title'] or b['space_name'])}",
            f"LOCATION:{esc(b['space_name'] + (' - ' + b['location'] if b['location'] else ''))}",
            f"STATUS:{'CANCELLED' if b['status'] == 'cancelled' else 'CONFIRMED'}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    return Response(
        body, media_type="text/calendar", headers={"Content-Disposition": f'attachment; filename="slotguard-booking-{b["id"]}.ics"'}
    )


# ------------------------------------------------------------------------------- public
@router.get("/public/stats", tags=["public"])
async def public_stats(c: Ctx) -> dict[str, Any]:
    """Landing-page counters. The integrity audit is cached for 30 s (it is a self-join)."""
    cached = await c.redis.safe(lambda r: r.get("stats:public:v1"))
    if cached:
        return json.loads(cached)
    async with c.engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    """
                    SELECT (SELECT count(*) FROM resources WHERE NOT internal AND is_active) AS spaces,
                           (SELECT count(*) FROM users) AS members,
                           (SELECT count(*) FROM bookings b JOIN resources r ON r.id = b.resource_id
                             WHERE NOT r.internal AND b.status = 'confirmed') AS bookings
                    """
                )
            )
        ).one()
    doubles = await c.admin._audit(GUARDED, public_only=True)
    conflicts = await c.redis.safe(lambda r: r.get(CONFLICTS_KEY))
    out = dict(row._mapping) | {"double_bookings": doubles, "conflicts_prevented": int(conflicts or 0)}
    await c.redis.safe(lambda r: r.set("stats:public:v1", json.dumps(out), ex=30))
    return out


@router.get("/public/benchmarks", tags=["public"])
async def benchmarks() -> dict[str, Any]:
    """The committed benchmark results (bench/results/*.json), trimmed for charts."""
    out: dict[str, Any] = {}
    for name in ("matrix", "spike", "bug_surface"):
        f = RESULTS / f"{name}.json"
        if not f.exists():
            continue
        data = json.loads(f.read_text())
        if "cells" in data:
            for cell in data["cells"].values():
                cell.pop("runs", None)
        out[name] = data
    return out
