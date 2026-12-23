# ADR 0004: Separate lab table so each strategy proves its own correctness

**Status:** accepted · **Date:** 2026-12

## Context
To benchmark lock-based strategies fairly, they must be *able* to fail. If they wrote to the constraint-guarded `bookings` table, a broken lock would be silently rescued by the constraint and the race harness would report 0 double-bookings for the wrong reason.

## Decision
`naive`, `pessimistic`, `optimistic` and `serializable` write to `bookings_lab`: same columns, same non-unique GiST index for equally fast overlap checks, **no exclusion constraint**. `constraint` writes to `bookings`; `temporal_pk` to `bookings_temporal` (PG18). The audit query runs against whichever table a strategy owns.

## Consequences
- **+** The control group demonstrably double-books (190 overlapping pairs in the spike); each fix is proven on its own merits.
- **+** Benchmarks compare the same index structures, so the strategy is the variable.
- **−** Production endpoints (holds, cancel, my-bookings) only operate on `bookings`; `X-Strategy` is a benchmarking switch, not a product feature.
