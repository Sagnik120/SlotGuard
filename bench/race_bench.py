"""Strategy x contention matrix, measured in-process (no HTTP), so the database is the variable.

Two workloads:

  spike   (spec 6.1)  C clients released at t=0 on S slots; every request targets one of
                      S *identical* hot slots. Measures double-bookings with NO artificial
                      race window: this is the real-world naive failure rate.

  matrix  (spec 6.2)  N requests from C concurrent clients spread over K hot resources.
                      Each request books a random 30-minute slot on one of the K resources,
                      so most requests do NOT overlap but DO contend for the same resource.
                      That separates the strategies:
                        pessimistic  -> serializes every booking of a resource
                        optimistic   -> per-resource version => false conflicts => retries
                        constraint   -> only truly overlapping inserts ever wait

Every cell is run --runs times (default 3) and the MEDIAN is reported (Playbook §3.8).

    python -m bench.race_bench spike  --clients 1000 --slots 50
    python -m bench.race_bench matrix --hot 1 10 100 1000 --requests 4000 --clients 200
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings
from app.db.sql import audit_double_bookings
from app.domain import BookingRequest, Outcome, TimeRange
from app.errors import AppError
from app.strategies.registry import build_strategies

RESULTS = Path(__file__).parent / "results"
BASE = datetime(2040, 1, 1, tzinfo=UTC)


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, round(p / 100 * (len(s) - 1))))
    return s[k]


async def make_resources(engine: AsyncEngine, n: int) -> list[int]:
    async with engine.begin() as conn:
        rows = await conn.execute(
            text(
                "INSERT INTO resources (kind, name, internal) SELECT 'gpu', 'bench-' || g, true FROM generate_series(1, :n) g RETURNING id"
            ),
            {"n": n},
        )
        return [r[0] for r in rows]


async def bug_surface(args) -> dict:
    """How often does naive double-book, as a function of hotness and app<->DB latency?"""
    engine = create_async_engine(args.db, pool_size=args.pool, max_overflow=0, pool_timeout=60)
    out = {"workload": "bug_surface", "env": env_info(args.db, args.pool), "clients": args.clients, "rows": []}
    from app.strategies.naive import NaiveStrategy

    for window in (0, 1, 5):
        for slots in (1, 5, 50):
            runs = []
            for _ in range(args.runs):
                rids = await make_resources(engine, slots)
                slot = TimeRange(BASE, BASE + timedelta(hours=1))
                tag = uuid.uuid4().hex[:6]
                reqs = [BookingRequest(i + 1, rids[i % slots], slot, f"b{tag}-{i}") for i in range(args.clients)]
                runs.append(await run_cell(engine, NaiveStrategy(window), reqs, clients=args.clients))
            cell = median_cell(runs)
            row = {"rtt_ms": window, "slots": slots, "created": cell["created"], "double_bookings": cell["double_bookings"]}
            out["rows"].append(row)
            print(f"rtt={window}ms slots={slots:<3} created={cell['created']:<5} overlapping_pairs={cell['double_bookings']}")
    await engine.dispose()
    return out


async def run_cell(engine, strategy, requests: list[BookingRequest], clients: int) -> dict:
    queue: asyncio.Queue[BookingRequest] = asyncio.Queue()
    for r in requests:
        queue.put_nowait(r)
    lat: list[float] = []
    outcomes: dict[str, int] = {}
    retries = 0
    go = asyncio.Event()

    async def worker():
        nonlocal retries
        await go.wait()
        while True:
            try:
                req = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            t0 = time.perf_counter()
            try:
                res = await strategy.book(engine, req)
                key = res.outcome.value
                retries += res.retries
            except AppError as exc:
                key = exc.code
            except Exception as exc:  # noqa: BLE001 - count, don't crash the benchmark
                key = type(exc).__name__
            lat.append((time.perf_counter() - t0) * 1000)
            outcomes[key] = outcomes.get(key, 0) + 1

    tasks = [asyncio.create_task(worker()) for _ in range(clients)]
    await asyncio.sleep(0)
    t0 = time.perf_counter()
    go.set()
    await asyncio.gather(*tasks)
    wall = time.perf_counter() - t0
    rids = sorted({r.resource_id for r in requests})
    async with engine.connect() as conn:
        doubles = await audit_double_bookings(conn, strategy.table, rids)
    created = outcomes.get(Outcome.CREATED.value, 0)
    return {
        "requests": len(requests),
        "created": created,
        "conflicts": outcomes.get(Outcome.CONFLICT.value, 0),
        "errors": len(requests) - created - outcomes.get(Outcome.CONFLICT.value, 0),
        "outcomes": outcomes,
        "retries": retries,
        "double_bookings": doubles,
        "wall_s": round(wall, 3),
        "rps": round(len(requests) / wall, 1),
        "goodput_rps": round(created / wall, 1),
        "p50_ms": round(pct(lat, 50), 2),
        "p95_ms": round(pct(lat, 95), 2),
        "p99_ms": round(pct(lat, 99), 2),
    }


def median_cell(runs: list[dict]) -> dict:
    out = dict(runs[0])
    for k in ("created", "conflicts", "errors", "retries", "double_bookings", "wall_s", "rps", "goodput_rps", "p50_ms", "p95_ms", "p99_ms"):
        out[k] = statistics.median(r[k] for r in runs)
    out["runs"] = runs
    return out


def env_info(engine_url: str, pool: int) -> dict:
    return {
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "host": platform.platform(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "db": engine_url.split("@")[-1],
        "pool_size": pool,
    }


async def spike(args) -> dict:
    settings = Settings(optimistic_max_retries=20, serializable_max_retries=20, naive_race_window_ms=args.naive_window_ms)
    engine = create_async_engine(args.db, pool_size=args.pool, max_overflow=0, pool_timeout=60)
    strategies = build_strategies(settings)
    out = {
        "workload": "spike",
        "env": env_info(args.db, args.pool),
        "clients": args.clients,
        "slots": args.slots,
        "naive_window_ms": args.naive_window_ms,
        "cells": {},
    }
    async with engine.connect() as conn:
        out["env"]["server_version"] = (await conn.execute(text("SHOW server_version"))).scalar()
    for name in args.strategies or strategies:
        runs = []
        for _ in range(args.runs):
            rids = await make_resources(engine, args.slots)
            slot = TimeRange(BASE, BASE + timedelta(hours=1))
            tag = uuid.uuid4().hex[:6]
            reqs = [BookingRequest(i + 1, rids[i % args.slots], slot, f"s{tag}-{i}") for i in range(args.clients)]
            runs.append(await run_cell(engine, strategies[name], reqs, clients=args.clients))
        out["cells"][name] = median_cell(runs)
        c = out["cells"][name]
        print(
            f"{name:22s} created={c['created']:>5} conflicts={c['conflicts']:>5} doubles={c['double_bookings']:>5} p95={c['p95_ms']:>8}ms"
        )
    await engine.dispose()
    return out


async def matrix(args) -> dict:
    settings = Settings(optimistic_max_retries=args.max_retries, serializable_max_retries=args.max_retries)
    engine = create_async_engine(args.db, pool_size=args.pool, max_overflow=0, pool_timeout=60)
    strategies = build_strategies(settings)
    names = args.strategies or ["pessimistic", "optimistic", "constraint", "serializable", "temporal_pk"]
    out = {
        "workload": "matrix",
        "env": env_info(args.db, args.pool),
        "clients": args.clients,
        "requests": args.requests,
        "slots_per_resource": args.slots_per_resource,
        "cells": {},
    }
    async with engine.connect() as conn:
        out["env"]["server_version"] = (await conn.execute(text("SHOW server_version"))).scalar()
    for hot in args.hot:
        for name in names:
            runs = []
            for run in range(args.runs):
                rids = await make_resources(engine, hot)
                rng = random.Random(1000 * hot + run)
                tag = uuid.uuid4().hex[:6]
                reqs = []
                for i in range(args.requests):
                    s = BASE + timedelta(minutes=30 * rng.randrange(args.slots_per_resource))
                    reqs.append(BookingRequest(i + 1, rng.choice(rids), TimeRange(s, s + timedelta(minutes=30)), f"m{tag}-{i}"))
                runs.append(await run_cell(engine, strategies[name], reqs, clients=args.clients))
            cell = median_cell(runs)
            out["cells"][f"{hot}:{name}"] = cell | {"hot": hot, "strategy": name}
            print(
                f"hot={hot:<5} {name:14s} p50={cell['p50_ms']:>7}ms p95={cell['p95_ms']:>7}ms p99={cell['p99_ms']:>8}ms "
                f"rps={cell['rps']:>7} goodput={cell['goodput_rps']:>7} retries={cell['retries']:>6} errors={cell['errors']:>4} doubles={cell['double_bookings']}"
            )
    await engine.dispose()
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("workload", choices=["spike", "matrix", "bug_surface"])
    p.add_argument("--db", default=os.environ.get("SLOTGUARD_DATABASE_URL", Settings().database_url))
    p.add_argument("--pool", type=int, default=20)
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--clients", type=int, default=200)
    p.add_argument("--strategies", nargs="*")
    p.add_argument("--slots", type=int, default=50, help="spike: number of hot slots")
    p.add_argument("--hot", type=int, nargs="*", default=[1, 10, 100, 1000], help="matrix: hot resources")
    p.add_argument("--requests", type=int, default=4000)
    p.add_argument("--slots-per-resource", type=int, default=2000)
    p.add_argument("--max-retries", type=int, default=8)
    p.add_argument(
        "--naive-window-ms",
        type=int,
        default=0,
        help="spike: simulated app<->DB round-trip between naive's SELECT and INSERT (0 = localhost reality)",
    )
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    runner = {"spike": spike, "matrix": matrix, "bug_surface": bug_surface}[args.workload]
    result = asyncio.run(runner(args))
    RESULTS.mkdir(exist_ok=True)
    path = args.out or RESULTS / f"{args.workload}_{datetime.now(UTC):%Y%m%dT%H%M%S}.json"
    path.write_text(json.dumps(result, indent=2, default=str))
    print(f"\nwrote {path}")


if __name__ == "__main__":
    main()
