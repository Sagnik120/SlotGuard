"""EXPLAIN (ANALYZE, BUFFERS) evidence: baseline vs optimized, for each index decision (spec 6.3).

Baselines are produced WITHOUT destroying anything:
  * availability: the GiST index belongs to the exclusion constraint, so the baseline
    forces a sequential scan (enable_indexscan/bitmapscan = off) inside the transaction.
  * my bookings:  DDL is transactional in Postgres, so we DROP INDEX inside a transaction,
    measure, and ROLLBACK. The index is back as if nothing happened.

Also times each query --reps times and reports the median latency.

    python -m bench.explain            # writes bench/results/explain.md
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings

OUT = Path(__file__).parent / "results" / "explain.md"

AVAIL = """
SELECT lower(x), upper(x) FROM
 (SELECT tstzrange(:f, :t, '[)') w) win,
 (SELECT range_agg(b.during * tstzrange(:f, :t, '[)')) m FROM bookings b
   WHERE b.resource_id = :r AND b.during && tstzrange(:f, :t, '[)')
     AND (b.status = 'confirmed' OR (b.status = 'held' AND b.expires_at > now()))) busy,
 unnest(tstzmultirange(win.w) - coalesce(busy.m, '{}'::tstzmultirange)) x
"""
MINE = "SELECT id, created_at FROM bookings WHERE user_id = :u ORDER BY created_at DESC, id DESC LIMIT 20"


async def measure(conn, sql: str, params: dict, reps: int) -> tuple[str, float]:
    plan = "\n".join(r[0] for r in (await conn.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + sql), params)).all())
    times = []
    for _ in range(reps):
        t0 = time.perf_counter()
        await conn.execute(text(sql), params)
        times.append((time.perf_counter() - t0) * 1000)
    return plan, statistics.median(times)


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=os.environ.get("SLOTGUARD_DATABASE_URL", Settings().database_url))
    p.add_argument("--reps", type=int, default=30)
    args = p.parse_args()
    engine = create_async_engine(args.db)
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT count(*) FROM bookings"))).scalar()
        rid = (await conn.execute(text("SELECT resource_id FROM bookings GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"))).scalar()
        uid = (await conn.execute(text("SELECT user_id FROM bookings GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"))).scalar()
        lo = (await conn.execute(text("SELECT min(lower(during)) FROM bookings WHERE resource_id = :r"), {"r": rid})).scalar()
    from datetime import timedelta

    params_a = {"r": rid, "f": lo + timedelta(days=10), "t": lo + timedelta(days=17)}
    sections = [f"# EXPLAIN evidence\n\nTable size: **{rows:,} bookings**. Median of {args.reps} executions each (warm cache).\n"]
    summary = []

    async with engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text("SET LOCAL enable_indexscan = off"))
            await conn.execute(text("SET LOCAL enable_bitmapscan = off"))
            base_plan, base_ms = await measure(conn, AVAIL, params_a, max(3, args.reps // 10))
            await conn.rollback()
        opt_plan, opt_ms = await measure(conn, AVAIL, params_a, args.reps)
    summary.append(("Availability, 1 resource, 1 week", "seq scan", "GiST (resource_id, during)", base_ms, opt_ms))
    sections += [
        "## Availability (1 resource, 1-week window)\n\n### Baseline: sequential scan\n```\n" + base_plan + "\n```\n",
        "### Optimized: GiST index from the exclusion constraint\n```\n" + opt_plan + "\n```\n",
    ]

    async with engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text("DROP INDEX bookings_user_recent"))
            base_plan, base_ms = await measure(conn, MINE, {"u": uid}, max(3, args.reps // 10))
            await conn.rollback()  # index restored
        opt_plan, opt_ms = await measure(conn, MINE, {"u": uid}, args.reps)
    summary.append(("My bookings (heaviest user)", "no index", "B-tree (user_id, created_at DESC)", base_ms, opt_ms))
    sections += [
        "## My bookings (keyset page of 20)\n\n### Baseline: no index (dropped inside a rolled-back transaction)\n```\n"
        + base_plan
        + "\n```\n",
        "### Optimized: (user_id, created_at DESC)\n```\n" + opt_plan + "\n```\n",
    ]
    await engine.dispose()

    table = ["| Query | Baseline | Optimized | Baseline median | Optimized median | Speed-up |", "|---|---|---|---|---|---|"]
    for q, b, o, bm, om in summary:
        table.append(f"| {q} | {b} | {o} | {bm:.2f} ms | {om:.2f} ms | {bm / om:.0f}x |")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(sections[0] + "\n" + "\n".join(table) + "\n\n" + "\n".join(sections[1:]))
    print("\n".join(table))
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
