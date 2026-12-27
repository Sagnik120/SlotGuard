# Interview prep: SlotGuard

Answers are grounded in this repo's code and measured data. Practise saying each one in about 60 seconds, then be ready for "how do you know?" (point at the test or benchmark).

## Resume bullets (XYZ)

Numbers below were **measured on a laptop** (Apple M5, PG 18.7, pool 20, median of 3 runs). When quoting them, say "on a laptop, 3-run median". The environment is recorded in the README.

- Eliminated double-bookings under a 1,000-client registration spike (naive check-then-insert: **20 bookings of a 1-seat slot, 190 overlapping pairs → 0**) by enforcing non-overlap with a PostgreSQL GiST exclusion constraint on `tstzrange`, benchmarked against row locks, optimistic CAS, SERIALIZABLE and PG18 temporal keys.
- Mapped the concurrency-strategy trade-off across 1–1,000 hot resources, showing optimistic CAS delivers **6.2× lower goodput** (294 vs 1,826 bookings/s, 13.9k retries) at peak contention while the exclusion constraint never retries, using a reproducible 60-cell benchmark matrix and Hypothesis property tests.
- Cut availability-search latency **99.7 → 0.20 ms (497×)** on 5M reservations with an `EXPLAIN (ANALYZE, BUFFERS)`-guided GiST index and generation-stamped Redis cache-aside, at a measured **91% bulk-insert cost**.
- Bounded overload behaviour with pool-timeout backpressure (fast 429 + Retry-After in < 1 s), a Redis-Lua token bucket and a FIFO virtual waiting room, plus a transactional outbox (backoff, dead letters, idempotent consumer). Covered by 178 tests in CI against real Postgres 18 and Redis.

- Shipped it as a full-stack product (React + TypeScript SPA on FastAPI, JWT auth with member/admin roles) where admins **switch the booking strategy at runtime** while a database exclusion constraint stays the backstop under every strategy. A live race lab shows naive code making **20 bookings of one slot (190 overlaps)** on an unguarded table and **1 booking, 19 caught by the database** on the guarded one. Verified by a 51-check end-to-end smoke test.

**JD-tailoring (Playbook §5):** for full-stack or product roles, lead with bullet 5, then bullet 1. For backend roles, lead with bullets 1–2. For data/DB-heavy roles, lead with bullet 3. For SRE/infra roles, lead with bullet 4 and mention Prometheus/Grafana and Docker Compose.

---

## The 10 questions from the spec

**1. How do two READ COMMITTED transactions both pass the overlap check? Would REPEATABLE READ fix it? SERIALIZABLE?**
Under READ COMMITTED each statement takes a fresh snapshot. Both `SELECT`s run before either `INSERT` commits, so both see "free". Nothing links the read to the write: there's no existing row to lock and no constraint to violate. `test_read_committed_allows_the_same_interleaving` replays it by hand and ends with 1 overlapping pair. REPEATABLE READ only freezes the snapshot; write skew on a predicate is still allowed, so no. SERIALIZABLE (SSI) yes. Predicate (SIRead) locks detect the rw-antidependency cycle and abort one transaction with `40001` (`test_ssi_detects_write_skew_deterministically`). The cost: in the matrix SERIALIZABLE was flat at ~2.1k bookings/s with ~4.2k retries even at low contention, because predicate locks are page-granular and abort transactions that didn't really conflict.

**2. How does a GiST exclusion constraint enforce non-overlap internally? What does the second inserter wait on, and why 23P01 instead of a silent success?**
On insert, Postgres probes the GiST index for any tuple where `resource_id =` and `during &&` both hold. If the match belongs to a committed transaction, it raises `23P01` immediately. If it belongs to an in-progress transaction, the inserter waits on that transaction's ID lock (`ShareLock` on `transactionid`, visible in `pg_locks`). When that transaction commits, the conflict is real → `23P01`. If it aborts, our insert proceeds. `test_exclusion_constraint_blocks_then_rejects_concurrent_insert` shows the wait and then the error. Twist: because the check runs *after* the heap insert, two inserters can wait on each other and get `40P01` (deadlock), so we retry once (DESIGN §8).

**3. Optimistic vs pessimistic: where did they cross, and why?**
In my matrix optimistic never beat pessimistic. At 1 hot resource it was 294 vs 1,593 bookings/s. By 1,000 resources it was within ~14% (4,553 vs 5,287). The CAS version is per *resource*, so even non-overlapping bookings on the same resource conflict: false conflicts, retries, backoff. Optimistic wins when conflicts are rare *and* lock hold times are long (e.g. user think-time between read and write), which isn't this workload. Pessimistic has the best p95 at extreme contention (64 ms): one FIFO queue is predictable, but throughput is capped by that queue.

**4. Your hold lives in Redis and Postgres. Which is the truth? Walk through expiry racing confirm.**
Postgres. A hold is a row (`status='held'`, `expires_at` from the DB clock); Redis only serves "seconds left" polling. Confirm is `UPDATE … WHERE status='held' AND expires_at > now()`. The sweeper is `UPDATE … FROM (SELECT … FOR UPDATE SKIP LOCKED)`. Both touch the same row, so the row lock orders them. If the sweeper wins, confirm re-evaluates the WHERE on the new row version → 0 rows → `410`. If confirm wins, the sweeper skips the locked row. The test runs this race 30 times on holds expiring 5 ms out.

**5. How do you avoid deadlocks when one booking spans multiple resources?**
Take locks in a global order: `SELECT … WHERE id = ANY(:ids) ORDER BY id FOR UPDATE`. With a total order there's no hold-and-wait cycle. A `40P01` retry loop remains as defence in depth. `test_opposite_order_batches_never_deadlock` runs 40 batches, half listing A,B and half B,A, with zero errors. The batch is all-or-nothing; one taken slot rolls back the whole thing.

**6. Why does a GiST index slow inserts, and when is it not worth it?**
Each insert descends the tree, may split pages, and for an exclusion constraint also runs a search probe. GiST pages are bigger and less selective than B-tree pages. Measured: bulk inserts dropped from 1.28M to 115k rows/s (−91%). It isn't worth it for append-only, write-heavy data with no range queries (logs, events). For bookings, 115k/s is ~1000× the real write rate, and the same index gives 497× faster availability reads plus correctness.

**7. Pool of 20 vs 1,000 clients: why not just raise the pool to 1,000?**
Each Postgres connection is a backend process (~5–10 MB plus work_mem), and beyond ~2–4× the core count more connections means more context switching and lock contention, so throughput falls. Also, the pool is the ceiling on the naive race: with pool 20, exactly 20 transactions double-booked. Instead: a small pool, `pool_timeout` → fast 429, a token bucket and waiting room in front, and PgBouncer (transaction mode) when there are many app replicas.

**8. How would you shard this?**
The invariant is per resource, so shard by `resource_id` (or by tenant or region that owns the resources). Then no booking ever needs a cross-shard transaction; multi-resource batches must stay within one shard, or use a saga with compensation. What stays global: user identity, idempotency-key namespace (prefix with shard), and the waiting room per event. Before sharding: vertical scaling, PgBouncer, a read replica for availability, and time partitioning of `bookings` (partition key must be in the exclusion constraint).

**9. The outbox gives at-least-once. How is the effect once?**
The consumer inserts `notifications(booking_id)` with `ON CONFLICT DO NOTHING` *in the same transaction as the side effect*. A duplicate delivery inserts nothing and skips. A failed send rolls back the dedupe row so redelivery retries. I say "at-least-once delivery + idempotent consumer", never "exactly-once".

**10. How did you make the concurrency test deterministic instead of flaky?**
Three techniques. (a) A barrier: all contenders are created and parked on an `asyncio.Event`, then released together. (b) For the control group, a widened check→insert window, so every contender passes its `SELECT` before anyone inserts; correct strategies are tested *without* the window, and with 5 repeated rounds. (c) For isolation-level proofs, no concurrency at all: I interleave two connections' statements by hand, which makes the outcome a property of the isolation level rather than of timing. While doing this I found a real flake (PG18 temporal-key lock stalls) and fixed it with a bounded `lock_timeout` + retry, instead of hiding it with `@flaky`.

---

## Likely follow-ups

- **"Isn't `X-Strategy` a security problem?"** It's a benchmarking switch (`SLOTGUARD_ALLOW_STRATEGY_HEADER`), off in production. The lab strategies write to a separate table anyway.
- **"What did you get wrong first?"** I assumed the exclusion constraint only ever raises `23P01`. The harness showed `40P01` deadlocks on the temporal key, which led me to read the execIndexing.c comments.
- **"Why is the naive bug invisible at 50 slots on your laptop?"** Sub-millisecond round-trips make the window tiny, and the pool spreads 20 in-flight transactions across 50 slots. At 1 slot every in-flight transaction collides. Real networks widen the window, and the bug-surface table shows overlaps appear at 50 slots once a 5 ms round-trip is simulated.
- **"How does the cache stay correct?"** Generation-stamped keys: a writer bumps `avail:gen:{rid}` after commit, so a slow reader can only write a stale value under an orphaned key.
- **"What would you monitor in production?"** The `booking_attempts_total{result}` conflict ratio, the `booking_retries_total` rate (a retry storm shows up here first), pool checked-out vs size, `db_lock_waiters`, outbox backlog and dead count, and cache hit ratio. All are on the Grafana dashboard.

---

## The full-stack app: questions to expect

**11. Walk me through the app in 60 seconds.**
A landing page shows live counters and a live race: the same naive booking code fired 25 times at one slot, once against a table without a constraint (20 bookings, 190 overlapping pairs) and once against the real table (1 booking, 0 overlaps). Members sign in (demo one-click, or register), browse 16 spaces, pick slots on a day grid, then book, hold-and-confirm, book a weekly series, reschedule, cancel or export `.ics`, and watch each event go committed → published → delivered. Admins get a control room: switch the production strategy live, toggle maintenance mode, the waiting room and the rate limiter, race strategies, watch p95/p99 from the Prometheus registry, repair conflicts, manage spaces and roles, and read the audit log.

**12. If the admin can switch to *naive*, how can you still promise no double-bookings?**
Every production strategy writes to `bookings`, which carries the GiST exclusion constraint. App-level strategies (locks, CAS, SSI, even naive) run their protocol first. If one lets a race through, Postgres raises `23P01`, which we map to `409 SLOT_TAKEN` and count as a *backstop catch* (`booking_backstop_catches_total{strategy}`). The strategy decides latency, retries and fairness; the constraint decides correctness. The race lab's "production arena" demonstrates it: naive on `bookings` gives 1 winner and 19 caught by the database.

**13. How does a strategy switch reach every replica without a restart?**
It's a row in `runtime_config`. `PATCH /api/v1/admin/config` validates the value against a whitelist, writes it, and records from → to in `audit_log` in the same transaction. Each API process caches the config for 2 s (`runtime_config_ttl_s`), so all replicas converge within 2 s with no pub/sub to fail. The trade-off: for up to 2 s, two replicas may use different strategies, which is harmless because both are backstopped.

**14. How does authentication work, and why not a library?**
Passwords use `hashlib.scrypt` with a per-user salt, compared in constant time. Tokens are HS256 JWTs (12 h). The decoder rejects any `alg` other than HS256 (no `alg: none`, no algorithm confusion). The role is a signed claim, so a role change takes effect at the next sign-in, and admins can't demote themselves. Failed logins are counted per email in Redis, and too many return 429. Standard library only, because it's about 80 lines and fully tested. In a real company I'd put an identity provider (OIDC) in front and keep only the claim check. `X-User-Id` survives only as a benchmark mode (`SLOTGUARD_ALLOW_USER_HEADER`, off by default) so k6 can impersonate 1,000 users.

**15. How do you stop a double-click or a network retry from booking twice?**
The SPA generates one `Idempotency-Key` per user intent and reuses it for retries. The server stores the key with a hash of the request. The same key and same body replays the original response (`200`, `Idempotent-Replayed: true`, same booking id); the same key with a different body returns `422`. The "Under the hood" panel has a **Send it again (same key)** button that shows this live.

**16. Reschedule: why one UPDATE instead of cancel + create?**
Cancel-then-create has a window in which someone else can take your old slot, and if the new slot fails you have lost both. A single `UPDATE bookings SET during = :new WHERE id = :id AND user_id = :me` is checked by the same exclusion constraint. Either the move happens or nothing changes (`409`), and the booking id, title and history stay the same.

**17. The admin audit timed out on 5M rows. What did you do?**
The overlap audit is a self-join that costs one GiST probe per row: about 5M probes after `make seed`, far beyond the 5 s statement timeout. Interactive audits (landing page, admin overview, conflict center) now scan member spaces plus the 200 most recent race resources, which takes milliseconds, and the page says what it scanned. The full-table proof is still `bench/audit.sql` (`make audit`). A regression test seeds an old overlapping pair outside the scope and checks that the console skips it and the full audit finds it.

**18. How do you know the whole thing works, not just the units?**
Four layers. (1) 178 backend tests against real Postgres 18 and Redis, including deterministic race harnesses and Hypothesis interleavings. (2) Typecheck plus Vitest for the SPA's slot-selection logic, API client (429 retry, idempotency) and time-zone formatting. (3) `scripts/smoke_e2e.py`: 51 end-to-end checks against a running deployment, the same script locally, in Docker behind Nginx, or on a live URL. (4) A manual click-through checklist (`docs/WHAT_TO_CHECK.md`) that includes the two-browser race.

**19. Why serve the SPA from FastAPI instead of a separate frontend host?**
One deployable, one origin: no CORS, cookies or tokens can't leak across origins, and the free-tier deployment is a single service. Vite builds into `app/static/dist`; FastAPI serves the files and falls back to `index.html` for client-side routes, while unknown `/api/...` paths still return the JSON error envelope. In development, Vite's dev server proxies `/api` to `:8000` for hot reload. At scale I'd put the static files on a CDN; the API wouldn't change.

**20. What would you build next?**
Email/push delivery behind the existing outbox consumer (the hook is already there and idempotent). Multi-tenant organisations with `org_id` in the exclusion constraint. Waitlists that auto-offer a released slot (a hold created by the sweeper). Server-sent events instead of 15 s polling for the slot grid. And an OIDC identity provider in place of local passwords.
