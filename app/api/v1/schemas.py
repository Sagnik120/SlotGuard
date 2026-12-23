"""Request/response contracts (Pydantic v2). Additive evolution only within /v1."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.domain import Booking


class ResourceIn(BaseModel):
    kind: Literal["gpu", "exam_seat", "lab_bench"]
    name: str = Field(min_length=1, max_length=200)
    capacity: int = Field(default=1, ge=1, le=10_000)


class ResourceOut(BaseModel):
    id: int
    kind: str
    name: str
    capacity: int
    version: int


class ResourcePage(BaseModel):
    items: list[ResourceOut]
    next_cursor: int | None


class BookingIn(BaseModel):
    resource_id: int = Field(gt=0)
    start: AwareDatetime
    end: AwareDatetime


class BookingOut(BaseModel):
    id: int
    resource_id: int
    user_id: int
    start: datetime
    end: datetime
    status: str
    created_at: datetime | None = None
    expires_at: datetime | None = None
    strategy: str | None = None
    retries: int | None = None

    @classmethod
    def of(cls, b: Booking, *, strategy: str | None = None, retries: int | None = None) -> BookingOut:
        return cls(
            id=b.id,
            resource_id=b.resource_id,
            user_id=b.user_id,
            start=b.start,
            end=b.end,
            status=b.status,
            created_at=b.created_at,
            expires_at=b.expires_at,
            strategy=strategy,
            retries=retries,
        )


class BookingPage(BaseModel):
    items: list[BookingOut]
    next_cursor: str | None


class BatchItem(BaseModel):
    resource_id: int = Field(gt=0)
    start: AwareDatetime
    end: AwareDatetime


class BatchIn(BaseModel):
    items: list[BatchItem] = Field(min_length=1, max_length=10)


class FreeSlot(BaseModel):
    start: datetime
    end: datetime


class AvailabilityOut(BaseModel):
    resource_id: int
    window_start: datetime
    window_end: datetime
    free: list[FreeSlot]


class HoldStatusOut(BaseModel):
    hold: BookingOut
    seconds_left: int
    source: Literal["redis", "postgres"]


class TicketOut(BaseModel):
    event: str
    ticket: int
    position: int
    admitted: bool
    admission_token: str | None = None
    eta_seconds: float | None = None
    degraded: bool = False


class PoolIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    capacity: int = Field(ge=1, le=100_000)


class PoolOut(BaseModel):
    id: int
    name: str
    capacity: int
    booked: int
    replayed: bool | None = None


class RaceIn(BaseModel):
    strategy: str = "naive"
    contenders: int = Field(default=20, ge=2, le=100)
    race_window_ms: int = Field(default=50, ge=0, le=500)


class RaceOut(BaseModel):
    strategy: str
    contenders: int
    created: int
    conflicts: int
    errors: int
    double_bookings: int
    retries: int
    elapsed_ms: float
    resource_id: int
    correct: bool
    outcomes: dict[str, int]


class StrategyOut(BaseModel):
    name: str
    table: str
    correct: bool
    description: str
