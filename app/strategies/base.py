"""The strategy interface: every concurrency-control approach books through the same door.

Strategies own their transaction boundaries (they receive the engine, not a session)
because the retrying strategies (optimistic CAS, SERIALIZABLE) must start a *fresh*
transaction on every attempt.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import ClassVar

from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app import metrics
from app.db.sql import (
    DEADLOCK_DETECTED,
    EXCLUSION_VIOLATION,
    GUARDED,
    LAB,
    LAZY_EXPIRE,
    LOCK_NOT_AVAILABLE,
    QUERY_CANCELED,
    UNIQUE_VIOLATION,
    constraint_name,
    sqlstate,
)
from app.domain import BookingRequest, BookingResult, Outcome
from app.errors import TooBusy
from app.util.backoff import sleep_backoff


class IdempotencyRace(Exception):
    """Two requests with the same (user_id, idem_key) raced; the loser must replay the winner."""


class BookingStrategy(ABC):
    """`table` picks the arena:

    * LAB (``bookings_lab``, no constraint): the strategy's own logic is the only guard, so
      the race harness measures whether *it* is correct.
    * GUARDED (``bookings``, with the exclusion constraint): production. App-level
      strategies still run their lock / CAS / SSI protocol first, and the constraint is a
      backstop. A 23P01 here means "the app layer let a race through and the database
      caught it"; it is counted as ``booking_backstop_catches_total``.
    """

    name: ClassVar[str]
    description: ClassVar[str]
    correct: ClassVar[bool] = True  # `naive` is the only one that is not (on its own)
    table: str = LAB

    @property
    def backstopped(self) -> bool:
        """True when an app-level strategy runs on the constraint-guarded table."""
        return self.table == GUARDED and self.name not in ("constraint", "hold")

    async def lazy_expire(self, conn, req: BookingRequest) -> None:
        if self.table == GUARDED:
            await conn.execute(LAZY_EXPIRE, {"r": req.resource_id, "s": req.during.start, "e": req.during.end})

    async def book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult:
        t0 = time.perf_counter()
        try:
            if self.backstopped:
                # Exclusion checks can deadlock (40P01) when two inserters race; on the guarded
                # table that only means "lost the race", so retry and get a clean 23P01.
                result = await retry_on_deadlock(lambda: self._book(engine, req), 3)
            else:
                result = await self._book(engine, req)
        except IntegrityError as exc:
            result = self._map_integrity(exc)
        except DBAPIError as exc:
            if sqlstate(exc) in (LOCK_NOT_AVAILABLE, QUERY_CANCELED):
                # lock_timeout / statement_timeout: shed load instead of queueing forever
                metrics.BOOKING_ATTEMPTS.labels(self.name, "timeout").inc()
                raise TooBusy("lock wait exceeded lock_timeout", retry_after_s=1) from exc
            raise
        result.strategy = self.name
        if result.outcome is Outcome.CONFLICT:
            caught_by_db = result.detail.startswith("db_constraint")
            result.extra["caught_by"] = "database" if caught_by_db else "application"
            if caught_by_db and self.backstopped:
                metrics.BACKSTOP_CATCHES.labels(self.name).inc()
        metrics.BOOKING_LATENCY.labels(self.name).observe(time.perf_counter() - t0)
        metrics.BOOKING_ATTEMPTS.labels(self.name, result.outcome.value).inc()
        if result.retries:
            metrics.BOOKING_RETRIES.labels(self.name).inc(result.retries)
        return result

    @abstractmethod
    async def _book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult: ...

    @staticmethod
    def _map_integrity(exc: IntegrityError) -> BookingResult:
        code = sqlstate(exc)
        name = constraint_name(exc) or ""
        if code == UNIQUE_VIOLATION and name.endswith("_user_idem_key"):
            raise IdempotencyRace() from exc
        if code == EXCLUSION_VIOLATION or (code == UNIQUE_VIOLATION and name.endswith("_pk")):
            return BookingResult(Outcome.CONFLICT, detail=f"db_constraint:{name or code}")
        raise exc


async def retry_on_deadlock(
    attempt: Callable[[], Awaitable[BookingResult]],
    max_retries: int = 5,
    *,
    retry_lock_timeout: bool = False,
) -> BookingResult:
    """Retry a single-INSERT booking that lost a lock-wait cycle.

    40P01: the deadlock detector aborted us (lost an exclusion-constraint race).
    55P03: (opt-in) our own SET LOCAL lock_timeout fired. Used by temporal_pk, where we
           observed wait cycles the detector did not break promptly (see DESIGN.md §8).
    Either way the transaction rolled back, so the cycle is gone and a retry is safe.
    """
    codes = {DEADLOCK_DETECTED} | ({LOCK_NOT_AVAILABLE} if retry_lock_timeout else set())
    retries = 0
    while True:
        try:
            result = await attempt()
            result.retries += retries
            return result
        except IntegrityError:
            raise
        except DBAPIError as exc:
            code = sqlstate(exc)
            if code not in codes:
                raise
            if retries >= max_retries:
                raise TooBusy("lock-wait retries exhausted", retry_after_s=1) from exc
            await sleep_backoff(retries, 2.0, 50.0)
            retries += 1
