# Verification

How SlotGuard is verified, and the results of the latest full run (PostgreSQL 18, Redis, Python 3.12, Node 20).

| Check | Command | Result |
|---|---|---|
| Lint and format | `make lint` | clean |
| Backend tests | `make test` | **178 passed**: 60 unit, 92 integration, 23 concurrency, 3 property (Hypothesis); 90% line coverage |
| Frontend | `make web-test` / `make web` | `tsc` clean, 11 Vitest tests passed, production build OK |
| Docker stack | `docker compose up --build -d` | 8 services up; both API replicas, Postgres and Redis healthy; Prometheus 2/2 targets up; Grafana healthy |
| End-to-end, through Nginx | `make smoke BASE=http://localhost` | 51 passed, 0 failed |
| End-to-end, single process | `make smoke BASE=http://localhost:8000` | 51 passed, 0 failed |
| HTTP spike (k6) | 50 VUs, 1 slot, `naive` and `constraint` | 1 created, 49 conflicts, 0 errors each |

## What the tests cover

- **Concurrency.** Barrier-synchronised races for every strategy (contenders are released together on an `asyncio.Event`), confirm-vs-sweeper races, multi-resource batches in opposite lock orders, and pool exhaustion.
- **Isolation levels.** Hand-interleaved transactions prove that READ COMMITTED allows the double-booking and that SERIALIZABLE detects it with `40001`, without depending on timing.
- **Properties.** Random interleavings of book, hold, cancel and confirm never violate the invariant; the Python overlap check matches Postgres' `&&`.
- **Product.** Auth and roles, policy checks, reschedule, weekly series, the runtime strategy switch and its audit log, the conflict center, the outbox and notifications.
- **Failure handling.** Redis down (circuit breaker, degraded mode), broker failures (backoff and dead letters), duplicate delivery, idempotent replays and key reuse.

## Hardening found by testing under load

- **Exclusion-check lock cycles.** Under 200 concurrent overlapping requests, `constraint` and `temporal_pk` could lose repeated `40P01`/`55P03` races. Both now make 3 attempts with a short `lock_timeout`, then serialize stragglers per resource with `pg_advisory_xact_lock`. The constraint still decides correctness. See [DESIGN.md](../DESIGN.md#addendum-deadlocklock-timeout-fallback-under-heavy-contention).
- **Concurrent migrations.** Two API replicas running `alembic upgrade head` at once are serialized by a Postgres advisory lock in `migrations/env.py`.
- **Interactive audits on large tables.** Landing-page and admin audits scan member spaces plus the 200 most recent race resources, so they answer in milliseconds on a 5M-row table. `make audit` remains the full-table proof.
