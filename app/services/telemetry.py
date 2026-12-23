"""Turn this process's Prometheus registry into the JSON the admin console charts.

Prometheus/Grafana remain the real monitoring path (they aggregate every replica). This is
the zero-setup view of *this* replica: per-strategy outcomes, latency quantiles estimated
from histogram buckets (the same linear interpolation `histogram_quantile` uses), retries,
backstop catches, cache hit ratio, admission decisions and pool usage.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from prometheus_client import REGISTRY, CollectorRegistry


def quantile_from_buckets(q: float, buckets: list[tuple[float, float]]) -> float | None:
    """`buckets` = cumulative (upper_bound, count) pairs, sorted, ending with +Inf."""
    if not buckets:
        return None
    total = buckets[-1][1]
    if total <= 0:
        return None
    rank = q * total
    prev_bound, prev_count = 0.0, 0.0
    for bound, count in buckets:
        if count >= rank:
            if math.isinf(bound):
                return prev_bound  # beyond the last finite bucket: best we can say
            if count == prev_count:
                return bound
            return prev_bound + (bound - prev_bound) * (rank - prev_count) / (count - prev_count)
        prev_bound, prev_count = bound, count
    return prev_bound


def _samples(registry: CollectorRegistry) -> dict[str, list[tuple[dict[str, str], float]]]:
    out: dict[str, list[tuple[dict[str, str], float]]] = defaultdict(list)
    for family in registry.collect():
        for s in family.samples:
            out[s.name].append((s.labels, s.value))
    return out


def _histograms(samples, name: str, by: str) -> dict[str, dict[str, Any]]:
    buckets: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for labels, value in samples.get(f"{name}_bucket", []):
        buckets[labels.get(by, "")].append((float(labels["le"]), value))
    counts = {labels.get(by, ""): v for labels, v in samples.get(f"{name}_count", [])}
    sums = {labels.get(by, ""): v for labels, v in samples.get(f"{name}_sum", [])}
    out = {}
    for key, b in buckets.items():
        b.sort(key=lambda x: x[0])
        n = counts.get(key, 0)
        out[key] = {
            "count": int(n),
            "mean_ms": round(1000 * sums.get(key, 0) / n, 2) if n else None,
            **{
                f"p{int(q * 100)}_ms": (round(1000 * v, 2) if (v := quantile_from_buckets(q, b)) is not None else None)
                for q in (0.5, 0.95, 0.99)
            },
        }
    return out


def snapshot(registry: CollectorRegistry = REGISTRY) -> dict[str, Any]:
    s = _samples(registry)

    strategies: dict[str, dict[str, Any]] = defaultdict(lambda: {"outcomes": {}, "retries": 0, "backstop_catches": 0})
    for labels, v in s.get("booking_attempts_total", []):
        strategies[labels["strategy"]]["outcomes"][labels["result"]] = int(v)
    for labels, v in s.get("booking_retries_total", []):
        strategies[labels["strategy"]]["retries"] = int(v)
    for labels, v in s.get("booking_backstop_catches_total", []):
        strategies[labels["strategy"]]["backstop_catches"] = int(v)
    for name, h in _histograms(s, "booking_duration_seconds", "strategy").items():
        strategies[name]["latency"] = h

    routes: dict[str, dict[str, Any]] = {}
    for labels, v in s.get("http_requests_total", []):
        key = f"{labels['method']} {labels['route']}"
        r = routes.setdefault(key, {"requests": 0, "errors_5xx": 0, "status": {}})
        r["requests"] += int(v)
        r["status"][labels["status"]] = int(v)
        if labels["status"].startswith("5"):
            r["errors_5xx"] += int(v)
    lat: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for labels, v in s.get("http_request_duration_seconds_bucket", []):
        lat[f"{labels['method']} {labels['route']}"].append((float(labels["le"]), v))
    for key, b in lat.items():
        b.sort(key=lambda x: x[0])
        if key in routes:
            p95 = quantile_from_buckets(0.95, b)
            routes[key]["p95_ms"] = round(1000 * p95, 2) if p95 is not None else None

    def scalar(name: str) -> float:
        vals = s.get(name, [])
        return float(vals[0][1]) if vals else 0.0

    cache = {labels["result"]: int(v) for labels, v in s.get("cache_requests_total", [])}
    lookups = cache.get("hit", 0) + cache.get("miss", 0)
    admission: dict[str, dict[str, int]] = defaultdict(dict)
    for labels, v in s.get("admission_decisions_total", []):
        admission[labels["gate"]][labels["decision"]] = int(v)

    return {
        "strategies": dict(strategies),
        "routes": dict(sorted(routes.items(), key=lambda kv: -kv[1]["requests"])),
        "cache": {
            "hits": cache.get("hit", 0),
            "misses": cache.get("miss", 0),
            "hit_ratio": round(cache.get("hit", 0) / lookups, 3) if lookups else None,
        },
        "admission": dict(admission),
        "pool": {
            "size": int(scalar("db_pool_size")),
            "checked_out": int(scalar("db_pool_checked_out")),
            "timeouts": int(scalar("db_pool_timeouts_total")),
        },
        "locks": {"waiters": int(scalar("db_lock_waiters")), "max_wait_s": round(scalar("db_lock_wait_max_seconds"), 3)},
        "conflicts": {labels["surface"]: int(v) for labels, v in s.get("booking_conflicts_total", [])},
        "workers": {
            "holds_expired": int(scalar("holds_expired_total")),
            "outbox_published": int(scalar("outbox_published_total")),
            "outbox_failed": int(scalar("outbox_failed_total")),
            "outbox_dead": int(scalar("outbox_dead_total")),
            "outbox_backlog": int(scalar("outbox_backlog")),
        },
    }
