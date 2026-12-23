# ADR 0003: Virtual waiting room + token bucket for registration bursts

**Status:** accepted · **Date:** 2026-12

## Context
At "registration opens" 1,000+ clients arrive within seconds. Without admission control, success goes to whoever wins the TCP race on their Nth retry. That's unfair, and the retry storm amplifies load exactly when the system is weakest.

## Decision
1. **Waiting room:** `POST /queue/{event}/join` hands out a monotonically increasing ticket (`INCR`, one per user). A Lua script advances an `admitted_upto` watermark at `admit_per_s`, **capped at the last issued ticket**, so idle time doesn't accumulate credit for a later stampede. An admitted client gets a short-lived **HMAC token** (`event.user.ticket.exp.sig`) that the booking endpoint verifies without a Redis round-trip.
2. **Token bucket** (Redis Lua, using Redis' own `TIME` so all replicas share one clock) caps the global booking rate → `429` + `Retry-After`.
3. **Bounded DB pool** (`pool_timeout=2s`, `max_overflow=0`) is the last line: the database budget is never exceeded, and excess turns into fast `429`s.

## Failure behaviour
If Redis is unavailable, both gates **fail open** (counted in `admission_decisions_total{decision="fail_open"}`). We lose fairness, not correctness: the exclusion constraint and the pool budget still hold.

## Alternatives considered
- **Rate limit only:** protects the DB but isn't fair; early arrivals can lose to fast retriers.
- **Kafka/SQS queue of booking requests:** strong ordering, but it turns a synchronous UX into an asynchronous one and adds infrastructure that isn't justified at this scale.
