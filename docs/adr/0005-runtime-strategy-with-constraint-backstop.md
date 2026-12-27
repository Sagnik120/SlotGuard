# ADR 0005: Admins switch the production strategy at runtime; the constraint stays the backstop

**Status:** accepted · **Date:** 2026-12

## Context
The web app lets an operator choose which concurrency strategy serves real member bookings (constraint, pessimistic, advisory, optimistic, SERIALIZABLE, even naive), so the trade-offs can be shown and measured on live traffic, not only in benchmarks. Two questions follow: how a change reaches every API replica, and what stops a weak strategy from double-booking real members.

## Decision
1. **Every production strategy writes to `bookings`**, the table with the GiST exclusion constraint. App-level strategies run their own protocol first. A race they miss fails with `23P01`, which is returned as `409 SLOT_TAKEN` with `caught_by: "database"` and counted in `booking_backstop_catches_total{strategy}`. The lab table (ADR 0004) remains the only place a strategy can fail visibly, and the race lab's *production arena* runs the same code against `bookings` to show the backstop working.
2. **The choice lives in a `runtime_config` row**, together with the maintenance, waiting-room, rate-limit and hold-length switches. Values are validated against a whitelist, and each change is written to `audit_log` (actor, from → to) in the same transaction. Each process caches the row for 2 s.

## Alternatives rejected
- **Environment variable + redeploy:** too slow for an operator, and it can't be demonstrated live.
- **Redis pub/sub invalidation:** sub-second, but a missed message leaves a replica on the old value indefinitely, and Redis is optional in this design (degraded mode). A 2 s TTL is self-healing.
- **Lab strategies on the unguarded table in production:** honest about each strategy's own correctness, but it would let a demo switch corrupt real data.

## Consequences
- Correctness never depends on the operator's choice; latency, retries and fairness do, and they're visible on the Performance page.
- For up to 2 s after a change, replicas may use different strategies. That's harmless, because both are backstopped.
- Backstop catches give a measurable signal of how often an app-level protocol would have failed on real traffic.
