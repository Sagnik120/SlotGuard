from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain import TimeRange
from app.policy import Busy, SpacePolicy, build_slots, next_free, violations

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2030, 6, 3, 1, 0, tzinfo=UTC)  # 06:30 IST, before opening
OFFICE = SpacePolicy(open_minute=8 * 60, close_minute=21 * 60, max_minutes=120, slot_minutes=30)


def ist(h, m=0, day=3):
    return datetime(2030, 6, day, h, m, tzinfo=IST)


@pytest.mark.parametrize(
    "start,end,expect",
    [
        (ist(10), ist(11), []),
        (ist(8), ist(10), []),  # exactly opening time, exactly max length
        (ist(20), ist(21), []),  # ends exactly at closing
        (ist(7, 30), ist(8, 30), ["open 08:00-21:00 (Asia/Kolkata)"]),
        (ist(20, 30), ist(21, 30), ["open 08:00-21:00 (Asia/Kolkata)"]),
        (ist(10), ist(12, 30), ["bookings here are limited to 120 minutes"]),
        (ist(20, 30), ist(9, day=4), ["bookings here are limited to 120 minutes", "open 08:00-21:00 (Asia/Kolkata)"]),
        (ist(8, day=2), ist(9, day=2), ["cannot book a time in the past"]),
    ],
)
def test_violations(start, end, expect):
    assert violations(OFFICE, TimeRange(start, end), NOW, IST) == expect


def test_24h_space_allows_midnight_crossing_and_inactive_is_reported():
    gpu = SpacePolicy(max_minutes=720, slot_minutes=60)
    assert violations(gpu, TimeRange(ist(22), ist(4, day=4)), NOW, IST) == []
    assert "this space is not accepting bookings" in violations(SpacePolicy(is_active=False), TimeRange(ist(10), ist(11)), NOW, IST)


def test_end_at_local_midnight_counts_as_same_day():
    late = SpacePolicy(open_minute=18 * 60, close_minute=1440)
    assert violations(late, TimeRange(ist(23), ist(0, day=4)), NOW, IST) == []


def test_build_slots_states_and_privacy():
    busy = [
        Busy(ist(10), ist(11), "confirmed", user_id=2, booking_id=50),  # someone else
        Busy(ist(12), ist(12, 30), "held", user_id=1, booking_id=51),  # my hold
        Busy(ist(13), ist(14), "confirmed", user_id=1, booking_id=52),  # mine
    ]
    slots = build_slots(date(2030, 6, 3), OFFICE, busy, now=ist(9, 30), tz=IST, me=1)
    by_time = {s["start"].astimezone(IST).strftime("%H:%M"): s for s in slots}
    assert len(slots) == 26  # 08:00-21:00 in 30-minute steps
    assert by_time["08:00"]["state"] == "past" and by_time["09:00"]["state"] == "past"  # 09:00 started before now (09:30)
    assert by_time["09:30"]["state"] == "free"
    assert by_time["10:00"]["state"] == by_time["10:30"]["state"] == "booked"
    assert "booking_id" not in by_time["10:00"]  # never leak other people's booking ids
    assert by_time["12:00"]["state"] == "mine_held" and by_time["12:00"]["booking_id"] == 51
    assert by_time["13:30"]["state"] == "mine"
    assert next_free(slots) == ist(9, 30)


def test_build_slots_full_day_and_no_free():
    gpu = SpacePolicy(slot_minutes=60)
    slots = build_slots(date(2030, 6, 5), gpu, [Busy(ist(0, day=5), ist(0, day=6), "confirmed", 9, 1)], now=NOW, tz=IST)
    assert len(slots) == 24 and {s["state"] for s in slots} == {"booked"}
    assert next_free(slots) is None
    assert slots[0]["start"] == ist(0, day=5) and slots[-1]["end"] == ist(0, day=6)
    assert slots[1]["start"] - slots[0]["start"] == timedelta(hours=1)
