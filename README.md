# SlotGuard

**A full-stack booking app for scarce shared spaces (meeting rooms, desks, GPU nodes, lab benches), built on a contention-safe reservation engine that benchmarks six concurrency-control strategies on PostgreSQL 18.**

[![ci](https://github.com/Sagnik120/SlotGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sagnik120/SlotGuard/actions/workflows/ci.yml)
![tests](https://img.shields.io/badge/tests-178%20passing-brightgreen)
![coverage](https://img.shields.io/badge/coverage-90%25-brightgreen)
![postgres](https://img.shields.io/badge/PostgreSQL-18-336791)
![python](https://img.shields.io/badge/Python-3.12%20·%20FastAPI-blue)
![react](https://img.shields.io/badge/React-18%20%2B%20TypeScript-61dafb)
![redis](https://img.shields.io/badge/Redis-streams%20·%20Lua-dc382d)

> **The invariant:** no two live bookings for the same resource may overlap, **enforced by PostgreSQL, not by application code.**

**Live demo:** [slotguard-9paq.onrender.com](https://slotguard-9paq.onrender.com) (one-click demo accounts; the first load can take up to a minute while the free server wakes up)

[Quick start](#quick-start) · [Architecture](#architecture) · [Benchmarks](#benchmarks) · [The app](#the-app) · [Design doc](DESIGN.md) · [ADRs](docs/adr/)

![SlotGuard landing page](docs/images/app-landing.png)

---

## Highlights

- **Zero double-bookings, proven.** Across 60 benchmark cells, race tests and Hypothesis property tests, a SQL audit finds 0 overlapping pairs for every correct strategy.
- **Six strategies behind one interface:** pessimistic row lock (plus an advisory-lock variant), optimistic CAS, exclusion constraint, SERIALIZABLE, PG18 temporal primary key, and a naive control group.
- **Measured, not assumed.** Optimistic CAS books **6.2× fewer** slots per second than the exclusion constraint at one hot resource. GiST indexing makes availability queries **497× faster** on 5M rows.
- **Runtime strategy switch.** An admin changes the production strategy live, and every replica picks it up within 2 s. The database constraint stays the backstop.
- **Production patterns:** idempotency keys, hold → confirm with a `SKIP LOCKED` sweeper, a transactional outbox with an idempotent consumer, a Redis-Lua token bucket, a fair virtual waiting room, and a Redis circuit breaker with degraded mode.
- **Full product:** a React + TypeScript member app and admin console, JWT auth, Prometheus + Grafana, Docker Compose, and CI.

## The problem

When registration opens at 10:00, a thousand people hit the same few slots within seconds. The common implementation, `SELECT` "is it free?" then `INSERT`, **double-books under READ COMMITTED**. The common fix, one global lock, serializes everyone.

![race before and after](docs/images/race-before-after.png)

1,000 clients released at the same instant, booking **one** 1-seat slot through a 20-connection pool, with no artificial delay:

| Strategy | Bookings created | Overlapping pairs (SQL audit) |
|---|---|---|
| `naive` (SELECT → INSERT) | **20** | ❌ **190** |
| `pessimistic` · `pessimistic_advisory` · `optimistic` · `constraint` · `serializable` · `temporal_pk` | 1 | ✅ 0 |

Every in-flight transaction double-booked, so **the pool size caps the damage**. Spread over 50 slots on localhost, the bug disappears, which is exactly how it passes laptop load tests and then fails in production ([bug-surface table](bench/results/SUMMARY.md)).

## Architecture

![full-stack architecture](docs/images/fullstack.png)

![reservation engine](docs/images/architecture.png)

The engine is one interface with interchangeable implementations:

```python
class BookingStrategy(ABC):
    async def book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult: ...
```

The default is a single `INSERT` guarded by
`EXCLUDE USING gist (resource_id WITH =, during WITH &&) WHERE status IN ('held','confirmed')`.
`23P01` maps to `409 SLOT_TAKEN`, and only truly overlapping requests ever wait.

## Benchmarks

![strategy comparison](docs/images/strategies.png)

**Setup:** 4,000 booking requests from 200 concurrent clients on *K* hot resources. Apple M5 (10 cores, 16 GB), PostgreSQL 18.7, pool = 20, in-process client. Each cell is the **median of 3 runs**.

![p95 vs contention](docs/images/matrix_p95.svg)

| Hot resources | `pessimistic` p95 · bookings/s | `optimistic` p95 · bookings/s · retries | `constraint` p95 · bookings/s | `serializable` p95 · bookings/s · retries | `temporal_pk` p95 · bookings/s |
|---|---|---|---|---|---|
| **1** | 64 ms · 1,593 | **656 ms · 294 · 13,861** | 188 ms · 1,826 | 185 ms · 1,882 · 1,252 | 113 ms · 2,184 |
| 10 | 142 ms · 4,632 | 286 ms · 1,826 · 4,083 | 140 ms · 4,720 | 255 ms · 2,464 · 2,963 | 80 ms · 6,058 |
| 100 | 149 ms · 5,065 | 173 ms · 3,959 · 405 | 105 ms · 5,426 | 302 ms · 2,173 · 4,126 | 76 ms · 6,948 |
| 1,000 | 103 ms · 5,287 | 121 ms · 4,553 · 44 | 103 ms · 5,433 | 319 ms · 2,114 · 4,231 | 76 ms · 7,108 |

**Findings**
- **Optimistic CAS collapses under contention:** 6.2× lower throughput than the constraint at 1 hot resource, a 3.5× worse p95 and 13,861 retries. At 1,000 resources it's within 16%.
- **SERIALIZABLE pays a flat tax:** about 2,100 bookings/s at every contention level, because of false-positive aborts from predicate locks.
- **Database-arbitrated strategies have no cliff:** `constraint` and `temporal_pk` never retry on conflict.
- **Pessimistic has the best p95 at extreme contention** (a fair FIFO queue on one row) but caps throughput.
- **0 double-bookings and 0 errors in all 60 cells.**

**Indexing on 5,000,000 bookings** (`EXPLAIN (ANALYZE, BUFFERS)`, [full plans](bench/results/explain.md)):

| Query | Before | After |
|---|---|---|
| Free slots, 1 resource × 1 week | parallel seq scan, 99.7 ms | GiST `(resource_id, during)`, **0.20 ms (497×)** |
| "My bookings" keyset page | no index, 57.6 ms | B-tree `(user_id, created_at DESC)`, **0.11 ms (507×)** |
| Bulk insert (the trade-off) | 1.28M rows/s | 115k rows/s with the GiST exclusion (**−91%**) |

Reproduce: `make seed bench-spike bench-matrix explain` ([bench/run_matrix.sh](bench/run_matrix.sh) reruns the full sweep).

## Correctness under failure

![defence in depth](docs/images/defence-in-depth.png)

| Failure | Behaviour |
|---|---|
| Two users book the same range at the same instant | exactly one `201`; the other gets `409 SLOT_TAKEN` |
| Client retries after a timeout | the `Idempotency-Key` replays the original response; the same key with a different body gets `422` |
| Hold expires during confirm | conditional `UPDATE` matches 0 rows → `410 HOLD_EXPIRED` |
| Conflicting inserts deadlock (`40P01`) | treated as a lost race, retried once → clean `409` |
| Pool exhausted / burst over budget | `429` + `Retry-After` in < 1 s, never a hung request |
| Redis down | circuit breaker opens; caches skipped, gates fail open; **correctness unaffected** |
| Event broker down / event delivered twice | outbox retries with backoff, then dead-letters; the consumer dedupes |
| Multi-resource booking in opposite orders | locks taken in sorted order → no deadlock, all-or-nothing |

![hold lifecycle](docs/images/hold-lifecycle.png)

![transactional outbox](docs/images/outbox.png)

Also inside: availability search with multirange algebra (`tstzmultirange(window) - range_agg(booked)`) and generation-stamped cache keys; capacity > 1 via per-seat rows or an atomic counter; a FIFO waiting room with HMAC admission tokens; and RED metrics, lock-waiter sampling and a provisioned Grafana dashboard.

## The app

![one booking, end to end](docs/images/product-flow.png)

| Surface | What you can do |
|---|---|
| **Landing** (`/`) | Live counters, a live race (naive code vs. the same code behind the constraint), the benchmark matrix |
| **Member** (`/app`) | Browse 16 spaces; day slot grid; book, hold then confirm, weekly series, atomic reschedule, cancel, `.ics` export, notification inbox |
| **Admin** (`/admin`) | Switch the production strategy live; rate limiter, waiting room and maintenance toggles; race lab; live p50/p95/p99 telemetry; conflict center with first-come-first-served repair; holds, outbox, spaces, users, audit log |

**Demo accounts** (one-click on `/login`, password `slotguard-demo`): `demo@slotguard.dev` (member) · `admin@slotguard.dev` (admin)

| | |
|---|---|
| ![live race](docs/images/app-landing-race.png) **Live race:** 25 contenders, one slot. 20 bookings and 190 overlaps without the constraint; 1 and 0 with it | ![booking](docs/images/app-member-book.png) **Book a space:** a simple day grid. Book, hold for 5 minutes, or repeat weekly; a slot taken a moment earlier is refused cleanly |
| ![strategy switch](docs/images/app-admin-strategies.png) **Strategy & switches:** any strategy can serve production, live | ![race lab](docs/images/app-admin-race-lab.png) **Race lab:** every strategy raced on the unguarded lab table |
| ![conflict center](docs/images/app-admin-conflicts.png) **Conflict center:** find overlapping pairs and repair them in one transaction | ![performance](docs/images/app-admin-performance.png) **Performance:** live latency per strategy, backstop catches, pool and outbox |

## Quick start

```bash
docker compose up --build -d   # 2 API replicas, worker, PostgreSQL 18, Redis, Nginx, Prometheus, Grafana
open http://localhost          # the app (one-click demo accounts)
open http://localhost/docs     # OpenAPI / Swagger
open http://localhost:3000     # Grafana → SlotGuard dashboard
```

<details>
<summary>Without Docker</summary>

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env           # point at PostgreSQL 16+ (18 for temporal_pk) and Redis
make web                       # build the React app
make migrate run               # API + app on :8000; demo data seeds on startup
make worker                    # in another terminal (or SLOTGUARD_RUN_WORKERS_IN_API=true)
```
</details>

**Deployment:** the same image runs on **Render** with **Neon** serverless PostgreSQL and **Upstash** Redis over TLS. Redis is never required for correctness: if it becomes unavailable, the app switches to degraded mode and keeps booking safely.

## Tests

```bash
make test       # 178 tests: 60 unit · 92 integration · 23 concurrency · 3 property · 90% coverage
make web-test   # typecheck + 11 Vitest tests
make smoke BASE=http://localhost   # 51 end-to-end checks against a running deployment
```

Integration, concurrency and property tests run against **real PostgreSQL 18 and Redis**, with the schema built by the real Alembic migrations. Races are deterministic: contenders wait on an `asyncio.Event` barrier and are released together, and the isolation tests interleave statements by hand. CI runs everything on every push. Latest results: [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Tech stack

**Backend:** Python 3.12, FastAPI, SQLAlchemy 2 + asyncpg, Alembic, PostgreSQL 18 (`tstzrange`, GiST exclusion, temporal PK), Redis (Lua, Streams) · **Frontend:** React 18, TypeScript, Vite, React Router · **Ops:** Docker Compose, Nginx, Prometheus, Grafana, GitHub Actions, k6 · **Testing:** pytest, Hypothesis, Vitest

## Repository layout

```
app/          FastAPI app: strategies/, services/, workers/, api/v1/, db/
web/          React + TypeScript single-page app
migrations/   Alembic: btree_gist, exclusion constraint, temporal PK, outbox, product schema
tests/        unit · integration · concurrency · property
bench/        race and matrix benchmarks, seed, EXPLAIN, k6, audit.sql, results/
deploy/       Nginx, Prometheus, Grafana
docs/         ADRs, diagrams and screenshots
```

## Author

**Sagnik Chandra** · [GitHub @Sagnik120](https://github.com/Sagnik120)

Licensed under the [MIT License](LICENSE).
