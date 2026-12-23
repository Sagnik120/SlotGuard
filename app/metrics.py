"""Prometheus metrics (RED for the API, USE-ish for the pool, domain counters for bookings)."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

LATENCY_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP latency", ["method", "route"], buckets=LATENCY_BUCKETS)

BOOKING_ATTEMPTS = Counter("booking_attempts_total", "Booking attempts by outcome", ["strategy", "result"])
BOOKING_RETRIES = Counter("booking_retries_total", "Strategy-internal retries (CAS / SSI)", ["strategy"])
BACKSTOP_CATCHES = Counter(
    "booking_backstop_catches_total", "Races an app-level strategy let through that the exclusion constraint caught", ["strategy"]
)
BOOKING_LATENCY = Histogram("booking_duration_seconds", "Strategy latency", ["strategy"], buckets=LATENCY_BUCKETS)

DB_POOL_CHECKED_OUT = Gauge("db_pool_checked_out", "Connections currently checked out")
DB_POOL_SIZE = Gauge("db_pool_size", "Configured pool size")
DB_POOL_TIMEOUTS = Counter("db_pool_timeouts_total", "Pool checkout timeouts turned into 429")
DB_LOCK_WAITERS = Gauge("db_lock_waiters", "Backends waiting on a heavyweight lock (pg_stat_activity sample)")
DB_LOCK_WAIT_MAX = Gauge("db_lock_wait_max_seconds", "Longest current lock wait (pg_stat_activity sample)")

CACHE_REQUESTS = Counter("cache_requests_total", "Cache lookups", ["cache", "result"])
ADMISSION = Counter("admission_decisions_total", "Rate limiter / waiting room decisions", ["gate", "decision"])

CONFLICTS_PREVENTED = Counter("booking_conflicts_total", "409 SLOT_TAKEN responses on the product API", ["surface"])
HOLDS_EXPIRED = Counter("holds_expired_total", "Holds released by the sweeper")
OUTBOX_PUBLISHED = Counter("outbox_published_total", "Outbox events relayed")
OUTBOX_FAILED = Counter("outbox_failed_total", "Outbox publish failures (will retry)")
OUTBOX_DEAD = Counter("outbox_dead_total", "Outbox events moved to the dead-letter state")
OUTBOX_LAG = Gauge("outbox_backlog", "Unpublished outbox rows")
NOTIFICATIONS = Counter("notifications_total", "Consumer results", ["result"])  # sent | duplicate
