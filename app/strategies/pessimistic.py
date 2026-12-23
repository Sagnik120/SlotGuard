"""Pessimistic locking: serialize all writers of one resource, then check-then-insert safely.

Two lock flavours, both transaction-scoped (released automatically at COMMIT/ROLLBACK):

* ``row``      - ``SELECT ... FROM resources WHERE id = :r FOR UPDATE``
* ``advisory`` - ``pg_advisory_xact_lock(:r)``; no row needed, cheaper, but invisible to
                 normal SQL, so every writer must cooperate.

Correct, but every booking for a hot resource queues behind one lock. p99 grows linearly
with the number of waiters, and `lock_timeout` is what stops the queue from growing forever.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import LAB, insert_booking, overlap_exists
from app.domain import BookingRequest, BookingResult, Outcome
from app.errors import NotFound
from app.strategies.base import BookingStrategy


class PessimisticStrategy(BookingStrategy):
    name = "pessimistic"
    description = "SELECT ... FOR UPDATE on the resource row, then check + insert. Correct; serializes per resource."

    def __init__(self, mode: str = "row", *, table: str = LAB) -> None:
        if mode not in ("row", "advisory"):
            raise ValueError(mode)
        self.mode = mode
        self.table = table

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        async with engine.begin() as conn:
            if self.mode == "row":
                got = (await conn.execute(text("SELECT id FROM resources WHERE id = :r FOR UPDATE"), {"r": req.resource_id})).first()
                if got is None:
                    raise NotFound(f"resource {req.resource_id} not found")
            else:
                await conn.execute(text("SELECT pg_advisory_xact_lock(:r)"), {"r": req.resource_id})
            # Everyone below this line holds the lock: the check and the insert are now atomic.
            await self.lazy_expire(conn, req)
            if await overlap_exists(conn, self.table, req.resource_id, req.during.start, req.during.end):
                return BookingResult(Outcome.CONFLICT, detail="overlap_seen_under_lock")
            booking = await insert_booking(conn, self.table, req)
        return BookingResult(Outcome.CREATED, booking)


class AdvisoryLockStrategy(PessimisticStrategy):
    name = "pessimistic_advisory"
    description = "pg_advisory_xact_lock(resource_id), then check + insert. Correct; no row lock needed."

    def __init__(self, *, table: str = LAB) -> None:
        super().__init__(mode="advisory", table=table)
