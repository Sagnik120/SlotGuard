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
