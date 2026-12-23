"""Optimistic concurrency: compare-and-swap on resources.version, retry with jittered backoff.

  1. read  v := resources.version
  2. check overlap (no locks taken)
  3. INSERT booking
  4. UPDATE resources SET version = v + 1 WHERE id = :r AND version = v
     -> 1 row: we won, COMMIT
     -> 0 rows: someone committed a booking on this resource since step 1: ROLLBACK, back off, retry

Why step 4 is safe under READ COMMITTED: if a competitor holds the row lock, our UPDATE
waits; when they commit, Postgres re-evaluates the WHERE clause against the *new* row
version (EvalPlanQual), sees version != v and matches 0 rows. Two winners are impossible.

Trade-off: the version is per *resource*, not per slot, so two non-overlapping bookings on
the same resource still conflict (a false conflict). Cheap at low contention, retry storm
at high contention. The benchmark matrix measures exactly where that crossover happens.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import LAB, insert_booking, overlap_exists
from app.domain import BookingRequest, BookingResult, Outcome
from app.errors import NotFound
from app.strategies.base import BookingStrategy
from app.util.backoff import sleep_backoff


class _CasLost(Exception):
    pass


class OptimisticStrategy(BookingStrategy):
    name = "optimistic"
    description = "version CAS on the resource row; retry with exponential backoff + full jitter."

    def __init__(self, max_retries: int = 8, base_ms: float = 5.0, cap_ms: float = 200.0, *, table: str = LAB) -> None:
        self.table = table
        self.max_retries = max_retries
        self.base_ms = base_ms
        self.cap_ms = cap_ms

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        retries = 0
        while True:
            try:
                async with engine.begin() as conn:
                    v = (
                        await conn.execute(text("SELECT version FROM resources WHERE id = :r"), {"r": req.resource_id})
                    ).scalar_one_or_none()
                    if v is None:
                        raise NotFound(f"resource {req.resource_id} not found")
                    await self.lazy_expire(conn, req)
                    if await overlap_exists(conn, self.table, req.resource_id, req.during.start, req.during.end):
                        return BookingResult(Outcome.CONFLICT, retries=retries, detail="overlap_seen")
                    booking = await insert_booking(conn, self.table, req)
                    res = await conn.execute(
                        text("UPDATE resources SET version = version + 1 WHERE id = :r AND version = :v"),
                        {"r": req.resource_id, "v": v},
                    )
                    if res.rowcount != 1:
                        raise _CasLost()  # leaving the `begin()` block via exception => ROLLBACK
                return BookingResult(Outcome.CREATED, booking, retries=retries)
            except _CasLost:
                if retries >= self.max_retries:
                    return BookingResult(Outcome.CONFLICT, retries=retries, detail="cas_retries_exhausted")
                await sleep_backoff(retries, self.base_ms, self.cap_ms)
                retries += 1
