# ADR 0002: Holds live in Postgres; Redis is only a hint

**Status:** accepted · **Date:** 2026-12

## Context
Users "hold" a slot for a few minutes while they finish checkout. A Redis key with a TTL is the obvious tool, but then two stores must agree on who owns the slot, and they will disagree during failures (eviction, failover, clock differences, a crash between the two writes).

## Decision
A hold is a `bookings` row with `status='held'` and `expires_at` (from the **database clock**). The exclusion constraint therefore treats holds exactly like bookings. Redis stores `hold:{id}` with the same TTL purely so clients can poll "seconds left" cheaply. Confirmation is a single conditional statement:
```sql
UPDATE bookings SET status='confirmed', expires_at=NULL
WHERE id=:id AND user_id=:u AND status='held' AND expires_at > now()
```
Expiry happens two ways: **lazily**, inside the next overlapping booking's transaction, and **in the background**, via a `FOR UPDATE SKIP LOCKED` sweeper.

## Alternatives considered
- **Redis-only holds (SET NX EX):** fast, but a Redis failover can lose a hold the user believes they own, and the DB can't enforce anything about it.
- **Redis decides, DB reconciles later:** needs a reconciliation job and still gives wrong answers in the window between them.

## Consequences
- **+** One source of truth; Redis down = slower polling, never a wrong answer.
- **+** Confirm racing expiry is resolved by the row lock (tested in 30 races).
- **−** Every hold is a DB write. That's acceptable: holds come at human speed, behind admission control.
