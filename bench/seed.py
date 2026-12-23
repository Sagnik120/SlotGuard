"""Seed a realistic dataset so index decisions are real (Playbook pitfall: tiny tables lie).

Default: 10,000 resources x 500 bookings = 5,000,000 historical bookings in `bookings`
(the constraint-guarded table). Generated server-side with generate_series, so 5M rows
take minutes, not hours.

Distribution:
  * each resource gets back-to-back 90-minute windows; a booking starts 0-29 min into
    its window and lasts 30-59 min, so bookings on one resource never overlap
    (the exclusion constraint must accept the seed) but gaps are irregular
  * windows only fall in 08:00-20:00 UTC "busy hours", 8 per day, so nights are free
  * status: 88% confirmed, 9% cancelled, 3% expired
  * user_id: Zipf-ish skew (a few heavy users), created_at <= start

    python -m bench.seed --resources 10000 --per-resource 500
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings

SEED_SQL = """
INSERT INTO bookings (resource_id, user_id, during, status, idem_key, request_hash, created_at)
SELECT r.id,
       1 + floor(power(random(), 3) * 200000)::bigint                         AS user_id,
       tstzrange(w.start + make_interval(mins => floor(random() * 30)::int),
                 w.start + make_interval(mins => 30 + floor(random() * 30)::int), '[)'),
       CASE WHEN random() < 0.88 THEN 'confirmed'
            WHEN random() < 0.75 THEN 'cancelled' ELSE 'expired' END,
       'seed-' || r.id || '-' || k,
       'seed',
       w.start - make_interval(days => floor(random() * 30)::int)
FROM resources r
CROSS JOIN LATERAL generate_series(0, :per - 1) AS k
CROSS JOIN LATERAL (
  SELECT timestamptz '2024-01-01 08:00+00'
         + make_interval(days => (k / 8)::int)              -- 8 windows per busy day
         + make_interval(mins => ((k % 8) * 90)::int)        -- 08:00 .. 20:00
         AS start
) w
WHERE r.id BETWEEN :lo AND :hi
"""


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=os.environ.get("SLOTGUARD_DATABASE_URL", Settings().database_url))
    p.add_argument("--resources", type=int, default=10_000)
    p.add_argument("--per-resource", type=int, default=500)
    p.add_argument("--batch", type=int, default=500, help="resources per transaction")
    args = p.parse_args()

    engine = create_async_engine(args.db)
    t0 = time.perf_counter()
    async with engine.begin() as conn:
        first = (
            (
                await conn.execute(
                    text(
                        "INSERT INTO resources (kind, name, internal) SELECT (ARRAY['gpu','exam_seat','lab_bench'])[1 + g % 3], 'seed-' || g, true "
                        "FROM generate_series(1, :n) g RETURNING id"
                    ),
                    {"n": args.resources},
                )
            )
            .scalars()
            .all()
        )
    lo, hi = min(first), max(first)
    total = args.resources * args.per_resource
    done = 0
    for start in range(lo, hi + 1, args.batch):
        end = min(hi, start + args.batch - 1)
        async with engine.begin() as conn:
            await conn.execute(text("SET LOCAL synchronous_commit = off"))
            await conn.execute(text(SEED_SQL), {"per": args.per_resource, "lo": start, "hi": end})
        done += (end - start + 1) * args.per_resource
        rate = done / (time.perf_counter() - t0)
        print(f"\r{done:>10,}/{total:,} bookings  ({rate:,.0f} rows/s)", end="", flush=True)
    raw = create_async_engine(args.db, isolation_level="AUTOCOMMIT")
    async with raw.connect() as conn:
        await conn.execute(text("VACUUM (ANALYZE) bookings"))
        await conn.execute(text("VACUUM (ANALYZE) resources"))
        size = (await conn.execute(text("SELECT pg_size_pretty(pg_total_relation_size('bookings'))"))).scalar()
    await raw.dispose()
    await engine.dispose()
    print(f"\nseeded {total:,} bookings over {args.resources:,} resources in {time.perf_counter() - t0:.1f}s; bookings = {size}")


if __name__ == "__main__":
    asyncio.run(main())
