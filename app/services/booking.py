"""Booking orchestration: idempotency, strategy dispatch, cache invalidation, reads, batches.

Idempotency (Stripe/brandur style):
  * fast path  - (user_id, idem_key) already exists -> replay the original response
  * same key, different body -> 422 IDEMPOTENCY_KEY_REUSED (client bug, never silently "succeed")
  * race       - two retries in flight at once: UNIQUE(user_id, idem_key) lets exactly
                 one INSERT win; the loser re-reads and replays the winner.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import (
    DEADLOCK_DETECTED,
    EXCLUSION_VIOLATION,
    GUARDED,
    LAZY_EXPIRE,
    TEMPORAL,
    _cols,
    find_by_idem,
    insert_booking,
    row_to_booking,
    sqlstate,
)
from app.domain import Booking, BookingRequest, BookingResult, Outcome, TimeRange
from app.errors import Conflict, IdempotencyKeyReused, NotFound, SlotTaken, TooBusy, ValidationFailed
from app.services.availability import AvailabilityService
from app.strategies.base import BookingStrategy, IdempotencyRace
from app.util.backoff import sleep_backoff


class BookingService:
    def __init__(self, engine: AsyncEngine, availability: AvailabilityService | None = None) -> None:
        self.engine = engine
        self.availability = availability

    async def _replay(self, table: str, req: BookingRequest) -> BookingResult | None:
        async with self.engine.connect() as conn:
            found = await find_by_idem(conn, table, req.user_id, req.idem_key)
        if found is None:
            return None
        booking, request_hash = found
        if request_hash != req.fingerprint():
            raise IdempotencyKeyReused(
                "Idempotency-Key was already used with a different request body",
                details={"booking_id": booking.id},
            )
        return BookingResult(Outcome.REPLAYED, booking)

    async def book(self, strategy: BookingStrategy, req: BookingRequest) -> BookingResult:
        if (replayed := await self._replay(strategy.table, req)) is not None:
            replayed.strategy = strategy.name
            return replayed
        try:
            result = await strategy.book(self.engine, req)
        except IdempotencyRace:
            result = await self._replay(strategy.table, req) or BookingResult(Outcome.ERROR, detail="idem_race_lost")
            result.strategy = strategy.name
            return result
        if result.outcome is Outcome.CONFLICT:
            # A concurrent retry of *this same* request may have won the slot first
            # (23P01 fires before the idempotency UNIQUE check). Replay it instead of 409.
            if (replayed := await self._replay(strategy.table, req)) is not None:
                replayed.strategy = strategy.name
                return replayed
        if result.outcome is Outcome.CREATED and strategy.table == GUARDED and self.availability:
            await self.availability.invalidate(req.resource_id)
        return result

    # ------------------------------------------------------------------ reads / cancel
    async def get(self, booking_id: int, table: str = GUARDED) -> Booking:
        async with self.engine.connect() as conn:
            row = (await conn.execute(text(f"SELECT {_cols(table)} FROM {table} WHERE id = :i"), {"i": booking_id})).first()
        if row is None:
            raise NotFound(f"booking {booking_id} not found")
        return row_to_booking(row)

    async def list_for_user(
        self, user_id: int, *, limit: int = 20, before: datetime | None = None, before_id: int | None = None
    ) -> list[Booking]:
        """Keyset pagination on (created_at DESC, id DESC), served by bookings_user_recent."""
        sql = f"SELECT {_cols(GUARDED)} FROM bookings WHERE user_id = :u"
        params: dict = {"u": user_id, "l": limit}
        if before is not None:
            sql += " AND (created_at, id) < (:b, :bi)"
            params |= {"b": before, "bi": before_id if before_id is not None else 2**62}
        sql += " ORDER BY created_at DESC, id DESC LIMIT :l"
        async with self.engine.connect() as conn:
            rows = (await conn.execute(text(sql), params)).all()
        return [row_to_booking(r) for r in rows]

    async def cancel(self, booking_id: int, user_id: int) -> Booking:
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        f"UPDATE bookings SET status = 'cancelled', updated_at = now() "
                        f"WHERE id = :i AND user_id = :u AND status IN ('held','confirmed') RETURNING {_cols(GUARDED)}"
                    ),
                    {"i": booking_id, "u": user_id},
                )
            ).first()
            if row is None:
                existing = (
                    await conn.execute(
                        text(f"SELECT {_cols(GUARDED)} FROM bookings WHERE id = :i AND user_id = :u"), {"i": booking_id, "u": user_id}
                    )
                ).first()
                if existing is None:
                    raise NotFound(f"booking {booking_id} not found")
                b = row_to_booking(existing)
                if b.status == "cancelled":
                    return b  # cancel is idempotent
                raise Conflict(f"booking is {b.status}, cannot cancel")
            booking = row_to_booking(row)
            await conn.execute(
                text("INSERT INTO outbox (topic, aggregate_id, payload) VALUES ('booking.cancelled', :a, CAST(:p AS jsonb))"),
                {"a": booking.id, "p": f'{{"booking_id": {booking.id}}}'},
            )
        if self.availability:
            await self.availability.invalidate(booking.resource_id)
        return booking

    async def admin_cancel(self, booking_id: int, actor_id: int, reason: str = "") -> Booking:
        """Operator override: cancel anyone's live booking or hold, with an audit entry."""
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "UPDATE bookings SET status = 'cancelled', updated_at = now() "
                        f"WHERE id = :i AND status IN ('held','confirmed') RETURNING {_cols(GUARDED)}"
                    ),
                    {"i": booking_id},
                )
            ).first()
            if row is None:
                raise NotFound(f"live booking {booking_id} not found")
            booking = row_to_booking(row)
            await conn.execute(
                text("INSERT INTO outbox (topic, aggregate_id, payload) VALUES ('booking.cancelled', :a, CAST(:p AS jsonb))"),
                {"a": booking.id, "p": json.dumps({"booking_id": booking.id, "by": "admin", "reason": reason[:200]})},
            )
            await conn.execute(
                text("INSERT INTO audit_log (actor_id, action, target, details) VALUES (:a, 'booking.cancel', :t, CAST(:d AS jsonb))"),
                {"a": actor_id, "t": f"booking:{booking.id}", "d": json.dumps({"user_id": booking.user_id, "reason": reason[:200]})},
            )
        if self.availability:
            await self.availability.invalidate(booking.resource_id)
        return booking

    async def reschedule(self, booking_id: int, user_id: int, new: TimeRange, *, max_deadlock_retries: int = 3) -> Booking:
        """Move a confirmed booking in ONE statement: UPDATE ... SET during = new.

        The exclusion constraint checks the updated row against every *other* live row,
        so a move onto a taken slot fails with 23P01 and the booking keeps its old time.
        There is never a moment where the user holds both slots, or neither.
        """
        attempt = 0
        while True:
            try:
                async with self.engine.begin() as conn:
                    current = (
                        await conn.execute(
                            text(f"SELECT {_cols(GUARDED)} FROM bookings WHERE id = :i AND user_id = :u FOR UPDATE"),
                            {"i": booking_id, "u": user_id},
                        )
                    ).first()
                    if current is None:
                        raise NotFound(f"booking {booking_id} not found")
                    old = row_to_booking(current)
                    if old.status != "confirmed":
                        raise Conflict(f"booking is {old.status}, only confirmed bookings can be moved")
                    if old.end <= datetime.now(UTC):
                        raise Conflict("this booking is already over")
                    await conn.execute(LAZY_EXPIRE, {"r": old.resource_id, "s": new.start, "e": new.end})
                    row = (
                        await conn.execute(
                            text(
                                "UPDATE bookings SET during = tstzrange(:s, :e, '[)'), updated_at = now() "
                                f"WHERE id = :i RETURNING {_cols(GUARDED)}"
                            ),
                            {"s": new.start, "e": new.end, "i": booking_id},
                        )
                    ).one()
                    booking = row_to_booking(row)
                    await conn.execute(
                        text("INSERT INTO outbox (topic, aggregate_id, payload) VALUES ('booking.rescheduled', :a, CAST(:p AS jsonb))"),
                        {
                            "a": booking.id,
                            "p": json.dumps(
                                {
                                    "booking_id": booking.id,
                                    "user_id": user_id,
                                    "from": [old.start.isoformat(), old.end.isoformat()],
                                    "to": [booking.start.isoformat(), booking.end.isoformat()],
                                }
                            ),
                        },
                    )
                break
            except IntegrityError as exc:
                if sqlstate(exc) == EXCLUSION_VIOLATION:
                    raise SlotTaken("the new time overlaps an existing booking; your booking was not changed") from exc
                raise
            except DBAPIError as exc:
                if sqlstate(exc) == DEADLOCK_DETECTED and attempt < max_deadlock_retries:
                    await sleep_backoff(attempt, 5, 100)
                    attempt += 1
                    continue
                raise
        if self.availability:
            await self.availability.invalidate(booking.resource_id)
        return booking

    # ------------------------------------------------------------------ product reads
    async def set_title(self, booking_id: int, title: str | None) -> None:
        if not title or not title.strip():
            return
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO booking_notes (booking_id, title) VALUES (:b, :t) "
                    "ON CONFLICT (booking_id) DO UPDATE SET title = EXCLUDED.title"
                ),
                {"b": booking_id, "t": title.strip()[:120]},
            )

    async def list_enriched(self, user_id: int, scope: str = "upcoming", limit: int = 100) -> list[dict]:
        where = {
            "upcoming": "b.status IN ('confirmed','held') AND upper(b.during) > now()",
            "past": "b.status = 'confirmed' AND upper(b.during) <= now()",
            "cancelled": "b.status IN ('cancelled','expired')",
            "all": "true",
        }.get(scope)
        if where is None:
            raise ValidationFailed("scope must be upcoming, past, cancelled or all")
        order = "lower(b.during) ASC" if scope == "upcoming" else "lower(b.during) DESC"
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT b.id, b.resource_id, b.user_id, lower(b.during) AS start, upper(b.during) AS "end", b.status,
                               b.created_at, b.expires_at, n.title, r.name AS space_name, r.kind AS space_kind, r.location
                        FROM bookings b
                        JOIN resources r ON r.id = b.resource_id
                        LEFT JOIN booking_notes n ON n.booking_id = b.id
                        WHERE b.user_id = :u AND NOT r.internal AND {where}
                        ORDER BY {order} LIMIT :l
                        """
                    ),
                    {"u": user_id, "l": limit},
                )
            ).all()
        return [dict(r._mapping) for r in rows]

    async def summary(self, user_id: int) -> dict:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT
                          count(*) FILTER (WHERE status = 'confirmed' AND upper(during) > now())                AS upcoming,
                          count(*) FILTER (WHERE status = 'held' AND expires_at > now())                        AS active_holds,
                          count(*) FILTER (WHERE status = 'confirmed' AND upper(during) <= now())               AS completed,
                          count(*) FILTER (WHERE status = 'cancelled')                                          AS cancelled,
                          coalesce(sum(extract(epoch FROM upper(during) - lower(during))) FILTER (
                              WHERE status = 'confirmed' AND lower(during) >= date_trunc('month', now())
                                AND lower(during) < date_trunc('month', now()) + interval '1 month'), 0) / 3600.0 AS hours_this_month,
                          count(DISTINCT resource_id) FILTER (WHERE status = 'confirmed')                        AS spaces_used
                        FROM bookings WHERE user_id = :u
                          AND resource_id IN (SELECT id FROM resources WHERE NOT internal)
                        """
                    ),
                    {"u": user_id},
                )
            ).one()
        return {k: (round(float(v), 1) if k == "hours_this_month" else int(v)) for k, v in row._mapping.items()}

    async def inbox(self, user_id: int, limit: int = 50) -> list[dict]:
        """The user's events as they travelled through the outbox pipeline."""
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT o.id, o.topic, o.created_at, o.published_at, o.dead_at, o.attempts, o.payload,
                               nt.sent_at AS delivered_at, b.id AS booking_id, lower(b.during) AS start, upper(b.during) AS "end",
                               r.name AS space_name, n.title
                        FROM outbox o
                        JOIN bookings b ON b.id = o.aggregate_id
                        JOIN resources r ON r.id = b.resource_id
                        LEFT JOIN booking_notes n ON n.booking_id = b.id
                        LEFT JOIN notifications nt ON nt.outbox_id = o.id
                        WHERE b.user_id = :u AND NOT r.internal
                        ORDER BY o.id DESC LIMIT :l
                        """
                    ),
                    {"u": user_id, "l": limit},
                )
            ).all()
        return [dict(r._mapping) for r in rows]

    async def detail(self, booking_id: int, user_id: int) -> dict:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT b.id, b.resource_id, b.user_id, lower(b.during) AS start, upper(b.during) AS "end", b.status,
                               b.created_at, b.expires_at, n.title, r.name AS space_name, r.kind AS space_kind, r.location
                        FROM bookings b JOIN resources r ON r.id = b.resource_id
                        LEFT JOIN booking_notes n ON n.booking_id = b.id
                        WHERE b.id = :i AND b.user_id = :u
                        """
                    ),
                    {"i": booking_id, "u": user_id},
                )
            ).first()
        if row is None:
            raise NotFound(f"booking {booking_id} not found")
        return dict(row._mapping)

    async def cancel_temporal(self, booking_id: int, user_id: int) -> None:
        """Temporal PK cannot be partial, so cancel = DELETE (see temporal.py)."""
        async with self.engine.begin() as conn:
            res = await conn.execute(text(f"DELETE FROM {TEMPORAL} WHERE id = :i AND user_id = :u"), {"i": booking_id, "u": user_id})
        if res.rowcount == 0:
            raise NotFound(f"booking {booking_id} not found")

    # ------------------------------------------------------------- multi-resource batch
    async def book_many(
        self, user_id: int, items: list[tuple[int, TimeRange]], idem_key: str, *, max_deadlock_retries: int = 3
    ) -> list[Booking]:
        """All-or-nothing booking across several resources (e.g. GPU node + its lab bench).

        Deadlock avoidance: lock resource rows in *sorted id order*. Two batches touching
        {A, B} in opposite orders can then never hold-and-wait in a cycle. A 40P01 retry
        loop remains as defense in depth. The exclusion constraint still arbitrates overlap.
        """
        reqs = [BookingRequest(user_id, rid, rng, f"{idem_key}:{i}") for i, (rid, rng) in enumerate(items)]
        attempt = 0
        while True:
            try:
                async with self.engine.begin() as conn:
                    existing = [await find_by_idem(conn, GUARDED, user_id, r.idem_key) for r in reqs]
                    if all(existing):
                        return [e[0] for e in existing if e]
                    ids = sorted({r.resource_id for r in reqs})
                    locked = (
                        (await conn.execute(text("SELECT id FROM resources WHERE id = ANY(:ids) ORDER BY id FOR UPDATE"), {"ids": ids}))
                        .scalars()
                        .all()
                    )
                    if len(locked) != len(ids):
                        raise NotFound("one or more resources not found", details={"missing": sorted(set(ids) - set(locked))})
                    out = [await insert_booking(conn, GUARDED, r) for r in reqs]
                break
            except DBAPIError as exc:
                code = sqlstate(exc)
                if code == EXCLUSION_VIOLATION:
                    raise SlotTaken("at least one requested slot is taken; nothing was booked") from exc
                if code == DEADLOCK_DETECTED and attempt < max_deadlock_retries:
                    await sleep_backoff(attempt, 10, 200)
                    attempt += 1
                    continue
                if code == DEADLOCK_DETECTED:
                    raise TooBusy("deadlock retries exhausted") from exc
                raise
        if self.availability:
            for rid in {r.resource_id for r in reqs}:
                await self.availability.invalidate(rid)
        return out
