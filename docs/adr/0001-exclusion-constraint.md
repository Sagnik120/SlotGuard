# ADR 0001: Enforce non-overlap with a GiST exclusion constraint

**Status:** accepted · **Date:** 2026-12

## Context
The core invariant is "no two live bookings for the same resource overlap". It can be enforced in the application (locks, CAS, SERIALIZABLE) or in the database schema. Application-level enforcement is only as good as *every* code path that writes bookings, including future ones, admin scripts and data fixes.

## Decision
`bookings` carries
```sql
CONSTRAINT no_overlap EXCLUDE USING gist (resource_id WITH =, during WITH &&)
    WHERE (status IN ('held','confirmed'))
```
(`btree_gist` supplies `=` for `bigint` inside GiST). The production strategy (`constraint`) is a single `INSERT`; SQLSTATE `23P01` maps to `409 SLOT_TAKEN`. The constraint is partial, so cancelled and expired rows free the slot without being deleted.

## Alternatives considered
| Option | Why not (as the default) |
|---|---|
| `SELECT … FOR UPDATE` on the resource | Correct, but serializes *all* bookings of a resource, even non-overlapping ones; one forgotten lock in a new code path reintroduces the bug |
| Optimistic `version` CAS | Measured collapse at high contention: 6.2× lower goodput than the constraint at 1 hot resource |
| SERIALIZABLE | Correct, but a flat ~2.1k bookings/s with ~1 abort per request even at low contention; every caller must implement retries |
| PG18 `PRIMARY KEY … WITHOUT OVERLAPS` | Same guarantee and cleaner, but can't be partial (cancel = `DELETE`), and we observed lock-wait stalls on 18.7 (DESIGN §8). Kept as a compared variant |
| Unique index on a discretised slot id | Only works for fixed, aligned slots; real bookings are arbitrary ranges |

## Consequences
- **+** Correct by construction for every writer, including SQL consoles.
- **+** Only truly overlapping inserters wait on each other.
- **+** The GiST index doubles as the availability and overlap index (497× faster availability search on 5M rows).
- **−** About 91% lower bulk-insert throughput than an unindexed heap (measured). It's irrelevant at booking write rates.
- **−** Concurrent conflicting inserts can surface as `40P01` instead of `23P01`; the strategy retries (DESIGN §8).
- **−** Partitioning requires the partition key inside the constraint (see the scaling plan).
