"""CONTROL GROUP. Check-then-insert under READ COMMITTED. It double-books, and that is the point.

Why it fails: under READ COMMITTED each statement sees a snapshot taken when *that
statement* starts. T1 and T2 both run the overlap SELECT before either commits, both see
"free", both INSERT. Nothing in the database relates the SELECT to the INSERT, so there
is no row to lock and no constraint to violate. (REPEATABLE READ does not help either:
it freezes the snapshot, but write skew on a *predicate* is still allowed. Only
SERIALIZABLE's SSI predicate locks detect it; see `serializable.py`.)
"""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import LAB, insert_booking, overlap_exists
from app.domain import BookingRequest, BookingResult, Outcome
from app.strategies.base import BookingStrategy


class NaiveStrategy(BookingStrategy):
    name = "naive"
    description = "SELECT overlap, then INSERT (READ COMMITTED). Double-books under concurrency; control group only."
    correct = False

    def __init__(self, race_window_ms: int = 0, *, table: str = LAB) -> None:
        self.table = table
        # A widened window makes the race *deterministic* in tests: every contender is
        # guaranteed to finish its check before anyone inserts.
        self.race_window_ms = race_window_ms

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        async with engine.begin() as conn:
            await self.lazy_expire(conn, req)
            if await overlap_exists(conn, self.table, req.resource_id, req.during.start, req.during.end):
                return BookingResult(Outcome.CONFLICT, detail="overlap_seen")
            if self.race_window_ms:
                await asyncio.sleep(self.race_window_ms / 1000)
            booking = await insert_booking(conn, self.table, req)
        return BookingResult(Outcome.CREATED, booking)
