import math

import pytest
from prometheus_client import CollectorRegistry, Counter, Histogram

from app.config import Settings
from app.errors import ValidationFailed
from app.services.runtime import defaults, validate
from app.services.telemetry import quantile_from_buckets, snapshot


def test_quantile_interpolates_like_histogram_quantile():
    # 100 observations: 50 <= 10ms, 90 <= 50ms, 100 <= 100ms
    b = [(0.01, 50), (0.05, 90), (0.1, 100), (math.inf, 100)]
    assert quantile_from_buckets(0.5, b) == pytest.approx(0.01)
    assert quantile_from_buckets(0.7, b) == pytest.approx(0.01 + 0.04 * 20 / 40)
    assert quantile_from_buckets(0.95, b) == pytest.approx(0.05 + 0.05 * 5 / 10)
    assert quantile_from_buckets(0.5, []) is None
    assert quantile_from_buckets(0.5, [(0.1, 0), (math.inf, 0)]) is None
    assert quantile_from_buckets(0.99, [(0.1, 1), (math.inf, 10)]) == 0.1  # in the +Inf bucket


def test_snapshot_reads_a_registry():
    reg = CollectorRegistry()
    attempts = Counter("booking_attempts_total", "x", ["strategy", "result"], registry=reg)
    catches = Counter("booking_backstop_catches_total", "x", ["strategy"], registry=reg)
    lat = Histogram("booking_duration_seconds", "x", ["strategy"], buckets=(0.01, 0.1, 1), registry=reg)
    attempts.labels("naive", "created").inc(3)
    attempts.labels("naive", "conflict").inc(7)
    catches.labels("naive").inc(5)
    for v in (0.005, 0.005, 0.05, 0.5):
        lat.labels("naive").observe(v)
    snap = snapshot(reg)
    naive = snap["strategies"]["naive"]
    assert naive["outcomes"] == {"created": 3, "conflict": 7}
    assert naive["backstop_catches"] == 5
    assert naive["latency"]["count"] == 4 and naive["latency"]["p50_ms"] == pytest.approx(10.0)
    assert snap["cache"]["hit_ratio"] is None


def test_runtime_defaults_and_validation():
    d = defaults(Settings(default_strategy="temporal_pk"))
    assert d["production_strategy"] == "constraint"  # temporal_pk is a lab-only table
    assert validate({"production_strategy": "optimistic", "bookings_frozen": True}) == {
        "production_strategy": "optimistic",
        "bookings_frozen": True,
    }
    for bad in ({"nope": 1}, {"production_strategy": "yolo"}, {"bookings_frozen": "yes"}, {"hold_ttl_s": 5}, {"hold_ttl_s": True}):
        with pytest.raises(ValidationFailed):
            validate(bad)
