"""HTTP surface of SlotGuard (/api/v1)."""

from __future__ import annotations

import base64
from dataclasses import asdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response
from sqlalchemy import text

from app import metrics
from app.api.deps import Admin, Admitted, Ctx, IdemKey, MaybeMe, Strategy, User
from app.api.v1.schemas import (
    AvailabilityOut,
    BatchIn,
    BookingIn,
    BookingOut,
    BookingPage,
    FreeSlot,
    HoldStatusOut,
    PoolIn,
    PoolOut,
    RaceIn,
    RaceOut,
    ResourceIn,
    ResourceOut,
    ResourcePage,
    StrategyOut,
    TicketOut,
)
from app.domain import BookingRequest, Outcome, TimeRange
from app.errors import AppError, NotFound, SlotTaken, TooBusy, ValidationFailed
from app.services.admin import record_conflict
from app.services.lab import run_race
from app.strategies.registry import pick

router = APIRouter(prefix="/api/v1")

CONFLICT_DOC = {
    409: {"description": "SLOT_TAKEN"},
    429: {"description": "TOO_BUSY (+Retry-After)"},
    422: {"description": "VALIDATION_FAILED"},
}


# ----------------------------------------------------------------------------- resources
@router.post("/resources", response_model=ResourceOut, status_code=201, tags=["resources"])
async def create_resource(body: ResourceIn, c: Ctx, _admin: Admin) -> ResourceOut:
    """Raw engine resource (benchmarks, k6, scripts): internal, so it never shows in the member catalog.
    Bookable spaces with hours and policy are created through POST /admin/spaces."""
    async with c.engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "INSERT INTO resources (kind, name, capacity, internal) VALUES (:k, :n, :c, true) RETURNING id, kind, name, capacity, version"
                ),
                {"k": body.kind, "n": body.name, "c": body.capacity},
            )
        ).one()
    return ResourceOut(**row._mapping)


@router.get("/resources", response_model=ResourcePage, tags=["resources"])
async def list_resources(
    c: Ctx,
    kind: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[int | None, Query(description="id of the last item of the previous page")] = None,
) -> ResourcePage:
    sql = "SELECT id, kind, name, capacity, version FROM resources WHERE id > :cur"
    params: dict = {"cur": cursor or 0, "l": limit + 1}
    if kind:
        sql += " AND kind = :k"
        params["k"] = kind
    sql += " ORDER BY id LIMIT :l"
    async with c.engine.connect() as conn:
        rows = (await conn.execute(text(sql), params)).all()
    items = [ResourceOut(**r._mapping) for r in rows[:limit]]
    return ResourcePage(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@router.get("/resources/{resource_id}", response_model=ResourceOut, tags=["resources"])
async def get_resource(resource_id: int, c: Ctx) -> ResourceOut:
    async with c.engine.connect() as conn:
        row = (
            await conn.execute(text("SELECT id, kind, name, capacity, version FROM resources WHERE id = :i"), {"i": resource_id})
        ).first()
    if row is None:
        raise NotFound(f"resource {resource_id} not found")
    return ResourceOut(**row._mapping)


@router.get("/resources/{resource_id}/availability", response_model=AvailabilityOut, tags=["resources"])
async def availability(
    resource_id: int,
    c: Ctx,
    response: Response,
    from_: Annotated[datetime, Query(alias="from")],
    to: datetime,
    cache: bool = True,
) -> AvailabilityOut:
    window = TimeRange(from_, to)
    free = await c.availability.free_slots(resource_id, window, use_cache=cache)
    response.headers["Cache-Control"] = "no-store"
    return AvailabilityOut(
        resource_id=resource_id, window_start=window.start, window_end=window.end, free=[FreeSlot(start=s, end=e) for s, e in free]
    )


# ------------------------------------------------------------------------------ bookings
@router.post("/bookings", response_model=BookingOut, status_code=201, tags=["bookings"], responses=CONFLICT_DOC, dependencies=[Admitted])
async def create_booking(body: BookingIn, c: Ctx, user: User, idem_key: IdemKey, strategy: Strategy, response: Response) -> BookingOut:
    req = BookingRequest(user, body.resource_id, TimeRange(body.start, body.end), idem_key)
    await c.catalog.check_bookable(body.resource_id, req.during)
    result = await c.bookings.book(strategy, req)
    response.headers["X-Strategy"] = strategy.name
    response.headers["X-Booking-Table"] = strategy.table
    if result.outcome is Outcome.CONFLICT:
        await _conflict(c, body.resource_id, "bookings")
        raise SlotTaken(
            "that time was just taken by someone else",
            details={
                "strategy": strategy.name,
                "reason": result.detail,
                "retries": result.retries,
                "caught_by": result.extra.get("caught_by", "application"),
            },
        )
    if result.outcome is Outcome.ERROR or result.booking is None:
        raise AppError("booking failed", details={"reason": result.detail})
    if result.outcome is Outcome.REPLAYED:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    elif strategy.table == "bookings":
        await c.bookings.set_title(result.booking.id, body.title)
    return BookingOut.of(result.booking, strategy=strategy.name, retries=result.retries)


@router.post(
    "/bookings/batch", response_model=list[BookingOut], status_code=201, tags=["bookings"], responses=CONFLICT_DOC, dependencies=[Admitted]
)
async def create_batch(body: BatchIn, c: Ctx, user: User, idem_key: IdemKey) -> list[BookingOut]:
    """All-or-nothing: used by the UI for recurring (weekly) bookings and multi-space bundles."""
    items = [(i.resource_id, TimeRange(i.start, i.end)) for i in body.items]
    for rid, rng in items:
        await c.catalog.check_bookable(rid, rng)
    try:
        booked = await c.bookings.book_many(user, items, idem_key)
    except SlotTaken:
        await _conflict(c, items[0][0], "batch")
        raise
    for b in booked:
        await c.bookings.set_title(b.id, body.title)
    return [BookingOut.of(b) for b in booked]


@router.get("/bookings/{booking_id}", response_model=BookingOut, tags=["bookings"])
async def get_booking(booking_id: int, c: Ctx, user: User) -> BookingOut:
    b = await c.bookings.get(booking_id)
    if b.user_id != user:
        raise NotFound(f"booking {booking_id} not found")  # 404, not 403: don't leak existence
    return BookingOut.of(b)


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut, tags=["bookings"])
async def cancel_booking(booking_id: int, c: Ctx, user: User) -> BookingOut:
    return BookingOut.of(await c.bookings.cancel(booking_id, user))


@router.get("/users/me/bookings", response_model=BookingPage, tags=["bookings"])
async def my_bookings(c: Ctx, user: User, limit: Annotated[int, Query(ge=1, le=100)] = 20, cursor: str | None = None) -> BookingPage:
    before = before_id = None
    if cursor:
        try:
            ts, bid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
            before, before_id = datetime.fromisoformat(ts), int(bid)
        except Exception as exc:
            raise ValidationFailed("malformed cursor") from exc
    items = await c.bookings.list_for_user(user, limit=limit + 1, before=before, before_id=before_id)
    page = items[:limit]
    nxt = None
    if len(items) > limit and page[-1].created_at:
        nxt = base64.urlsafe_b64encode(f"{page[-1].created_at.isoformat()}|{page[-1].id}".encode()).decode()
    return BookingPage(items=[BookingOut.of(b) for b in page], next_cursor=nxt)


# --------------------------------------------------------------------------------- holds
@router.post("/holds", response_model=BookingOut, status_code=201, tags=["holds"], responses=CONFLICT_DOC, dependencies=[Admitted])
async def create_hold(body: BookingIn, c: Ctx, user: User, idem_key: IdemKey, response: Response) -> BookingOut:
    rng = TimeRange(body.start, body.end)
    await c.catalog.check_bookable(body.resource_id, rng)
    ttl = (await c.runtime.get())["hold_ttl_s"]
    result = await c.holds.create(BookingRequest(user, body.resource_id, rng, idem_key), ttl_s=ttl)
    if result.outcome is Outcome.CONFLICT or result.booking is None:
        await _conflict(c, body.resource_id, "holds")
        raise SlotTaken("that time is held or booked by someone else")
    if result.outcome is Outcome.REPLAYED:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    else:
        await c.bookings.set_title(result.booking.id, body.title)
    return BookingOut.of(result.booking)


@router.get("/holds/{hold_id}", response_model=HoldStatusOut, tags=["holds"])
async def hold_status(hold_id: int, c: Ctx, user: User) -> HoldStatusOut:
    s = await c.holds.status(hold_id, user)
    return HoldStatusOut(hold=BookingOut.of(s["booking"]), seconds_left=s["seconds_left"], source=s["source"])


@router.post("/holds/{hold_id}/confirm", response_model=BookingOut, tags=["holds"], responses={410: {"description": "HOLD_EXPIRED"}})
async def confirm_hold(hold_id: int, c: Ctx, user: User) -> BookingOut:
    return BookingOut.of(await c.holds.confirm(hold_id, user))


@router.delete("/holds/{hold_id}", response_model=BookingOut, tags=["holds"])
async def release_hold(hold_id: int, c: Ctx, user: User) -> BookingOut:
    return BookingOut.of(await c.holds.release(hold_id, user))


# ------------------------------------------------------------------------- waiting room
@router.post("/queue/{event}/join", response_model=TicketOut, tags=["admission"])
async def join_queue(event: str, c: Ctx, user: User) -> TicketOut:
    t = await c.waiting_room.join(event, user)
    if t is None:  # Redis down: fail open, the DB constraint + pool backpressure still protect us
        return TicketOut(
            event=event, ticket=0, position=0, admitted=True, admission_token=c.waiting_room.issue_token(event, user, 0), degraded=True
        )
    return TicketOut(event=t.event, ticket=t.ticket, position=t.position, admitted=t.admitted, admission_token=t.token, eta_seconds=t.eta_s)


@router.get("/queue/{event}/status", response_model=TicketOut, tags=["admission"])
async def queue_status(event: str, ticket: int, c: Ctx, user: User) -> TicketOut:
    t = await c.waiting_room.status(event, user, ticket)
    if t is None:
        return TicketOut(
            event=event,
            ticket=ticket,
            position=0,
            admitted=True,
            admission_token=c.waiting_room.issue_token(event, user, ticket),
            degraded=True,
        )
    return TicketOut(event=t.event, ticket=t.ticket, position=t.position, admitted=t.admitted, admission_token=t.token, eta_seconds=t.eta_s)


# ---------------------------------------------------------------------- capacity pools
@router.post("/pools", response_model=PoolOut, status_code=201, tags=["pools"])
async def create_pool(body: PoolIn, c: Ctx, _admin: Admin) -> PoolOut:
    return PoolOut(**await c.pools.create(body.name, body.capacity))


@router.post("/pools/{pool_id}/claims", response_model=PoolOut, tags=["pools"], responses=CONFLICT_DOC, dependencies=[Admitted])
async def claim_seat(pool_id: int, c: Ctx, user: User) -> PoolOut:
    return PoolOut(**await c.pools.claim(pool_id, user))


# --------------------------------------------------------------------------------- lab
@router.get("/lab/strategies", response_model=list[StrategyOut], tags=["lab"])
async def strategies(c: Ctx) -> list[StrategyOut]:
    return [StrategyOut(name=s.name, table=s.table, correct=s.correct, description=s.description) for s in c.strategies.values()]


@router.post("/lab/race", response_model=RaceOut, tags=["lab"])
async def race(body: RaceIn, c: Ctx, me: MaybeMe) -> RaceOut:
    """Live demo: N simultaneous bookings of ONE slot, then the SQL audit.

    arena=lab: naive double-books, every correct strategy does not.
    arena=production: the same strategies on the guarded table: even naive cannot double-book,
    because the exclusion constraint catches what the application let through (`caught_by_db`).
    """
    if not c.settings.lab_enabled:
        raise NotFound("lab disabled")
    if not (me and me.is_admin):  # anonymous visitors share a small budget: the race writes real rows
        decision = await c.lab_limiter.take()
        if not decision.allowed:
            raise TooBusy(
                "the public race demo is busy, try again in a few seconds", retry_after_s=max(1, round(decision.retry_after_s + 0.5))
            )
    registry = c.production if body.arena == "production" else c.strategies
    report = await run_race(c.engine, pick(registry, body.strategy), body.contenders, race_window_ms=body.race_window_ms)
    return RaceOut(**asdict(report), correct=report.correct)


async def _conflict(c: Ctx, resource_id: int, surface: str) -> None:
    metrics.CONFLICTS_PREVENTED.labels(surface).inc()
    await record_conflict(c.redis, resource_id)
