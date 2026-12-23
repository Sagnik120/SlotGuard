"""The race lab: fire N truly simultaneous bookings at ONE slot and audit the result.

Used by the concurrency tests, by `bench/race_bench.py`, and by the live-demo endpoint
`POST /api/v1/lab/race`. Determinism comes from two things:
  1. an asyncio barrier (Event): every contender is created and parked before any starts;
  2. for `naive`, a widened check->insert window, so every contender passes its
     SELECT before anyone INSERTs. Without it the race is real but probabilistic.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.sql import audit_double_bookings
from app.domain import BookingRequest, Outcome, TimeRange
from app.errors import AppError
from app.strategies.base import BookingStrategy
from app.strategies.naive import NaiveStrategy

# Synthetic contenders book as these ids, far above any real account id.
LAB_USER_BASE = 900_000_000


@dataclass
class RaceReport:
    strategy: str
    contenders: int
    created: int
    conflicts: int
    errors: int
    double_bookings: int
    retries: int
    elapsed_ms: float
    resource_id: int
    table: str = ""
    caught_by_db: int = 0  # conflicts the exclusion constraint (not the app strategy) produced
    outcomes: dict[str, int] = field(default_factory=dict)

    @property
    def correct(self) -> bool:
        return self.double_bookings == 0 and self.created <= 1


async def new_resource(engine: AsyncEngine, kind: str = "gpu", name: str | None = None) -> int:
    async with engine.begin() as conn:
        return int(
            (
                await conn.execute(
                    text("INSERT INTO resources (kind, name, internal) VALUES (:k, :n, true) RETURNING id"),
                    {"k": kind, "n": name or f"lab-{uuid.uuid4().hex[:8]}"},
                )
            ).scalar_one()
        )


async def run_race(
    engine: AsyncEngine,
    strategy: BookingStrategy,
    contenders: int,
    *,
    race_window_ms: int | None = None,
    resource_id: int | None = None,
) -> RaceReport:
    if race_window_ms is not None and isinstance(strategy, NaiveStrategy):
        strategy = NaiveStrategy(race_window_ms=race_window_ms, table=strategy.table)
    rid = resource_id or await new_resource(engine)
    start = datetime(2030, 1, 1, 10, tzinfo=UTC) + timedelta(hours=rid % 5000)
    slot = TimeRange(start, start + timedelta(hours=1))
    go = asyncio.Event()
    run_id = uuid.uuid4().hex[:8]

    async def contender(i: int):
        await go.wait()
        req = BookingRequest(user_id=LAB_USER_BASE + i, resource_id=rid, during=slot, idem_key=f"race-{run_id}-{i}")
        try:
            return await strategy.book(engine, req)
        except AppError as exc:
            return exc

    tasks = [asyncio.create_task(contender(i)) for i in range(contenders)]
    await asyncio.sleep(0)  # let every task reach the barrier
    t0 = time.perf_counter()
    go.set()
    results = await asyncio.gather(*tasks)
    elapsed = (time.perf_counter() - t0) * 1000

    tally: Counter[str] = Counter()
    retries = caught = 0
    for r in results:
        if isinstance(r, Exception):
            tally[type(r).__name__] += 1
        else:
            tally[r.outcome.value] += 1
            retries += r.retries
            caught += r.extra.get("caught_by") == "database"
    async with engine.connect() as conn:
        doubles = await audit_double_bookings(conn, strategy.table, [rid])
    return RaceReport(
        strategy=strategy.name,
        contenders=contenders,
        created=tally[Outcome.CREATED.value],
        conflicts=tally[Outcome.CONFLICT.value],
        errors=sum(v for k, v in tally.items() if k not in (Outcome.CREATED.value, Outcome.CONFLICT.value)),
        double_bookings=doubles,
        retries=retries,
        elapsed_ms=round(elapsed, 2),
        resource_id=rid,
        table=strategy.table,
        caught_by_db=caught,
        outcomes=dict(tally),
    )
