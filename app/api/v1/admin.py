"""Operator console API (/api/v1/admin). Every route requires role=admin."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.deps import Admin, Ctx
from app.api.v1.schemas import AdminCancelIn, BookingOut, ConfigPatch, ResolveIn, RoleIn, SpaceIn, SpaceOut, SpacePatch, UserOut
from app.errors import ValidationFailed
from app.services import telemetry
from app.services.holds import sweep_expired_holds
from app.strategies.registry import PRODUCTION_CHOICES
from app.workers.outbox import RedisStreamPublisher, relay_once

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

# What the console shows next to each production choice. Numbers live in bench/results.
STRATEGY_NOTES = {
    "constraint": {
        "label": "Exclusion constraint",
        "how": "One INSERT. A GiST EXCLUDE constraint on (resource_id, tstzrange) rejects overlaps with SQLSTATE 23P01.",
        "pros": "Correct by construction, only truly overlapping requests ever wait, no retries.",
        "cons": "Postgres-specific; needs btree_gist.",
    },
    "pessimistic": {
        "label": "Pessimistic row lock",
        "how": "SELECT ... FOR UPDATE on the space row, then check and insert while holding the lock.",
        "pros": "Simple mental model, works on any SQL database.",
        "cons": "Serializes every booking of one space, even non-overlapping ones; p99 grows with queue length.",
    },
    "pessimistic_advisory": {
        "label": "Advisory lock",
        "how": "pg_advisory_xact_lock(resource_id), then check and insert.",
        "pros": "No row lock and no row needed; cheap.",
        "cons": "Invisible to ordinary SQL: every writer must cooperate. Same per-space serialization.",
    },
    "optimistic": {
        "label": "Optimistic CAS",
        "how": "Read resources.version, check, insert, then UPDATE ... WHERE version = v. Retry with jittered backoff on a lost CAS.",
        "pros": "No waiting at low contention.",
        "cons": "Version is per space, so even non-overlapping bookings collide; retry storms under contention.",
    },
    "serializable": {
        "label": "SERIALIZABLE (SSI)",
        "how": "Naive check-then-insert at SERIALIZABLE isolation; Postgres aborts dangerous interleavings with 40001, we retry.",
        "pros": "Plain application code becomes correct.",
        "cons": "Abort rate climbs with contention; every caller must handle retries.",
    },
    "naive": {
        "label": "Naive (control group)",
        "how": "SELECT for an overlap, then INSERT, at READ COMMITTED. Races by design.",
        "pros": "Shows what happens without concurrency control.",
        "cons": "On its own it double-books. In production the exclusion constraint still catches every race it lets through.",
    },
}


@router.get("/overview")
async def overview(c: Ctx, _a: Admin) -> dict[str, Any]:
    out = await c.admin.overview()
    out["config"] = await c.runtime.get()
    out["hotspots"] = await c.admin.hotspots(5)
    return out


@router.get("/analytics")
async def analytics(c: Ctx, _a: Admin, back: Annotated[int, Query(ge=1, le=60)] = 14, fwd: Annotated[int, Query(ge=0, le=60)] = 14) -> dict:
    return await c.admin.analytics(back, fwd)


@router.get("/telemetry")
async def live_telemetry(c: Ctx, _a: Admin) -> dict[str, Any]:
    snap = telemetry.snapshot()
    snap["production_strategy"] = (await c.runtime.get())["production_strategy"]
    return snap


# ------------------------------------------------------------------------------- config
@router.get("/config")
async def get_config(c: Ctx, _a: Admin) -> dict[str, Any]:
    return {
        "settings": await c.runtime.describe(),
        "strategies": [{"name": n, **STRATEGY_NOTES[n], "description": c.production[n].description} for n in PRODUCTION_CHOICES],
        "ttl_s": c.settings.runtime_config_ttl_s,
    }


@router.patch("/config")
async def patch_config(body: ConfigPatch, c: Ctx, a: Admin) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise ValidationFailed("nothing to change")
    return await c.runtime.update(changes, a.id)


# ----------------------------------------------------------------------------- bookings
@router.get("/bookings")
async def all_bookings(
    c: Ctx,
    _a: Admin,
    status: Annotated[str | None, Query(pattern="^(held|confirmed|cancelled|expired)$")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    resource_id: int | None = None,
    when: Annotated[str, Query(pattern="^(all|upcoming|past)$")] = "all",
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[dict[str, Any]]:
    return await c.admin.bookings(status=status, q=q, resource_id=resource_id, when=when, limit=limit)


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
async def force_cancel(booking_id: int, body: AdminCancelIn, c: Ctx, a: Admin) -> BookingOut:
    return BookingOut.of(await c.bookings.admin_cancel(booking_id, a.id, body.reason))


@router.get("/holds")
async def holds(c: Ctx, _a: Admin) -> list[dict[str, Any]]:
    return await c.admin.holds()


@router.post("/holds/sweep")
async def sweep(c: Ctx, a: Admin) -> dict[str, int]:
    n = await sweep_expired_holds(c.engine, c.settings.sweeper_batch, c.availability)
    await c.admin.log(a.id, "holds.sweep", "bookings", {"expired": n})
    return {"expired": n}


# ---------------------------------------------------------------------------- conflicts
@router.get("/conflicts")
async def conflicts(
    c: Ctx, _a: Admin, table: Annotated[str, Query(pattern="^(bookings_lab|bookings|bookings_temporal)$")] = "bookings_lab"
) -> dict[str, Any]:
    out = await c.admin.conflicts(table)
    out["hotspots"] = await c.admin.hotspots(10)
    return out


@router.post("/conflicts/resolve")
async def resolve(body: ResolveIn, c: Ctx, a: Admin) -> dict[str, Any]:
    return await c.admin.resolve_conflicts(body.table, a.id, cancel_ids=body.cancel_ids)


# ------------------------------------------------------------------------------- outbox
@router.get("/outbox")
async def outbox(
    c: Ctx,
    _a: Admin,
    status: Annotated[str, Query(pattern="^(all|pending|published|dead)$")] = "all",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    out = await c.admin.outbox(status, limit)
    for e in out["events"]:
        if isinstance(e.get("payload"), str):
            e["payload"] = json.loads(e["payload"])
    return out


@router.post("/outbox/retry")
async def retry_dead(c: Ctx, a: Admin, outbox_id: int | None = None) -> dict[str, int]:
    return {"requeued": await c.admin.retry_dead(a.id, outbox_id)}


@router.post("/outbox/relay")
async def relay_now(c: Ctx, a: Admin) -> dict[str, int]:
    """Run one relay pass in this process (the worker does this every second)."""
    stats = await relay_once(
        c.engine, RedisStreamPublisher(c.redis), batch=c.settings.outbox_batch, max_attempts=c.settings.outbox_max_attempts
    )
    await c.admin.log(a.id, "outbox.relay", "outbox", stats)
    return stats


# ------------------------------------------------------------------------ spaces/users
@router.get("/spaces", response_model=list[SpaceOut])
async def admin_spaces(c: Ctx, _a: Admin) -> list[SpaceOut]:
    return [SpaceOut(**s) for s in await c.catalog.list(include_inactive=True)]


def _check_hours(data: dict[str, Any]) -> None:
    o, cl = data.get("open_minute"), data.get("close_minute")
    if (o is None) != (cl is None):
        raise ValidationFailed("set both opening and closing time, or neither (24h)")
    if o is not None and cl is not None and o >= cl:
        raise ValidationFailed("closing time must be after opening time")


@router.post("/spaces", response_model=SpaceOut, status_code=201)
async def create_space(body: SpaceIn, c: Ctx, a: Admin) -> SpaceOut:
    data = body.model_dump()
    _check_hours(data)
    s = await c.catalog.create(data)
    await c.admin.log(a.id, "space.create", f"space:{s['id']}", {"name": s["name"]})
    return SpaceOut(**s)


@router.patch("/spaces/{space_id}", response_model=SpaceOut)
async def update_space(space_id: int, body: SpacePatch, c: Ctx, a: Admin) -> SpaceOut:
    data = body.model_dump(exclude_unset=True)
    if "open_minute" in data or "close_minute" in data:
        current = await c.catalog.get(space_id)
        _check_hours(
            {
                "open_minute": data.get("open_minute", current["open_minute"]),
                "close_minute": data.get("close_minute", current["close_minute"]),
            }
        )
    s = await c.catalog.update(space_id, data)
    await c.admin.log(a.id, "space.update", f"space:{space_id}", data)
    return SpaceOut(**s)


@router.get("/users")
async def users(c: Ctx, _a: Admin) -> list[dict[str, Any]]:
    return await c.users.list_with_stats()


@router.patch("/users/{user_id}", response_model=UserOut)
async def set_role(user_id: int, body: RoleIn, c: Ctx, a: Admin) -> UserOut:
    if user_id == a.id and body.role != "admin":
        raise ValidationFailed("you cannot remove your own admin role")
    u = await c.users.set_role(user_id, body.role)
    await c.admin.log(a.id, "user.role", f"user:{user_id}", {"role": body.role})
    return UserOut(**{f: getattr(u, f) for f in UserOut.model_fields})


@router.get("/audit")
async def audit(c: Ctx, _a: Admin, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict[str, Any]]:
    rows = await c.admin.audit_log(limit)
    for r in rows:
        if isinstance(r.get("details"), str):
            r["details"] = json.loads(r["details"])
    return rows


@router.post("/demo/reset")
async def reset_demo(c: Ctx, a: Admin) -> dict[str, int]:
    if not c.settings.demo_enabled:
        raise ValidationFailed("demo mode is off on this deployment")
    from app.demo import reset

    out = await reset(c.engine, c.settings.site_timezone)
    for s in await c.catalog.list(include_inactive=True, with_badges=False):
        await c.availability.invalidate(s["id"])  # bump cache generations: old cached days are now unreachable
    await c.redis.safe(lambda r: r.delete("stats:public:v1"))
    await c.admin.log(a.id, "demo.reset", "bookings", out)
    return out
