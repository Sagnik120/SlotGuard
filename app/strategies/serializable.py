"""SERIALIZABLE isolation (Serializable Snapshot Isolation) + retry on 40001.

The same naive check-then-insert code becomes correct: SSI takes SIRead *predicate*
locks for the overlap SELECT; when T2 inserts into a range T1 read (and vice versa),
Postgres detects the dangerous rw-antidependency cycle and aborts one transaction with
SQLSTATE 40001. The application must retry. We record the abort rate as the comparison
point against the exclusion constraint, which never aborts, it just says "taken".
"""

from __future__ import annotations

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import LAB, SERIALIZATION_FAILURE, insert_booking, overlap_exists, sqlstate
from app.domain import BookingRequest, BookingResult, Outcome
from app.strategies.base import BookingStrategy
from app.util.backoff import sleep_backoff


class SerializableStrategy(BookingStrategy):
    name = "serializable"
    description = "Naive check-then-insert, but at SERIALIZABLE isolation; retry on 40001 with backoff."

    def __init__(self, max_retries: int = 8, base_ms: float = 5.0, cap_ms: float = 200.0, *, table: str = LAB) -> None:
        self.table = table
        self.max_retries = max_retries
        self.base_ms = base_ms
        self.cap_ms = cap_ms

    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        retries = 0
        while True:
            try:
                async with engine.connect() as raw:
                    conn = await raw.execution_options(isolation_level="SERIALIZABLE")
                    async with conn.begin():
                        await self.lazy_expire(conn, req)
                        if await overlap_exists(conn, self.table, req.resource_id, req.during.start, req.during.end):
                            return BookingResult(Outcome.CONFLICT, retries=retries, detail="overlap_seen")
                        booking = await insert_booking(conn, self.table, req)
                return BookingResult(Outcome.CREATED, booking, retries=retries)
            except DBAPIError as exc:
                if sqlstate(exc) != SERIALIZATION_FAILURE:
                    raise
                if retries >= self.max_retries:
                    return BookingResult(Outcome.CONFLICT, retries=retries, detail="ssi_retries_exhausted")
                await sleep_backoff(retries, self.base_ms, self.cap_ms)
                retries += 1
