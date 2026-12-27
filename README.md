# SlotGuard

**A full-stack booking app for scarce shared spaces (meeting rooms, desks, GPU nodes, lab benches, exam seats), built on a contention-safe reservation engine that measures which concurrency-control strategy wins under which load.**

[![ci](https://github.com/Sagnik120/SlotGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sagnik120/SlotGuard/actions/workflows/ci.yml)
![tests](https://img.shields.io/badge/tests-178%20(60%20unit%20·%2092%20integration%20·%2023%20concurrency%20·%203%20property)-brightgreen)
![coverage](https://img.shields.io/badge/coverage-90%25-brightgreen)
![postgres](https://img.shields.io/badge/PostgreSQL-18-336791)
![python](https://img.shields.io/badge/python-3.12-blue)
![react](https://img.shields.io/badge/React-18%20%2B%20TypeScript-61dafb)

> **The invariant.** No two live bookings for the same resource may overlap, **enforced by PostgreSQL, not by application code.**

**Run it in one command:** [`docker compose up`](#quick-start) → the web app at `http://localhost` (one-click demo accounts), Swagger at `/docs`, Grafana at `:3000` · [What to check](docs/WHAT_TO_CHECK.md) · [Design](DESIGN.md) · [ADRs](docs/adr/) · [Benchmarks](#benchmarks) · [Interview notes](docs/INTERVIEW_PREP.md)

![SlotGuard landing page](docs/images/app-landing.png)

---

## The problem

When course, exam or GPU registration opens at 10:00, 1,000 students hit the same 50 slots within seconds. The usual implementation, `SELECT` "is it free?" then `INSERT`, **double-books under READ COMMITTED**. The usual fix, one global lock, serializes everyone. SlotGuard makes double-booking impossible at the database level, keeps latency low under the burst, and admits people fairly.

It isn't a booking CRUD app. The product is the study: **six correctness strategies behind one interface**, a deterministic **race-reproduction harness** that shows the bug before fixing it, and a **benchmark matrix** across contention levels.

## The bug is real without tricks

1,000 clients release at the same instant and book **one** 1-seat slot through a 20-connection pool. There is no artificial delay; this is plain check-then-insert on a laptop:

| Strategy | Bookings created for a 1-seat slot | Overlapping pairs (SQL audit) |
|---|---|---|
| `naive` (SELECT → INSERT, READ COMMITTED) | **20** | ❌ **190** |
| `pessimistic` · `pessimistic_advisory` · `optimistic` · `constraint` · `serializable` · `temporal_pk` | 1 | ✅ 0 |

Every transaction that was in flight at the same moment double-booked. Twenty is the pool size, so **the connection pool is the ceiling on the damage**. Spread the same load over 50 slots on localhost and the bug disappears (0 overlaps), because sub-millisecond round-trips rarely let the windows line up. That's how this kind of bug passes every load test on a laptop and then fails in production ([full bug-surface table](bench/results/SUMMARY.md)).

```bash
curl -s -XPOST localhost:8000/api/v1/lab/race -H 'content-type: application/json' \
     -d '{"strategy":"naive","contenders":20}'   # {"created":20,"double_bookings":190,"correct":false,...}
```

The demo page at `/` runs this race for every strategy with one click.

## Architecture

```mermaid
flowchart LR
  C[Client / k6] --> N[Nginx<br/>per-IP limit · request id]
  N --> A[FastAPI ×2<br/>async · bounded pool]
  A -->|admission| R[(Redis<br/>token bucket · waiting room ·<br/>hold TTLs · cache · stream)]
  A -->|"strategy = pessimistic | optimistic | constraint | serializable | temporal_pk"| P[(PostgreSQL 18<br/>tstzrange + EXCLUDE USING gist<br/>transactional outbox)]
  W[Worker<br/>hold sweeper · outbox relay ·<br/>idempotent consumer · lock sampler] --> P
  W --> R
  A -. /metrics .-> PR[Prometheus] --> G[Grafana]
```

The core is one interface, six implementations:

```python
class BookingStrategy(ABC):
    async def book(self, engine: AsyncEngine, req: BookingRequest) -> BookingResult: ...
```

| Strategy | Mechanism | Waits on |
|---|---|---|
| `naive` | `SELECT` overlap → `INSERT` (control group) | nobody, **double-books** |
| `pessimistic` | `SELECT … FOR UPDATE` on the resource row (or `pg_advisory_xact_lock`) | every writer of that resource |
| `optimistic` | `UPDATE resources SET version = v+1 WHERE version = v`, retry with full-jitter backoff | nobody, then retries |
| `constraint` | **one `INSERT`**; `EXCLUDE USING gist (resource_id WITH =, during WITH &&) WHERE status IN ('held','confirmed')`; `23P01` → 409 | only truly overlapping inserters |
| `serializable` | naive code at SERIALIZABLE; retry on `40001` | nobody, then aborts |
| `temporal_pk` | PG18 `PRIMARY KEY (resource_id, during WITHOUT OVERLAPS)` | only overlapping inserters |

## Benchmarks

**Environment (fixed for every run):** Apple M5 (10 cores, 16 GB), macOS 27, PostgreSQL 18.7 (Homebrew, `max_connections=300`, default `shared_buffers`), Redis 8, Python 3.12, SQLAlchemy 2 + asyncpg, **pool = 20**, in-process client (no HTTP, so the DB is the variable). **Every cell is the median of 3 runs.** Everything is reproducible with the commands below; [bench/run_matrix.sh](bench/run_matrix.sh) reruns the full sweep on any machine.

### Strategy × contention

4,000 booking requests from 200 concurrent clients. Each books a random 30-minute slot on one of *K* hot resources. Fewer resources means more requests contend for the same one.

![p95 vs contention](docs/images/matrix_p95.svg)

| Hot resources | `pessimistic` p95 · bookings/s | `optimistic` p95 · bookings/s · retries | `constraint` p95 · bookings/s | `serializable` p95 · bookings/s · retries | `temporal_pk` p95 · bookings/s |
|---|---|---|---|---|---|
| **1** | 64 ms · 1,593 | **656 ms · 294 · 13,861** | 188 ms · 1,826 | 185 ms · 1,882 · 1,252 | 113 ms · 2,184 |
| 10 | 142 ms · 4,632 | 286 ms · 1,826 · 4,083 | 140 ms · 4,720 | 255 ms · 2,464 · 2,963 | 80 ms · 6,058 |
| 100 | 149 ms · 5,065 | 173 ms · 3,959 · 405 | 105 ms · 5,426 | 302 ms · 2,173 · 4,126 | 76 ms · 6,948 |
| 1,000 | 103 ms · 5,287 | 121 ms · 4,553 · 44 | 103 ms · 5,433 | 319 ms · 2,114 · 4,231 | 76 ms · 7,108 |

What the data says (the hypothesis was tested, not assumed):
- **Optimistic CAS collapses under contention.** At 1 hot resource it books **6.2× fewer** slots per second than the exclusion constraint (294 vs 1,826/s), with a 3.5× worse p95 and 13,861 retries. At 1,000 resources it's within 16%. The version is per *resource*, so non-overlapping bookings still conflict (false conflicts).
- **SERIALIZABLE pays a flat tax.** It stays at about 2,100 bookings/s at *every* contention level, and still has about 4,200 retries at 1,000 resources. That points to false-positive aborts from page-granularity SIRead predicate locks.
- **The database-arbitrated strategies have no cliff.** `constraint` and `temporal_pk` never retry on conflict; only truly overlapping inserts ever wait. `temporal_pk` is fastest because it is a single statement; `constraint` also runs a lazy hold-expiry `UPDATE` in the same transaction.
- **Pessimistic locking has the best p95 at extreme contention** (it's a fair FIFO queue on one row) but caps throughput at that one queue.
- **Zero double-bookings, zero errors** in all 60 cells (audit query after each run).

### Indexing on 5,000,000 bookings (`EXPLAIN (ANALYZE, BUFFERS)`)

| Query | Baseline | Optimized | Median latency |
|---|---|---|---|
| Free slots for 1 resource × 1 week | parallel seq scan | GiST `(resource_id, during)` from the constraint | **99.7 ms → 0.20 ms** (497×) |
| "My bookings" keyset page | no index | B-tree `(user_id, created_at DESC)` | **57.6 ms → 0.11 ms** (507×) |
| **Trade-off:** bulk insert throughput | 1.28M rows/s (no index) | 115k rows/s with the GiST exclusion | **−91% write throughput** |

Full plans: [bench/results/explain.md](bench/results/explain.md). The baselines are measured non-destructively: the index is dropped *inside a transaction* and rolled back, because DDL is transactional in Postgres.

### Reproduce

```bash
make seed                       # 10k resources × 500 = 5M bookings (~100 s)
make bench-spike bench-matrix   # in-process, 3 runs per cell → bench/results/*.json
make explain                    # EXPLAIN evidence + write amplification
python -m bench.summarize bench/results/*.json   # tables + SVG charts
STRATEGY=naive k6 run bench/k6/spike.js && make audit   # HTTP-level spike, then the audit
```

## Failure modes

| Failure | Behaviour | Proven by |
|---|---|---|
| Two users book the same range at the same instant | exactly one `201`; the other gets `409 SLOT_TAKEN` (`23P01` mapped) | `tests/concurrency` |
| Conflicting inserts deadlock (`40P01`) inside the exclusion check | treated as "lost the race", retried once → clean `409` | DESIGN §8 |
| Client retries after a network timeout | the `Idempotency-Key` replays the original (`200`, `Idempotent-Replayed: true`) | `test_idempotent_replay_returns_original` |
| Same key, different body | `422 IDEMPOTENCY_KEY_REUSED`, never a silent success | `test_idempotency_key_reuse…` |
| Hold expires during confirm | conditional `UPDATE` matches 0 rows → `410 HOLD_EXPIRED`; slot released | `test_confirm_racing_sweeper_has_exactly_one_winner` (30 races) |
| Expired hold not swept yet | lazily expired inside the next booking's transaction | `test_expired_hold_is_lazily_released…` |
| Pool exhausted | `429 TOO_BUSY` + `Retry-After` in < 1 s, never a hung request | `test_pool_exhaustion_sheds_load_fast_with_429` |
| Burst beyond the rate budget | Redis-Lua token bucket → `429` + `Retry-After` | `test_rate_limited_booking…` |
| Redis down | circuit breaker opens; cache bypassed, gates fail open; **correctness unaffected** | `test_redis_down_falls_back_to_db` |
| Notification broker down | outbox row retried with exponential backoff, then dead-lettered | `test_relay_backs_off_then_dead_letters` |
| Event delivered twice | consumer dedupes on `booking_id`; the side effect runs once | `test_consumer_dedupes_redelivery` |
| Multi-resource booking in opposite orders | locks taken in sorted id order → no deadlock; all-or-nothing | `test_opposite_order_batches_never_deadlock` |
| Lock convoy on a hot resource | `lock_timeout = 3s` → `429` instead of an unbounded queue | config |

## What else is inside

- **Idempotent API.** `Idempotency-Key` + `UNIQUE (user_id, idem_key)` + a request fingerprint. If two retries race, the loser replays the winner.
- **Hold → confirm "cart".** The DB is the source of truth; Redis TTL keys serve fast countdowns. The sweeper uses `FOR UPDATE SKIP LOCKED`.
- **Virtual waiting room.** FIFO tickets, an admission watermark advanced atomically in Lua that **doesn't bank idle credit**, and stateless HMAC admission tokens. A test proves the 40 users were admitted in exactly arrival order.
- **Availability search.** Free gaps are computed with multirange algebra: `tstzmultirange(window) - range_agg(booked)`. Redis cache-aside uses **generation-stamped keys**, which closes the cache-aside stale-set race without locks.
- **Capacity > 1, both ways.** Per-seat resources (seat choice) or an atomic counter (`UPDATE … WHERE booked < capacity`).
- **Transactional outbox.** Same-transaction event, relay with backoff and dead letters, Redis Stream, idempotent consumer.
- **Observability.** RED metrics, per-strategy attempt, retry and latency histograms, pool gauges, lock-waiter sampling from `pg_stat_activity`, outbox backlog, a provisioned Grafana dashboard, JSON logs with request IDs.
- **Property-based tests (Hypothesis).** Random concurrent interleavings of book, hold, cancel and confirm never violate the invariant. The Python overlap check is verified against Postgres' `&&`.

## The app

SlotGuard is a full-stack booking product built on that engine: a React + TypeScript SPA served by FastAPI.

| Surface | What you can do |
|---|---|
| **Landing** (`/`) | Live counters, including the double-booking SQL audit; a live race (naive code on the unguarded table vs. the same code behind the constraint); the benchmark matrix |
| **Member app** (`/app`) | Browse 16 rooms, desks, GPU nodes, studios and more; day slot grid; book, hold with a countdown then confirm, weekly recurring series, atomic reschedule, cancel, `.ics` export, notification inbox showing each event's outbox path |
| **Admin console** (`/admin`) | Switch the production strategy live; toggle the rate limiter, waiting room and booking freeze; race lab (lab vs. production arena); live p50/p95/p99 telemetry and backstop catches; conflict center with first-come-first-served repair; holds, outbox, dead letters, spaces editor, users, audit log; demo reset |

**Demo accounts** (one-click buttons on `/login`; the password is `slotguard-demo`):

- `demo@slotguard.dev`: member
- `admin@slotguard.dev`: admin

| | |
|---|---|
| ![live race on the landing page](docs/images/app-landing-race.png) **Landing: the live race.** The same naive code, 25 contenders, one slot: 20 bookings and 190 overlaps without the constraint; 1 booking and 0 overlaps with it | ![member booking page](docs/images/app-member-book.png) **Member: book a space.** Day grid in the site time zone; book, hold for 5 min, or a weekly series. "Under the hood" shows the strategy, retries and idempotency key |
| ![admin strategy switch](docs/images/app-admin-strategies.png) **Admin: strategy & switches.** Make any strategy serve production, live; maintenance mode, waiting room, rate limiter, hold length | ![admin race lab](docs/images/app-admin-race-lab.png) **Admin: race lab.** Every strategy raced on the unguarded lab table; only naive double-books |
| ![conflict center](docs/images/app-admin-conflicts.png) **Admin: conflict center.** Find overlapping pairs with the audit self-join; repair them first-come-first-served in one transaction | ![performance](docs/images/app-admin-performance.png) **Admin: performance.** Live p50/p95/p99 per strategy, backstop catches, routes, pool and outbox, next to the committed benchmark matrix |

More screenshots: [dashboard](docs/images/app-member-dashboard.png) · [spaces](docs/images/app-member-spaces.png) · [my bookings](docs/images/app-member-bookings.png) · [admin overview](docs/images/app-admin-overview.png). A step-by-step tour with expected results is in **[docs/WHAT_TO_CHECK.md](docs/WHAT_TO_CHECK.md)**.

Auth uses scrypt-hashed passwords and HS256 JWTs. `X-User-Id` is accepted only when `SLOTGUARD_ALLOW_USER_HEADER=true` (benchmark mode). Member bookings always land in the `bookings` table, so whichever strategy the admin picks, the exclusion constraint is the final backstop. The race lab writes to `bookings_lab`, which has no constraint, so you can watch naive code double-book.

## Quick start

```bash
docker compose up --build -d      # builds the SPA too; api x2, worker, postgres 18, redis, nginx, prometheus, grafana
open http://localhost             # landing page -> "Try the demo"
open http://localhost/docs        # OpenAPI / Swagger
open http://localhost:3000        # Grafana -> SlotGuard dashboard
```

Without Docker:

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env              # point at your Postgres 16+ (18 for temporal_pk) and Redis
make web                          # npm ci + vite build -> app/static/dist
make migrate run                  # API + SPA on :8000; demo data seeds on startup
make worker                       # in another terminal (or SLOTGUARD_RUN_WORKERS_IN_API=true)
make web-dev                      # optional: hot-reload UI on :5173, proxied to :8000
```

```bash
# API as a member: token from the demo login, then book
TOKEN=$(curl -s -XPOST localhost:8000/api/v1/auth/demo -H 'content-type: application/json' \
  -d '{"role":"member"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -s localhost:8000/api/v1/spaces -H "Authorization: Bearer $TOKEN"
```

## Tests

```bash
make test        # 178 tests: 60 unit · 92 integration · 23 concurrency · 3 property (Hypothesis) · 90% line coverage
make web-test    # frontend: typecheck + 11 Vitest tests
make smoke BASE=http://localhost   # 51 end-to-end checks against a running app (local, Docker or a live URL)
```

The integration, concurrency and property tests run against **real PostgreSQL 18 and Redis**, and the schema is built by the **real Alembic migration**. CI runs every suite on every push ([.github/workflows/ci.yml](.github/workflows/ci.yml)). The race harness is deterministic. Contenders park on an `asyncio.Event` barrier and are released together. `naive` gets a widened check→insert window so its failure never flakes, and correct strategies are tested without one. The isolation tests interleave two transactions' statements by hand, so they never depend on timing.

## Repository layout

```
app/
  strategies/      naive · pessimistic · optimistic · constraint · serializable · temporal_pk
  services/        booking · holds · availability · admission · pools · lab · redis_client
  workers/         outbox relay + consumer, sweeper, lock sampler (runner.py)
  services/        + users · catalog · runtime (live config) · admin · telemetry
  api/v1/          routes (engine) · product.py (auth, spaces, me) · admin.py; deps.py = identity, roles, strategy, admission
  db/              engine (bounded pool), sql helpers (SQLSTATE mapping, audit)
  security.py      scrypt passwords, HS256 JWT · policy.py: hours, max length, slot grid · demo.py: demo data
  static/dist/     built SPA (generated by `make web`, not committed)
web/               React 18 + TypeScript + Vite: pages/ (landing, auth, app/, admin/), components/, lib/
scripts/           smoke_e2e.py: end-to-end check of a running deployment
migrations/        Alembic (btree_gist, EXCLUDE, PG18 temporal PK, outbox, seat pools; 0002 product schema)
tests/             unit · integration · concurrency · property
bench/             race_bench.py · seed.py · explain.py · write_amplification.py · k6/ · audit.sql · results/
deploy/            nginx · prometheus · grafana (provisioned dashboard)
docs/              adr/ · SETUP_GUIDE.md · WHAT_TO_CHECK.md · DIAGRAM_PROMPTS.md · INTERVIEW_PREP.md · images/
```

## Limitations

Accounts are local (no OIDC, password reset or email). The UI polls instead of streaming. `temporal_pk` can't soft-cancel. The waiting room isn't bot-resistant. The numbers above come from one laptop. See [DESIGN.md §11](DESIGN.md#11-known-limitations) and the [scaling plan](DESIGN.md#12-scaling-plan).

## License

MIT
