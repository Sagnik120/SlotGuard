# Phase B results (local Docker run)

Run on a MacBook Air (Apple silicon), Docker Desktop, PostgreSQL 18 + Redis from `docker-compose.yml`, Python 3.12.

## Test suite

| Run | Result |
|---|---|
| First run (before fix) | 119 passed, 1 failed: `test_many_users_many_overlapping_slots[constraint]` -> `TooBusy: lock-wait retries exhausted` |
| After fix, full suite x3 | 120 passed (11.9 s, 15.6 s, 11.1 s) |
| After fix, race harness x15 | 23 passed every time |
| `ruff check` / `ruff format --check` | clean |

## What the failure was
Overlapping inserts into the exclusion-constraint table can form a lock-wait cycle; Postgres resolves it by aborting one transaction (40P01) after `deadlock_timeout` (1 s). With 200 concurrent requests the old limit of 5 retries could be exhausted. Raising retries alone was not enough (slow, still flaky), and a short `lock_timeout` alone also timed out on legitimate waits. `temporal_pk` had the same latent flake.

## Fix
`app/strategies/constraint.py` and `app/strategies/temporal.py`: 3 optimistic attempts with a short `lock_timeout`, then a fallback that takes `pg_advisory_xact_lock(resource_id)` and retries. See DESIGN.md addendum.

## Repo hygiene
Pasting a shell comment (`# skip if the .venv folder already exists`) into zsh created 7 junk virtualenvs (`#`, `skip`, `if`, `the`, `folder`, `already`, `exists`), which caused the 3k+ files in `git status`. They were deleted and the pasted-comment line was removed from the setup guide. `.gitignore` now also ignores `*.egg-info/`, any `.venv*/`, `venv/`, and editor/cache folders.

## Update (second pass)
- Root cause of the 10,000-file `git status`: the React app in `web/` has a 149 MB `web/node_modules/` (about 10,400 files). `.gitignore` now ignores `node_modules/` anywhere, `dist/`, `app/static/dist/`, `*.tsbuildinfo`, logs and `.env.*`. Committable files: about 170.
- `.dockerignore` now excludes `node_modules` (the Docker build would otherwise copy macOS binaries into the Linux build) and no longer excludes `bench/results` (the Dockerfile copies it, so the build failed).
- Fixed a startup race: two API replicas ran `alembic upgrade head` simultaneously (`column "description" ... already exists`). `migrations/env.py` now holds a Postgres advisory lock; 4 concurrent migrations on a fresh DB all succeed.
- Results: 177 backend tests passed (60 unit, 91 integration, 23 concurrency, 3 property), 90% coverage, ruff clean, 11 frontend tests + `tsc` passed, Docker stack healthy (`/readyz` db+redis true).

## Phase C: full-stack app verification (25 Dec 2026, this Mac)

| Check | Result |
|---|---|
| `make lint` | clean |
| `make test` | 178 passed (60 unit, 92 integration, 23 concurrency, 3 property), 90% coverage |
| `make web-test` / `make web` | `tsc` clean, 11 passed / built |
| `docker compose up --build -d` | 8 services up; api x2, postgres and redis healthy; Prometheus 2/2 targets up; Grafana healthy |
| `make smoke BASE=http://localhost` (Docker via Nginx) | 51 passed, 0 failed |
| `make smoke BASE=http://localhost:8010` (single process) | 51 passed, 0 failed |
| k6 spike, 50 VUs, 1 slot, naive and constraint | 1 created, 49 conflicts, 0 errors each |
| Headless-browser tour of every page | no JavaScript errors; screenshots saved to `docs/images/app-*.png` |

Bugs found and fixed while running the app against a database that already held 5M benchmark rows:
- `/public/stats` and the admin conflict center hit the 5 s statement timeout (a full self-join audit is one GiST probe per row). Interactive audits are now scoped to member spaces plus the 200 most recent race resources; `make audit` stays the full check. Regression test: `test_interactive_audit_is_scoped_but_bench_audit_is_not`.
- Benchmark resources from before migration 0002 appeared as bookable spaces and stopped demo seeding. Migration 0002 marks them internal; `POST /resources` now always creates internal resources.
- The member summary counted old benchmark bookings for user 1. Member views now exclude internal resources.
- The in-process stream consumer blocked for 1 s on a 250 ms socket timeout, logging an error every second. The block time is now derived from the socket timeout.
- `.badge.brand` inherited the logo's 17 px font. Fixed in CSS.
