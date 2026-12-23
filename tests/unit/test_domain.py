from datetime import UTC, datetime, timedelta

import pytest

from app.domain import BookingRequest, TimeRange
from app.errors import ValidationFailed

T0 = datetime(2030, 1, 1, 10, tzinfo=UTC)


def r(h0: float, h1: float) -> TimeRange:
    return TimeRange(T0 + timedelta(hours=h0), T0 + timedelta(hours=h1))


def test_rejects_naive_datetimes():
    with pytest.raises(ValidationFailed):
        TimeRange(datetime(2030, 1, 1), datetime(2030, 1, 2))


@pytest.mark.parametrize("h0,h1", [(1, 1), (2, 1)])
def test_rejects_empty_or_inverted(h0, h1):
    with pytest.raises(ValidationFailed):
        r(h0, h1)


def test_rejects_too_long():
    with pytest.raises(ValidationFailed):
        r(0, 24 * 8)


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ((0, 2), (1, 3), True),
        ((0, 2), (2, 3), False),  # half-open: touching is NOT overlapping (back-to-back slots allowed)
        ((0, 4), (1, 2), True),  # containment
        ((1, 2), (0, 4), True),
        ((0, 1), (5, 6), False),
    ],
)
def test_overlap_semantics_match_tstzrange(a, b, expected):
    assert r(*a).overlaps(r(*b)) is expected
    assert r(*b).overlaps(r(*a)) is expected  # symmetric


def test_days_buckets_exclusive_end():
    rng = TimeRange(datetime(2030, 1, 1, 22, tzinfo=UTC), datetime(2030, 1, 3, 0, tzinfo=UTC))
    assert [d.day for d in rng.days()] == [1, 2]


def test_days_with_offset_timezone():
    ist = datetime(2030, 1, 2, 3, 0, tzinfo=UTC).astimezone()  # any tz-aware value
    rng = TimeRange(ist, ist + timedelta(hours=1))
    assert len(rng.days()) == 1


def test_fingerprint_stable_and_body_sensitive():
    a = BookingRequest(1, 7, r(0, 1), "k")
    b = BookingRequest(1, 7, r(0, 1), "k")
    c = BookingRequest(1, 7, r(0, 2), "k")
    d = BookingRequest(1, 8, r(0, 1), "k")
    assert a.fingerprint() == b.fingerprint()
    assert len({a.fingerprint(), c.fingerprint(), d.fingerprint()}) == 3
