"""Property-based tests (Hypothesis).

1. Pure: TimeRange.overlaps agrees with Postgres `&&` for arbitrary ranges.
2. Pure: clip_and_merge output is sorted, disjoint, non-touching and inside the window.
3. DB: random concurrent interleavings of book / hold / cancel / confirm NEVER violate
   "no overlap among live bookings", for every correct strategy.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.db.sql import audit_double_bookings
from app.domain import BookingRequest, Outcome, TimeRange
from app.errors import AppError
from app.services.availability import clip_and_merge
from app.services.booking import BookingService
from app.services.holds import HoldService
from app.strategies.registry import build_strategies
from tests.conftest import TEST_DB

pytestmark = pytest.mark.property
BASE = datetime(2035, 1, 1, tzinfo=UTC)
minutes = st.integers(min_value=0, max_value=24 * 60)


def rng_of(a, b):
    lo, hi = sorted((a, b))
    if lo == hi:
        hi += 1
    return TimeRange(BASE + timedelta(minutes=lo), BASE + timedelta(minutes=hi))


@given(st.lists(minutes, min_size=1, max_size=40), minutes, minutes)
def test_clip_and_merge_output_is_canonical(points, a, b):
    w = rng_of(a, b)
    pieces = [rng_of(points[i], points[i + 1]) for i in range(0, len(points) - 1, 2)]
    out = clip_and_merge([(p.start, p.end) for p in pieces], w.start, w.end)
    for s, e in out:
        assert w.start <= s < e <= w.end
    for (_s1, e1), (s2, _e2) in zip(out, out[1:], strict=False):
        assert e1 < s2  # disjoint AND not touching


@pytest.mark.integration
@settings(max_examples=60, deadline=None)
@given(minutes, minutes, minutes, minutes)
def test_python_overlap_matches_postgres(migrated, a, b, c, d):
    r1, r2 = rng_of(a, b), rng_of(c, d)

    async def pg():
        eng = create_async_engine(TEST_DB)
        async with eng.connect() as conn:
            v = (
                await conn.execute(
                    text("SELECT tstzrange(:a,:b,'[)') && tstzrange(:c,:d,'[)')"), {"a": r1.start, "b": r1.end, "c": r2.start, "d": r2.end}
                )
            ).scalar()
        await eng.dispose()
        return v

    assert r1.overlaps(r2) == asyncio.run(pg())


op = st.tuples(
    st.sampled_from(["book", "book", "hold", "cancel", "confirm"]),
    st.integers(0, 1),  # resource index
    st.integers(0, 10),  # start slot (30-minute grid)
    st.integers(1, 4),  # length in slots
    st.integers(1, 6),  # user id
)

CORRECT = ["pessimistic", "optimistic", "constraint", "serializable"]


@pytest.mark.integration
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(ops=st.lists(op, min_size=5, max_size=40), strategy=st.sampled_from(CORRECT), chunk=st.integers(2, 10))
def test_random_interleavings_preserve_no_overlap(migrated, ops, strategy, chunk):
    async def scenario():
        eng = create_async_engine(TEST_DB, pool_size=20, max_overflow=0)
        strategies = build_strategies(Settings(optimistic_max_retries=30, serializable_max_retries=30))
        strat = strategies[strategy]
        svc = BookingService(eng)
        holds = HoldService(eng, svc, None, None, ttl_s=60)
        async with eng.begin() as conn:
            rids = [
                (await conn.execute(text("INSERT INTO resources (kind,name) VALUES ('gpu','prop') RETURNING id"))).scalar_one()
                for _ in range(2)
            ]
        created: list[int] = []

        async def run(i, o):
            kind, ri, s, ln, user = o
            r = TimeRange(BASE + timedelta(minutes=30 * s), BASE + timedelta(minutes=30 * (s + ln)))
            req = BookingRequest(user, rids[ri], r, f"p{i}-{kind}")
            try:
                if kind == "book":
                    res = await svc.book(strat, req)
                elif kind == "hold":
                    res = await holds.create(req)
                elif kind == "cancel" and created:
                    await svc.cancel(created[i % len(created)], user)
                    return
                elif kind == "confirm" and created:
                    await holds.confirm(created[i % len(created)], user)
                    return
                else:
                    return
                if res.outcome is Outcome.CREATED and res.booking and strat.table == "bookings":
                    created.append(res.booking.id)
            except AppError:
                pass  # 404 / 409 / 410 are legitimate outcomes of random ops

        for start in range(0, len(ops), chunk):  # each chunk runs fully concurrently
            await asyncio.gather(*[run(start + j, o) for j, o in enumerate(ops[start : start + chunk])])
        async with eng.connect() as conn:
            doubles = await audit_double_bookings(conn, strat.table, rids)
            guarded = await audit_double_bookings(conn, "bookings", rids)
        await eng.dispose()
        return doubles, guarded

    doubles, guarded = asyncio.run(scenario())
    assert doubles == 0 and guarded == 0
