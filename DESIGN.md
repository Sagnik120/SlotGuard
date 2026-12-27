# SlotGuard: Design

> Companion to the [README](README.md). This document explains *why* SlotGuard is built the way it is, which alternatives were rejected, and where it breaks.

## Contents
1. [Goals and non-goals](#1-goals-and-non-goals)
2. [The invariant](#2-the-invariant)
3. [Components](#3-components)
4. [Data model](#4-data-model)
5. [Isolation-level analysis: why check-then-insert fails](#5-isolation-level-analysis-why-check-then-insert-fails)
6. [The strategies](#6-the-strategies)
7. [Holds, reconciliation and the outbox](#7-holds-reconciliation-and-the-outbox)
8. [Things I only learned by measuring](#8-things-i-only-learned-by-measuring)
9. [Traffic protection](#9-traffic-protection)
10. [Caching](#10-caching)
11. [Known limitations](#11-known-limitations)
12. [Scaling plan](#12-scaling-plan)
13. [The product layer: app, auth, runtime control](#13-the-product-layer-app-auth-runtime-control)

---

## 1. Goals and non-goals

**Goals**
- Make double-booking *impossible*, not unlikely, and prove it under concurrency in CI.
- Compare six concurrency-control strategies **on the same workload, through the same interface**, and publish the numbers.
- Stay fast and *fair* during a registration-opening burst (1,000 clients hitting 50 slots at once).
- Exercise production patterns end to end: idempotency keys, backpressure, a transactional outbox, observability.
- Ship it as a usable product: members book real spaces through a web app, and admins operate the engine (switch strategies, repair conflicts, watch latency) without a deploy. See §13.

**Non-goals**
- Federated identity. Accounts are local (scrypt + HS256 JWT); an OIDC provider would sit in front in a real company.
- Payments, billing, multi-tenant organisations, email/SMS delivery (the outbox consumer is the hook for it).
- Arbitrary recurrence rules. Only weekly series of up to 10 weeks, booked all-or-nothing.

## 2. The invariant

> **No two live (`held` or `confirmed`) bookings for the same resource may have overlapping time ranges.**

Time ranges are half-open `[start, end)`, so back-to-back slots (10:00–11:00 and 11:00–12:00) do not overlap. Python's `TimeRange.overlaps` implements exactly Postgres' `&&` operator, and a Hypothesis test checks the two against each other on random inputs.

The invariant is checked after every concurrency test and benchmark with the **audit query** ([bench/audit.sql](bench/audit.sql)): a self-join counting overlapping live pairs. A correct strategy scores 0.

## 3. Components

```mermaid
flowchart LR
  C[Client / k6] --> N[Nginx<br/>per-IP limit, request id]
  N --> A1[FastAPI replica 1]
  N --> A2[FastAPI replica 2]
  subgraph API["FastAPI (async)"]
    G[Admission gate<br/>waiting-room token + Redis token bucket]
    B[Booking service<br/>idempotency + strategy dispatch]
    Q[Availability service<br/>multirange algebra + cache-aside]
  end
  A1 --- API
  G --> R[(Redis<br/>buckets, queue, hold TTLs,<br/>cache, stream)]
  B --> P[(PostgreSQL 18<br/>EXCLUDE USING gist<br/>outbox)]
  Q --> P
  Q --> R
  W[Worker process<br/>sweeper · outbox relay ·<br/>consumer · lock sampler] --> P
  W --> R
  PR[Prometheus] --> A1 & A2
  GF[Grafana] --> PR
```

| Component | Responsibility | Source |
|---|---|---|
| Strategy registry | Six interchangeable `BookingStrategy` implementations | [app/strategies/](app/strategies/) |
| Booking service | Idempotency, replay, conflict re-check, cache invalidation, multi-resource batches | [app/services/booking.py](app/services/booking.py) |
| Hold service + sweeper | Hold → confirm, lazy and background expiry | [app/services/holds.py](app/services/holds.py) |
| Availability service | Free gaps via `tstzmultirange - range_agg(...)`, generation-stamped cache | [app/services/availability.py](app/services/availability.py) |
| Admission | Redis-Lua token bucket, FIFO waiting room, HMAC admission tokens | [app/services/admission.py](app/services/admission.py) |
| Redis gateway | Short timeouts + circuit breaker; Redis failures degrade, never break | [app/services/redis_client.py](app/services/redis_client.py) |
| Outbox relay + consumer | At-least-once delivery, exponential backoff, dead letters, idempotent effect | [app/workers/outbox.py](app/workers/outbox.py) |
| Race lab | Barrier-synchronised contention harness used by tests, benchmarks and the demo | [app/services/lab.py](app/services/lab.py) |

## 4. Data model

```mermaid
erDiagram
  resources ||--o{ bookings : "guarded by EXCLUDE"
  resources ||--o{ bookings_lab : "no constraint"
  resources ||--o{ bookings_temporal : "PK WITHOUT OVERLAPS"
  bookings ||--o| outbox : "same transaction"
  outbox ||--o| notifications : "dedupe on booking_id"
  seat_pools ||--o{ seat_claims : "counter"
  resources { bigint id PK; text kind; int capacity; bigint version }
  bookings { bigint id PK; bigint resource_id FK; bigint user_id; tstzrange during; text status; text idem_key; text request_hash; timestamptz expires_at }
  outbox { bigint id PK; text topic; jsonb payload; int attempts; timestamptz next_attempt_at; timestamptz published_at; timestamptz dead_at }
```

**Why three booking tables?** The production table `bookings` carries the exclusion constraint. If the lock-based strategies also wrote there, the constraint would silently rescue a broken lock implementation and the experiment would prove nothing. So `naive`, `pessimistic`, `optimistic` and `serializable` write to `bookings_lab`, which has the same shape but **no constraint**: each strategy's correctness is its own. `bookings_temporal` exists for the PG18 comparison.

**Indexes** (each justified with `EXPLAIN (ANALYZE, BUFFERS)` in [bench/results/explain.md](bench/results/explain.md)):

| Index | Serves | Measured |
|---|---|---|
| GiST `(resource_id, during)` (created by `no_overlap`) | overlap checks, availability | 99.7 ms → 0.20 ms on 5M rows |
| B-tree `(user_id, created_at DESC)` | "my bookings" keyset pages | 57.6 ms → 0.11 ms |
| Partial `(expires_at) WHERE status = 'held'` | sweeper: tiny index, only live holds | — |
| Partial `(next_attempt_at, id) WHERE published_at IS NULL AND dead_at IS NULL` | outbox relay polling | — |

**Capacity > 1.** Two models, both implemented:
- *Per-seat resources* (an exam hall = 40 `exam_seat` resources): seat choice, and the exclusion constraint still applies.
- *Counter* (`seat_pools`): `UPDATE … SET booked = booked + 1 WHERE booked < capacity`, plus a `CHECK (booked BETWEEN 0 AND capacity)` as a second line of defence. A single row and no GiST probe, so it's faster, but seats are anonymous. The test fires 30 concurrent claims at 5 seats and gets exactly 5.

## 5. Isolation-level analysis: why check-then-insert fails

```mermaid
sequenceDiagram
  participant T1 as Txn 1 (READ COMMITTED)
  participant DB as PostgreSQL
  participant T2 as Txn 2 (READ COMMITTED)
  T1->>DB: SELECT overlap → 0 rows
  T2->>DB: SELECT overlap → 0 rows (T1 not committed)
  T1->>DB: INSERT [10:00,11:00)
  T2->>DB: INSERT [10:00,11:00)
  T1->>DB: COMMIT ✓
  T2->>DB: COMMIT ✓  ← double-booked
```

- **READ COMMITTED** (the Postgres default): every *statement* gets a fresh snapshot. Nothing connects T2's `SELECT` to T1's later `INSERT`: there is no row to lock (the conflicting row doesn't exist yet) and no constraint to violate. Both commit. `tests/concurrency::test_read_committed_allows_the_same_interleaving` replays exactly this interleaving by hand and finds 1 overlapping pair.
- **REPEATABLE READ** (snapshot isolation) does *not* fix it. The snapshot is frozen for the whole transaction, but write skew on a *predicate* ("no row overlaps this range") is still allowed, because the two transactions write different rows.
- **SERIALIZABLE** (SSI) does fix it. The overlap `SELECT` takes SIRead predicate locks (on the GiST/heap pages it read). When T2 inserts into a range T1 read, and vice versa, Postgres detects the rw-antidependency cycle and aborts one transaction with `40001`. `test_ssi_detects_write_skew_deterministically` proves this with the same hand-made interleaving. The cost is that the application must retry, and every retry is wasted work.
- **Exclusion constraint**: the check lives *inside* the index insertion, so no isolation trickery is needed. `test_exclusion_constraint_blocks_then_rejects_concurrent_insert` shows the internals. The second inserter **waits on the first transaction's lock**, and when the first commits it gets `23P01 exclusion_violation`. If the first rolled back, the second would succeed.

## 6. The strategies

| Strategy | Mechanism | Who waits for whom | Failure mode |
|---|---|---|---|
| `naive` | `SELECT` overlap → `INSERT` | nobody | double-books (control group) |
| `pessimistic` | `SELECT … FROM resources WHERE id = :r FOR UPDATE`, then check + insert | **everyone booking that resource**, even non-overlapping slots | convoy on hot resources; bounded by `lock_timeout` → 429 |
| `pessimistic_advisory` | `pg_advisory_xact_lock(resource_id)` | same | as above; invisible to plain SQL, every writer must cooperate |
| `optimistic` | read `version`, check, insert, `UPDATE … WHERE version = :v` | nobody until the CAS; the CAS loser rolls back | **false conflicts** (the version is per resource), retry storms under contention |
| `constraint` | one `INSERT`; GiST `EXCLUDE` arbitrates | **only truly overlapping** inserters | losers wait for the winner's commit; rare `40P01` (see §8) |
| `serializable` | naive code at `SERIALIZABLE`, retry on `40001` | nobody; conflicts detected at commit | abort-and-retry waste grows with contention |
| `temporal_pk` | PG18 `PRIMARY KEY (resource_id, during WITHOUT OVERLAPS)` | as constraint | cannot be partial (cancel = `DELETE`); see §8 |

Why optimistic CAS is safe under READ COMMITTED: if a competitor holds the row lock, our `UPDATE` waits. When they commit, Postgres re-evaluates the `WHERE version = :v` against the *new* row version (EvalPlanQual), matches 0 rows, and we roll back. Two winners are impossible.

Retries use **exponential backoff with full jitter** (`uniform(0, min(cap, base·2^n))`). Without jitter, clients that conflicted together retry together and conflict again. A unit test checks that the retry delays spread out.

## 7. Holds, reconciliation and the outbox

**Hold → confirm.** A hold is a row with `status='held'` and `expires_at`, so the exclusion constraint applies to holds exactly as to bookings. Redis gets `hold:{id}` with the same TTL, but only as a *hint* for cheap countdown polling. **Postgres decides; Redis never does.**

```mermaid
sequenceDiagram
  participant U as User (confirm)
  participant DB as PostgreSQL
  participant S as Sweeper
  Note over DB: hold #42 expires_at = 10:05:00
  S->>DB: WITH due AS (SELECT … FOR UPDATE SKIP LOCKED) UPDATE … 'expired'
  U->>DB: UPDATE … SET 'confirmed' WHERE id=42 AND status='held' AND expires_at > now()
  Note over DB: both target row 42 → row lock serializes them
  alt sweeper locked first
    DB-->>U: 0 rows (re-evaluated: status='expired') → 410 HOLD_EXPIRED
  else confirm locked first
    DB-->>S: row skipped (SKIP LOCKED); afterwards it's 'confirmed'
    DB-->>U: 1 row → 200, outbox event in the same txn
  end
```

- **Confirm** is one conditional `UPDATE`, so there's no gap between "check" and "set". A retried confirm returns the same booking (idempotent) and emits **one** outbox event; a test checks this.
- **Lazy expiry.** The constraint strategy first expires overlapping stale holds *in the same transaction*, so an expired hold never blocks a real booking just because the sweeper hasn't run yet.
- **Sweeper** uses `FOR UPDATE SKIP LOCKED` batches, so N sweepers can run concurrently without blocking each other or blocking confirms.
- A test races confirm against the sweeper 30 times on holds expiring 5 ms in the future. Every round ends with exactly one consistent outcome.

**Transactional outbox.** A confirmed booking and its `outbox` row commit in **one transaction**, so there's no dual-write window. The relay claims batches with `SKIP LOCKED`, publishes to a Redis Stream, then marks `published_at`. A crash between publishing and marking re-publishes after restart, so delivery is **at-least-once**. Failures increase `attempts` and push out `next_attempt_at = now() + 2^attempts s` (capped). After `max_attempts` the row is parked with `dead_at` (dead letter) for manual replay. The consumer dedupes on `notifications.booking_id` (`INSERT … ON CONFLICT DO NOTHING`) *inside the same transaction as the side effect*. If sending fails, the dedupe row rolls back and redelivery retries. The guarantee is "at-least-once delivery, effectively-once effect", never "exactly-once".

## 8. Things I only learned by measuring

1. **Exclusion constraints can deadlock, not just conflict.** A B-tree unique index checks for duplicates *while* inserting into the index under a page lock, so one inserter always wins cleanly. An exclusion check runs *after* the heap tuple exists. Two conflicting inserters can each find the other's in-progress tuple and wait on it, and the deadlock detector then aborts one with **`40P01`, not `23P01`**. The race harness first hit this on the PG18 temporal key, which uses the same exclusion machinery. So `constraint` and `temporal_pk` both treat `40P01` as "lost the race": it retries, and the retry sees the committed winner and returns a clean `23P01` → `409`.
2. **PG18 `WITHOUT OVERLAPS` stalled where `EXCLUDE` did not.** Under ~20 simultaneous conflicting inserts, the harness occasionally produced a **two-backend wait cycle on `transactionid` locks that persisted for ~2 minutes** (`pg_blocking_pids` showed A→B and B→A) on PostgreSQL 18.7, with the default `deadlock_timeout = 1s`. The hand-written `EXCLUDE` on the same harness never did this. Mitigation: every `temporal_pk` attempt runs `SET LOCAL lock_timeout = 750ms` and retries on `55P03`. After that, 25/25 repeated runs took ~0.2 s each. A minimal upstream repro is a TODO.
3. **The connection pool is the ceiling on the race.** With 1,000 clients and a 20-connection pool, the naive strategy produced **exactly 20 bookings of a 1-seat slot (190 overlapping pairs)** with no artificial delay. Every transaction in flight at the same moment double-booked. Spread over 50 slots, the same load on localhost produced 0, because with sub-millisecond round-trips the window rarely lines up ([bug surface table](README.md#the-bug-is-real-without-tricks)). Bugs like this pass every load test on a laptop and fail in production.
4. **The GiST guard costs 91% of raw insert throughput** (1.28M → 115k rows/s in a bulk load). For a booking system that's an easy trade: 115k inserts/s is roughly three orders of magnitude above the write rate of any registration burst, and it buys correctness by construction.

## 9. Traffic protection

| Layer | Mechanism | Fails |
|---|---|---|
| Edge | Nginx `limit_req` per client IP | 429 |
| Fairness | Waiting room: `INCR` ticket, watermark advanced by a Lua script at `admit_per_s` and **capped at the last issued ticket** (no idle-time credit), HMAC admission token checked statelessly | `403 ADMISSION_REQUIRED` |
| Global rate | Token bucket in Redis Lua, using Redis' `TIME` (one clock for all replicas) | `429 TOO_BUSY` + `Retry-After` |
| Database | Pool `size=20, max_overflow=0, pool_timeout=2s`; `lock_timeout=3s`, `statement_timeout=5s` | fast `429` instead of a hung request |
| Redis outage | 250 ms socket timeout + circuit breaker; gates **fail open** | degraded, still correct |

Why not just raise the pool to 1,000? Every Postgres connection is a process (~5–10 MB) and context switching adds latency, so throughput *drops* past roughly 2–4× the core count. The answer is a small pool plus a queue in front: PgBouncer in transaction mode for many app replicas, and the waiting room for humans.

## 10. Caching

Availability is cached per `(resource, UTC day)` with a **per-resource generation number** in the key: `avail:v1:{rid}:{gen}:{day}`. A write `INCR`s the generation after commit. A reader that computed a value from an old snapshot can only store it under the old generation's key, which nobody reads any more. That closes the classic cache-aside race (read old → writer invalidates → reader sets stale) without locks. Our own writes therefore have zero staleness. Out-of-band DB edits are stale for at most the TTL (60 s). Hit and miss counters feed the Grafana hit-ratio panel.

## 11. Known limitations

- Accounts are local. There is no password reset, email verification or OIDC. The role lives in the token, so a role change applies at the next sign-in (tokens last 12 h; there is no revocation list).
- `X-User-Id` (benchmark mode, `SLOTGUARD_ALLOW_USER_HEADER`) bypasses authentication. It is off by default and must stay off on any public URL.
- Interactive audits (landing page, admin console) scan member spaces plus the 200 most recent race resources, so they stay fast after a 5M-row seed. The full-table proof is `make audit`.
- The SPA polls (slot grid every 15 s, telemetry every 3 s) instead of using server-sent events. A slot can look free for up to 15 s; booking it then returns a clean 409.
- Live telemetry in the admin console is per API process. With two replicas behind Nginx, consecutive refreshes can differ; Grafana aggregates them.
- `temporal_pk` cannot soft-cancel (PKs cannot be partial). Cancel deletes the row.
- The waiting room is FIFO per event and does not resist bots (no proof-of-work or CAPTCHA). Tickets live in Redis, so a Redis flush loses queue positions (bookings are unaffected).
- Prometheus counters are per process; the Compose file runs one Uvicorn process per replica on purpose.
- Benchmarks in this repo were run on a laptop (see the README environment block). Resume numbers should come from a fixed cloud VM run.

## 12. Scaling plan

1. **Vertical first.** One Postgres handles tens of thousands of single-row inserts/s. The booking write path is one statement.
2. **PgBouncer** (transaction pooling) once app replicas × pool > `max_connections`.
3. **Read replica** for availability reads (replica lag ≤ cache TTL is acceptable for *browsing*). The booking path always hits the primary, where the constraint lives.
4. **Partition `bookings` by time range** (monthly). The exclusion constraint must include the partition key, so the partition key must be derived from `during`, and a booking must not straddle partitions (cap duration, or split).
5. **Shard by tenant or region** (`resource_id → shard`). The invariant is per resource, so it never needs a cross-shard transaction. Global concerns that stay global: user identity, idempotency-key namespace (prefix with shard), and the waiting room per event.

## 13. The product layer: app, auth, runtime control

```mermaid
flowchart LR
  subgraph SPA["React SPA (served by FastAPI from app/static/dist)"]
    L[Landing<br/>live race, counters, matrix]
    M[Member app<br/>spaces, slot grid, book/hold/series,<br/>reschedule, .ics, notifications]
    AD[Admin console<br/>strategy switch, switches, race lab,<br/>telemetry, conflicts, outbox, audit]
  end
  SPA -- "Bearer JWT, Idempotency-Key" --> API[FastAPI /api/v1]
  API --> AU[Auth<br/>scrypt + HS256 JWT, roles]
  API --> RC[Runtime config<br/>DB row, 2 s cache per process]
  API --> PO[Policy<br/>hours, max length, no past]
  API --> ST[Production strategy<br/>chosen at runtime]
  ST --> BK[(bookings<br/>EXCLUDE USING gist)]
  AD -. race lab .-> LAB[(bookings_lab<br/>no constraint)]
```

**Defence in depth.** Member bookings always go to `bookings`. The admin can make any strategy serve production, naive included, and the exclusion constraint remains the final arbiter: if an app-level protocol lets a race through, the INSERT fails with `23P01`, the API returns `409 SLOT_TAKEN` with `caught_by: "database"`, and `booking_backstop_catches_total{strategy}` counts it. The race lab's two arenas make this visible: the same naive code double-books on `bookings_lab` and is stopped on `bookings`.

**Runtime config, not environment variables.** `production_strategy`, `rate_limit_enabled`, `waiting_room_enabled`, `bookings_frozen` and `hold_ttl_s` live in a `runtime_config` row, validated against a whitelist, with every change written to `audit_log` (actor, from → to). Each process caches the row for 2 s. Rejected alternative: Redis pub/sub invalidation. It's faster, but a missed message leaves a replica wrong indefinitely, while a 2 s TTL is self-healing, and a brief strategy mismatch between replicas is harmless because both are backstopped.

**Auth.** `hashlib.scrypt` passwords (per-user salt, constant-time compare), HS256 JWTs whose decoder refuses any other `alg`, and a Redis counter of failed logins per email (429 after 10). Roles are `member` and `admin`; admin routes check the signed role claim, and an admin cannot demote themselves.

**Booking policy.** Spaces carry opening hours (minutes in the site time zone, Asia/Kolkata), a maximum booking length and a slot size. `policy.violations()` rejects bookings outside hours, over the maximum, or in the past, before any strategy runs (`422` with the reason). Internal resources (race lab, benchmarks) skip the policy and never appear in the catalog.

**Reschedule is one statement.** `UPDATE bookings SET during = :new` on a row locked by the owner. The constraint checks the new range, so the move is atomic: either it happens or nothing changes. Cancel-then-create would open a window in which the old slot is lost.

**Serving.** One deployable: Vite builds into `app/static/dist`, FastAPI serves those files and falls back to `index.html` for client routes, and unknown `/api/*` paths still return the JSON error envelope. The Docker image builds the SPA in a `node:20` stage. Same origin, so no CORS and a single free-tier service.

**Verification.** 178 backend tests (including the product and admin flows), Vitest for slot selection, the API client and time-zone formatting, and `scripts/smoke_e2e.py`: 51 end-to-end checks against any running deployment.

## Addendum: deadlock/lock-timeout fallback (found in Docker, Dec 2026)

Under 200 concurrent overlapping requests on 3 resources, `constraint` (and, intermittently, `temporal_pk`) exhausted its optimistic retries: each lost exclusion-check race costs a deadlock-detector abort (1 s default) or a `lock_timeout`. Fix: both strategies now try 3 optimistic attempts (short `lock_timeout`, retry on 40P01/55P03), then fall back to taking `pg_advisory_xact_lock(resource_id)` before the INSERT, which serializes the stragglers per resource so they cannot form a wait cycle. Correctness is unchanged (the constraint still decides); only the retry path differs. 15/15 repeated runs of the race harness and 3/3 full-suite runs passed after the change.
