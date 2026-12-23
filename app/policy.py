"""Booking rules and the day grid: pure functions, no I/O, unit-tested in isolation.

Rules are evaluated in the site timezone (opening hours are wall-clock times there).
They are *business* rules (hours, max length, no past bookings). They are checked before
the strategy runs, so a rejected request never takes a lock or touches the GiST index.
Overlap itself is NOT a rule here: the database decides that.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.domain import TimeRange

PAST_GRACE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class SpacePolicy:
    is_active: bool = True
    open_minute: int | None = None  # minutes after local midnight; None = 24h
    close_minute: int | None = None
    max_minutes: int | None = None
    slot_minutes: int = 30

    @property
    def has_hours(self) -> bool:
        return self.open_minute is not None and self.close_minute is not None


def _hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def violations(policy: SpacePolicy, rng: TimeRange, now: datetime, tz: ZoneInfo) -> list[str]:
    """Every rule the request breaks (empty list = allowed)."""
    out: list[str] = []
    if not policy.is_active:
        out.append("this space is not accepting bookings")
    if rng.start < now - PAST_GRACE:
        out.append("cannot book a time in the past")
    minutes = (rng.end - rng.start).total_seconds() / 60
    if policy.max_minutes is not None and minutes > policy.max_minutes:
        out.append(f"bookings here are limited to {policy.max_minutes} minutes")
    if policy.has_hours:
        ls, le = rng.start.astimezone(tz), rng.end.astimezone(tz)
        start_min = ls.hour * 60 + ls.minute
        # an end at exactly local midnight belongs to the previous day (minute 1440)
        end_min = 1440 if (le.time() == time(0) and le.date() > ls.date()) else le.hour * 60 + le.minute
        same_day = le.date() == ls.date() or (le.time() == time(0) and le.date() == ls.date() + timedelta(days=1))
        if not same_day or start_min < policy.open_minute or end_min > policy.close_minute:
            out.append(f"open {_hhmm(policy.open_minute)}-{_hhmm(policy.close_minute)} ({tz.key})")
    return out


@dataclass(frozen=True, slots=True)
class Busy:
    start: datetime
    end: datetime
    status: str  # 'confirmed' | 'held'
    user_id: int
    booking_id: int


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), tzinfo=tz)
    return start, datetime.combine(day + timedelta(days=1), time(0), tzinfo=tz)


def build_slots(day: date, policy: SpacePolicy, busy: list[Busy], *, now: datetime, tz: ZoneInfo, me: int | None = None) -> list[dict]:
    """The bookable grid for one local day.

    state: free | booked | held | mine | mine_held | past
    `booking_id` is only exposed for the caller's own bookings (never leak who holds what).
    """
    day_start, _ = day_bounds(day, tz)
    open_m = policy.open_minute if policy.has_hours else 0
    close_m = policy.close_minute if policy.has_hours else 1440
    step = timedelta(minutes=policy.slot_minutes)
    slots: list[dict] = []
    t = day_start + timedelta(minutes=open_m)
    end_of_day = day_start + timedelta(minutes=close_m)
    while t + step <= end_of_day:
        s, e = t, t + step
        hit = next((b for b in busy if b.start < e and s < b.end), None)
        if hit is not None:
            mine = me is not None and hit.user_id == me
            if hit.status == "held":
                state = "mine_held" if mine else "held"
            else:
                state = "mine" if mine else "booked"
        elif s < now - PAST_GRACE:  # a slot already under way can no longer be booked
            state = "past"
        else:
            state = "free"
        slot = {"start": s, "end": e, "state": state}
        if hit is not None and me is not None and hit.user_id == me:
            slot["booking_id"] = hit.booking_id
        slots.append(slot)
        t = e
    return slots


def next_free(slots: list[dict]) -> datetime | None:
    return next((s["start"] for s in slots if s["state"] == "free"), None)
