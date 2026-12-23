"""PostgreSQL 18 temporal primary key: PRIMARY KEY (resource_id, during WITHOUT OVERLAPS).

Same guarantee as the hand-written EXCLUDE constraint (PG implements it as a GiST-backed
exclusion constraint), with declarative syntax and FK support (`PERIOD` references).

Limitation versus `constraint`: a primary key cannot be partial, so there is no
`WHERE status <> 'cancelled'`. Cancelling a booking must DELETE (or archive) the row.
That is why holds and soft-cancel live on the `bookings` table.

Measured finding (PG 18.x): under ~20 simultaneous conflicting INSERTs, the race harness
occasionally produced a two-backend wait cycle on transactionid locks that the deadlock
detector did not break for ~2 minutes (the hand-written EXCLUDE on `bookings` never did
this in the same harness). Mitigation: bound every attempt with SET LOCAL lock_timeout
and retry on 55P03. A legitimate wait here (for the winner to commit) lasts milliseconds.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import TEMPORAL, insert_booking
from app.domain import BookingRequest, BookingResult, Outcome
from app.errors import TooBusy
from app.strategies.base import BookingStrategy, retry_on_deadlock


class TemporalPKStrategy(BookingStrategy):
    name = "temporal_pk"
    table = TEMPORAL
    description = "PG18 PRIMARY KEY (resource_id, during WITHOUT OVERLAPS); single INSERT; conflict -> 409."

    def __init__(self, lock_timeout_ms: int = 750, max_retries: int = 8) -> None:
        self.lock_timeout_ms = int(lock_timeout_ms)
        self.max_retries = max_retries

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        async def attempt(serialize: bool = False) -> BookingResult:
            async with engine.begin() as conn:
                if serialize:
                    # Fallback: queue behind other fallbacks for this resource. No cycle among them.
                    await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": req.resource_id})
                else:
                    await conn.execute(text(f"SET LOCAL lock_timeout = {self.lock_timeout_ms}"))
                booking = await insert_booking(conn, TEMPORAL, req)
            return BookingResult(Outcome.CREATED, booking)

        try:
            return await retry_on_deadlock(attempt, 3, retry_lock_timeout=True)
        except TooBusy:
            result = await retry_on_deadlock(lambda: attempt(True), self.max_retries * 3)
            result.retries += 3
            return result
