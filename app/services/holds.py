"""Hold -> confirm (the "cart"), with the database as the single source of truth.

* POST /holds      INSERT status='held', expires_at = now() + ttl  (exclusion constraint applies:
                   a hold blocks the slot exactly like a booking does)
                   + Redis key hold:{id} with the same TTL, a *hint* for fast UI countdowns.
* confirm          UPDATE ... SET status='confirmed' WHERE id=:id AND status='held' AND expires_at > now()
                   One conditional statement: there is no window between "check" and "set".
* sweeper          expires due holds in batches with FOR UPDATE SKIP LOCKED.

Hold expiry racing confirm: both are UPDATEs of the same row, so Postgres serializes them
with the row lock. If the sweeper wins, confirm re-evaluates `status='held'` on the new
row version -> 0 rows -> 410 HOLD_EXPIRED. If confirm wins, the sweeper's SKIP LOCKED
skips the row, and afterwards it is no longer 'held'. Redis never decides either outcome.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import metrics
from app.db.sql import GUARDED, _cols, enqueue_outbox, row_to_booking
from app.domain import Booking, BookingRequest, BookingResult, Outcome
from app.errors import Conflict, HoldExpired, NotFound
from app.services.availability import AvailabilityService
from app.services.booking import BookingService
from app.services.redis_client import RedisGateway
from app.strategies.base import BookingStrategy
from app.strategies.constraint import _LAZY_EXPIRE


class _HoldStrategy(BookingStrategy):
    """The constraint strategy, but inserting status='held' with an expiry."""

    name = "hold"
    table = GUARDED
    description = "constraint-guarded hold"

    def __init__(self, ttl_s: int) -> None:
        self.ttl_s = ttl_s

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        from app.db.sql import insert_booking

        async with engine.begin() as conn:
            await conn.execute(_LAZY_EXPIRE, {"r": req.resource_id, "s": req.during.start, "e": req.during.end})
            db_now = (await conn.execute(text("SELECT now()"))).scalar_one()
            booking = await insert_booking(conn, GUARDED, req, status="held", expires_at=db_now + timedelta(seconds=self.ttl_s))
        return BookingResult(Outcome.CREATED, booking)


class HoldService:
    def __init__(
        self,
        engine: AsyncEngine,
        bookings: BookingService,
        availability: AvailabilityService | None,
        redis: RedisGateway | None,
        ttl_s: int,
    ) -> None:
        self.engine = engine
        self.bookings = bookings
        self.availability = availability
        self.redis = redis
        self.strategy = _HoldStrategy(ttl_s)
        self.ttl_s = ttl_s

    async def create(self, req: BookingRequest, *, ttl_s: int | None = None) -> BookingResult:
        ttl = ttl_s or self.ttl_s
        strategy = self.strategy if ttl == self.strategy.ttl_s else _HoldStrategy(ttl)
        result = await self.bookings.book(strategy, req)
        if result.outcome is Outcome.CREATED and result.booking and self.redis:
            b = result.booking
            await self.redis.safe(lambda r: r.set(f"hold:{b.id}", str(b.user_id), ex=ttl))
        return result

    async def confirm(self, hold_id: int, user_id: int) -> Booking:
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "UPDATE bookings SET status = 'confirmed', expires_at = NULL, updated_at = now() "
                        "WHERE id = :i AND user_id = :u AND status = 'held' AND expires_at > now() "
                        f"RETURNING {_cols(GUARDED)}"
                    ),
                    {"i": hold_id, "u": user_id},
                )
            ).first()
            if row is not None:
                booking = row_to_booking(row)
                await enqueue_outbox(conn, "booking.confirmed", booking)
            else:
                existing = (
                    await conn.execute(
                        text(f"SELECT {_cols(GUARDED)} FROM bookings WHERE id = :i AND user_id = :u"), {"i": hold_id, "u": user_id}
                    )
                ).first()
                if existing is None:
                    raise NotFound(f"hold {hold_id} not found")
                b = row_to_booking(existing)
                if b.status == "confirmed":
                    return b  # confirm is idempotent: a retried confirm returns the same booking
                if b.status in ("held", "expired"):  # past expires_at (swept or not yet swept)
                    raise HoldExpired("hold expired before confirmation; the slot was released")
                raise Conflict(f"hold is {b.status}")
        if self.redis:
            await self.redis.safe(lambda r: r.delete(f"hold:{hold_id}"))
        if self.availability:
            await self.availability.invalidate(booking.resource_id)
        return booking

    async def release(self, hold_id: int, user_id: int) -> Booking:
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "UPDATE bookings SET status = 'cancelled', updated_at = now() "
                        f"WHERE id = :i AND user_id = :u AND status = 'held' RETURNING {_cols(GUARDED)}"
                    ),
                    {"i": hold_id, "u": user_id},
                )
            ).first()
        if row is None:
            raise NotFound(f"active hold {hold_id} not found")
        b = row_to_booking(row)
        if self.redis:
            await self.redis.safe(lambda r: r.delete(f"hold:{hold_id}"))
        if self.availability:
            await self.availability.invalidate(b.resource_id)
        return b

    async def status(self, hold_id: int, user_id: int) -> dict:
        """Redis answers the hot 'seconds left' poll; the DB answers whenever Redis can't."""
        ttl = await self.redis.safe(lambda r: r.ttl(f"hold:{hold_id}")) if self.redis else None
        b = await self.bookings.get(hold_id)
        if b.user_id != user_id:
            raise NotFound(f"hold {hold_id} not found")
        if b.status == "held" and b.expires_at is not None:
            db_left = max(0, int((b.expires_at - datetime.now(UTC)).total_seconds()))
        else:
            db_left = 0
        source = "redis" if isinstance(ttl, int) and ttl >= 0 else "postgres"
        return {"booking": b, "seconds_left": ttl if source == "redis" else db_left, "source": source}


async def sweep_expired_holds(engine: AsyncEngine, batch: int, availability: AvailabilityService | None = None) -> int:
    """Expire due holds. SKIP LOCKED lets several sweepers run without blocking on each other or on confirm."""
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    WITH due AS (
                      SELECT id FROM bookings
                      WHERE status = 'held' AND expires_at <= now()
                      ORDER BY expires_at
                      LIMIT :n
                      FOR UPDATE SKIP LOCKED
                    )
                    UPDATE bookings b SET status = 'expired', updated_at = now()
                    FROM due WHERE b.id = due.id
                    RETURNING b.id, b.resource_id
                    """
                ),
                {"n": batch},
            )
        ).all()
    if rows:
        metrics.HOLDS_EXPIRED.inc(len(rows))
        if availability:
            for rid in {r.resource_id for r in rows}:
                await availability.invalidate(rid)
    return len(rows)
