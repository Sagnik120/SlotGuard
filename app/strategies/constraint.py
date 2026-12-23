"""Correct by construction: let the database arbitrate with a GiST exclusion constraint.

    CONSTRAINT no_overlap EXCLUDE USING gist (resource_id WITH =, during WITH &&)
        WHERE (status IN ('held','confirmed'))

One INSERT, no application-level check. How it works internally: on insert, Postgres
probes the GiST index for any live tuple with an equal resource_id AND an overlapping
range. If it finds a tuple from a still-in-progress transaction, the inserter *waits on
that transaction's lock* (like a unique index does). When the other transaction
commits, the probe fails with SQLSTATE 23P01 (exclusion_violation); if it aborts, our
insert proceeds. Only actually-overlapping requests ever wait, unlike a per-resource lock.

Found by the race harness on the PG18 temporal key (same exclusion machinery; see the
comments in PostgreSQL's execIndexing.c): unlike a
B-tree unique index, an exclusion check runs *after* the tuple is in the heap. Two
conflicting inserters can each see the other's in-progress tuple and wait on each
other, and the deadlock detector aborts one with 40P01 instead of 23P01. So a deadlock
here is not a bug: it means "lost the race". We retry; the retry sees the committed
winner and gets a clean 23P01 -> 409.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import GUARDED, LAZY_EXPIRE, insert_booking
from app.domain import BookingRequest, BookingResult, Outcome
from app.errors import TooBusy
from app.strategies.base import BookingStrategy, retry_on_deadlock

_LAZY_EXPIRE = LAZY_EXPIRE  # re-exported for holds.py


class ConstraintStrategy(BookingStrategy):
    name = "constraint"
    table = GUARDED
    description = "Single INSERT guarded by EXCLUDE USING gist; SQLSTATE 23P01 -> 409. The DB arbitrates."

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        async def attempt(serialize: bool = False) -> BookingResult:
            async with engine.begin() as conn:
                if serialize:
                    # Fallback: queue behind other fallbacks for this resource. No cycle among them.
                    await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": req.resource_id})
                else:
                    # Break wait cycles fast (default deadlock_timeout is 1 s); 55P03 is retried.
                    await conn.execute(text("SET LOCAL lock_timeout = 500"))
                await conn.execute(_LAZY_EXPIRE, {"r": req.resource_id, "s": req.during.start, "e": req.during.end})
                booking = await insert_booking(conn, GUARDED, req)
            return BookingResult(Outcome.CREATED, booking)

        try:
            return await retry_on_deadlock(attempt, max_retries=3, retry_lock_timeout=True)
        except TooBusy:
            # Heavy overlap on one resource: stop racing optimistically and serialize per resource.
            result = await retry_on_deadlock(lambda: attempt(True), max_retries=25)
            result.retries += 3
            return result
