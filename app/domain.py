"""Pure domain types: no I/O here, so they are trivially unit-testable."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from app.errors import ValidationFailed

MAX_BOOKING = timedelta(days=7)


class BookingStatus(StrEnum):
    HELD = "held"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class Outcome(StrEnum):
    CREATED = "created"
    REPLAYED = "replayed"  # idempotent retry returned the original booking
    CONFLICT = "conflict"  # slot taken
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class TimeRange:
    """Half-open interval [start, end), the same semantics as tstzrange(start, end, '[)')."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValidationFailed("timestamps must be timezone-aware (ISO-8601 with offset)")
        if self.end <= self.start:
            raise ValidationFailed("end must be after start", details={"start": self.start.isoformat(), "end": self.end.isoformat()})
        if self.end - self.start > MAX_BOOKING:
            raise ValidationFailed("a single booking may not exceed 7 days")

    def overlaps(self, other: TimeRange) -> bool:
        # [a,b) && [c,d)  <=>  a < d AND c < b   (touching ranges do NOT overlap)
        return self.start < other.end and other.start < self.end

    def days(self) -> list[datetime]:
        """UTC day buckets this range touches (used for cache keys / invalidation)."""
        d = self.start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        last = (self.end - timedelta(microseconds=1)).astimezone(UTC)
        out = []
        while d <= last:
            out.append(d)
            d += timedelta(days=1)
        return out


@dataclass(slots=True)
class BookingRequest:
    user_id: int
    resource_id: int
    during: TimeRange
    idem_key: str

    def fingerprint(self) -> str:
        """Hash of the request body. Same key + different body => client bug, reject with 422."""
        raw = json.dumps(
            {"r": self.resource_id, "s": self.during.start.isoformat(), "e": self.during.end.isoformat()},
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:32]


@dataclass(slots=True)
class Booking:
    id: int
    resource_id: int
    user_id: int
    start: datetime
    end: datetime
    status: str
    idem_key: str
    created_at: datetime | None = None
    expires_at: datetime | None = None


@dataclass(slots=True)
class BookingResult:
    outcome: Outcome
    booking: Booking | None = None
    retries: int = 0
    strategy: str = ""
    detail: str = ""
    extra: dict = field(default_factory=dict)
