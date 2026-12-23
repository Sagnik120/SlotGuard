"""Write cost of the GiST exclusion index (Playbook §2B: write amplification is the trade-off).

Inserts the same N rows into three scratch tables and reports median throughput (--runs):
  plain     no index at all
  btree     B-tree (resource_id, lower(during)): what you'd have without range types
  gist_excl EXCLUDE USING gist (resource_id WITH =, during WITH &&): the SlotGuard guard

    python -m bench.write_amplification --rows 200000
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

OUT = Path(__file__).parent / "results" / "write_amplification.md"
DDL = {
    "plain": "CREATE TABLE wa_plain (resource_id bigint, during tstzrange, status text)",
    "btree": "CREATE TABLE wa_btree (resource_id bigint, during tstzrange, status text); CREATE INDEX ON wa_btree (resource_id, lower(during))",
    "gist_excl": "CREATE TABLE wa_gist_excl (resource_id bigint, during tstzrange, status text, EXCLUDE USING gist (resource_id WITH =, during WITH &&))",
}
LOAD = """
INSERT INTO {t} SELECT g % 1000, tstzrange(timestamptz '2030-01-01' + make_interval(hours => g / 1000),
                                          timestamptz '2030-01-01' + make_interval(hours => g / 1000, mins => 45)), 'confirmed'
FROM generate_series(0, :n - 1) g
"""


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=os.environ.get("SLOTGUARD_DATABASE_URL", Settings().database_url))
    p.add_argument("--rows", type=int, default=200_000)
    p.add_argument("--runs", type=int, default=3)
    args = p.parse_args()
    engine = create_async_engine(args.db)
    results: dict[str, list[float]] = {k: [] for k in DDL}
    for _ in range(args.runs):
        for name, ddl in DDL.items():
            t = f"wa_{name}"
            async with engine.begin() as conn:
                await conn.execute(text(f"DROP TABLE IF EXISTS {t}"))
                for stmt in ddl.split(";"):
                    await conn.execute(text(stmt))
            t0 = time.perf_counter()
            async with engine.begin() as conn:
                await conn.execute(text(LOAD.format(t=t)), {"n": args.rows})
            results[name].append(args.rows / (time.perf_counter() - t0))
            async with engine.begin() as conn:
                await conn.execute(text(f"DROP TABLE {t}"))
    await engine.dispose()
    med = {k: statistics.median(v) for k, v in results.items()}
    lines = [
        f"# Write amplification ({args.rows:,} rows, median of {args.runs} runs)\n",
        "| Table | Insert rows/s | Cost vs plain |",
        "|---|---|---|",
    ]
    for k, v in med.items():
        lines.append(
            f"| {k} | {v:,.0f} | {(1 - v / med['plain']) * 100:.0f}% slower |" if k != "plain" else f"| {k} | {v:,.0f} | baseline |"
        )
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
