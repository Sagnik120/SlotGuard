"""THE headline test (spec P0 #1): reproduce double-booking, then prove each fix.

Every contender is parked on an asyncio barrier and released at once. `naive` gets a
widened check->insert window, so its failure is deterministic instead of flaky; the
correct strategies are tested WITHOUT any artificial window AND with it.
"""

import asyncio
import random
from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.db.sql import audit_double_bookings
from app.domain import BookingRequest, Outcome, TimeRange
from app.services.lab import new_resource, run_race
from app.strategies.registry import build_strategies

pytestmark = pytest.mark.concurrency

STRATS = build_strategies(Settings(optimistic_max_retries=50, serializable_max_retries=50))
CORRECT = [n for n, s in STRATS.items() if s.correct]


async def test_naive_double_books_under_contention(engine):
    report = await run_race(engine, STRATS["naive"], contenders=30, race_window_ms=50)
    assert report.double_bookings > 0, "the control group must reproduce the bug"
    assert report.created > 1
    # 30 overlapping rows => C(30,2)=435 overlapping pairs
    assert report.double_bookings == report.created * (report.created - 1) // 2


@pytest.mark.parametrize("name", CORRECT)
async def test_correct_strategies_never_double_book(engine, name):
    report = await run_race(engine, STRATS[name], contenders=30)
    assert report.double_bookings == 0
    assert report.created == 1, report.outcomes
    assert report.conflicts == 29
    assert report.errors == 0


@pytest.mark.parametrize("name", CORRECT)
async def test_correct_strategies_repeated_rounds(engine, name):
    """Five rounds on fresh slots: flakiness would show up here."""
    for _ in range(5):
        report = await run_race(engine, STRATS[name], contenders=20)
        assert (report.created, report.double_bookings) == (1, 0)


@pytest.mark.parametrize("name", CORRECT)
async def test_many_users_many_overlapping_slots(engine, name):
    """200 random requests over 3 resources with overlapping, offset ranges."""
    rids = [await new_resource(engine) for _ in range(3)]
    base = datetime(2033, 1, 1, tzinfo=UTC)
    rng = random.Random(1234)
    go = asyncio.Event()

    async def one(i):
        await go.wait()
        start = base + timedelta(minutes=15 * rng.randrange(0, 16))
        req = BookingRequest(i + 1, rng.choice(rids), TimeRange(start, start + timedelta(minutes=15 * rng.randrange(1, 5))), f"m{i}")
        return await STRATS[name].book(engine, req)

    tasks = [asyncio.create_task(one(i)) for i in range(200)]
    await asyncio.sleep(0)
    go.set()
    results = await asyncio.gather(*tasks)
    assert any(r.outcome is Outcome.CREATED for r in results)
    async with engine.connect() as conn:
        assert await audit_double_bookings(conn, STRATS[name].table, rids) == 0


async def test_optimistic_false_conflicts_are_retried_to_success(engine):
    """Non-overlapping slots on ONE resource all conflict on the per-resource version,
    but backoff + retry gets every one of them booked: retries > 0, conflicts == 0."""
    rid = await new_resource(engine)
    base = datetime(2034, 1, 1, tzinfo=UTC)
    strat = STRATS["optimistic"]
    reqs = [BookingRequest(i + 1, rid, TimeRange(base + timedelta(hours=i), base + timedelta(hours=i + 1)), f"f{i}") for i in range(10)]
    results = await asyncio.gather(*[strat.book(engine, r) for r in reqs])
    assert all(r.outcome is Outcome.CREATED for r in results)
    assert sum(r.retries for r in results) > 0


async def test_ssi_detects_write_skew_deterministically(engine):
    """Two SERIALIZABLE transactions both read 'free', both insert, then commit.

    No timing luck involved: we interleave the statements by hand. SSI sees the
    rw-antidependency cycle and aborts the second committer with 40001. Under
    READ COMMITTED the same interleaving would commit both (that's the naive bug)."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.db.sql import sqlstate

    rid = await new_resource(engine)
    s, e = datetime(2036, 1, 1, 10, tzinfo=UTC), datetime(2036, 1, 1, 11, tzinfo=UTC)
    check = text("SELECT count(*) FROM bookings_lab WHERE resource_id=:r AND during && tstzrange(:s,:e) AND status IN ('held','confirmed')")
    ins = text("INSERT INTO bookings_lab (resource_id,user_id,during,idem_key,request_hash) VALUES (:r,:u,tstzrange(:s,:e),:k,'h')")
    c1 = await (await engine.connect()).execution_options(isolation_level="SERIALIZABLE")
    c2 = await (await engine.connect()).execution_options(isolation_level="SERIALIZABLE")
    try:
        await c1.begin()
        await c2.begin()
        assert (await c1.execute(check, {"r": rid, "s": s, "e": e})).scalar() == 0
        assert (await c2.execute(check, {"r": rid, "s": s, "e": e})).scalar() == 0
        await c1.execute(ins, {"r": rid, "u": 1, "s": s, "e": e, "k": "a"})
        await c1.commit()
        with pytest.raises(DBAPIError) as info:
            await c2.execute(ins, {"r": rid, "u": 2, "s": s, "e": e, "k": "b"})
            await c2.commit()
        assert sqlstate(info.value) == "40001"
    finally:
        await c1.close()
        await c2.close()


async def test_read_committed_allows_the_same_interleaving(engine):
    """Control for the test above: identical statements at READ COMMITTED both commit."""
    from sqlalchemy import text

    rid = await new_resource(engine)
    s, e = datetime(2036, 1, 1, 10, tzinfo=UTC), datetime(2036, 1, 1, 11, tzinfo=UTC)
    check = text("SELECT count(*) FROM bookings_lab WHERE resource_id=:r AND during && tstzrange(:s,:e)")
    ins = text("INSERT INTO bookings_lab (resource_id,user_id,during,idem_key,request_hash) VALUES (:r,:u,tstzrange(:s,:e),:k,'h')")
    c1, c2 = await engine.connect(), await engine.connect()
    try:
        await c1.begin()
        await c2.begin()
        assert (await c1.execute(check, {"r": rid, "s": s, "e": e})).scalar() == 0
        assert (await c2.execute(check, {"r": rid, "s": s, "e": e})).scalar() == 0
        await c1.execute(ins, {"r": rid, "u": 1, "s": s, "e": e, "k": "a"})
        await c2.execute(ins, {"r": rid, "u": 2, "s": s, "e": e, "k": "b"})
        await c1.commit()
        await c2.commit()
    finally:
        await c1.close()
        await c2.close()
    async with engine.connect() as conn:
        assert await audit_double_bookings(conn, "bookings_lab", [rid]) == 1


async def test_exclusion_constraint_blocks_then_rejects_concurrent_insert(engine):
    """Internals: the second inserter WAITS on the first transaction, then gets 23P01 on commit."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.db.sql import sqlstate

    rid = await new_resource(engine)
    s, e = datetime(2036, 1, 1, 10, tzinfo=UTC), datetime(2036, 1, 1, 11, tzinfo=UTC)
    ins = text("INSERT INTO bookings (resource_id,user_id,during,idem_key,request_hash) VALUES (:r,:u,tstzrange(:s,:e),:k,'h')")
    c1, c2 = await engine.connect(), await engine.connect()
    try:
        await c1.begin()
        await c1.execute(ins, {"r": rid, "u": 1, "s": s, "e": e, "k": "a"})
        await c2.begin()
        blocked = asyncio.create_task(c2.execute(ins, {"r": rid, "u": 2, "s": s, "e": e, "k": "b"}))
        await asyncio.sleep(0.2)
        assert not blocked.done(), "second inserter must wait on the first transaction's lock"
        await c1.commit()
        with pytest.raises(DBAPIError) as info:
            await blocked
        assert sqlstate(info.value) == "23P01"
    finally:
        await c2.close()
        await c1.close()
