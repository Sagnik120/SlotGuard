"""Request/response contracts (Pydantic v2). Additive evolution only within /v1."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.domain import Booking

Kind = Literal["room", "desk", "gpu", "lab_bench", "exam_seat", "studio", "equipment"]


class ResourceIn(BaseModel):
    kind: Kind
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
    title: str | None = Field(default=None, max_length=120, description="Shown on the member's booking list")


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
    title: str | None = Field(default=None, max_length=120)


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
    arena: Literal["lab", "production"] = Field(
        default="lab",
        description="lab: the strategy alone on bookings_lab (no constraint). production: the same strategy on bookings, "
        "where the exclusion constraint is the backstop.",
    )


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
    table: str = ""
    caught_by_db: int = 0


class StrategyOut(BaseModel):
    name: str
    table: str
    correct: bool
    description: str


# ============================================================================ product layer
class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class DemoIn(BaseModel):
    role: Literal["member", "admin"] = "member"


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: str
    is_demo: bool = False
    created_at: datetime | None = None
    last_login_at: datetime | None = None


class TokenOut(BaseModel):
    token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class SpaceOut(BaseModel):
    id: int
    kind: str
    name: str
    capacity: int
    description: str
    location: str
    features: list[str]
    open_minute: int | None
    close_minute: int | None
    max_minutes: int | None
    slot_minutes: int
    is_active: bool
    next_free_at: datetime | None = None
    free_now: bool | None = None
    busy_today_pct: int | None = None


class SpaceIn(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=200)
    capacity: int = Field(default=1, ge=1, le=10_000)
    description: str = Field(default="", max_length=2000)
    location: str = Field(default="", max_length=200)
    features: list[str] = Field(default_factory=list, max_length=20)
    open_minute: int | None = Field(default=None, ge=0, le=1439)
    close_minute: int | None = Field(default=None, ge=1, le=1440)
    max_minutes: int | None = Field(default=None, ge=15, le=10_080)
    slot_minutes: Literal[15, 30, 60] = 30
    is_active: bool = True


class SpacePatch(BaseModel):
    kind: Kind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    capacity: int | None = Field(default=None, ge=1, le=10_000)
    description: str | None = Field(default=None, max_length=2000)
    location: str | None = Field(default=None, max_length=200)
    features: list[str] | None = Field(default=None, max_length=20)
    open_minute: int | None = Field(default=None, ge=0, le=1439)
    close_minute: int | None = Field(default=None, ge=1, le=1440)
    max_minutes: int | None = Field(default=None, ge=15, le=10_080)
    slot_minutes: Literal[15, 30, 60] | None = None
    is_active: bool | None = None


class SlotOut(BaseModel):
    start: datetime
    end: datetime
    state: Literal["free", "booked", "held", "mine", "mine_held", "past"]
    booking_id: int | None = None


class ScheduleOut(BaseModel):
    space: SpaceOut
    date: date
    timezone: str
    slots: list[SlotOut]


class MyBookingOut(BaseModel):
    id: int
    resource_id: int
    start: datetime
    end: datetime
    status: str
    created_at: datetime | None = None
    expires_at: datetime | None = None
    title: str | None = None
    space_name: str
    space_kind: str
    location: str


class RescheduleIn(BaseModel):
    start: AwareDatetime
    end: AwareDatetime


class InboxItem(BaseModel):
    id: int
    topic: str
    created_at: datetime
    published_at: datetime | None
    delivered_at: datetime | None
    dead_at: datetime | None
    attempts: int
    booking_id: int
    start: datetime
    end: datetime
    space_name: str
    title: str | None = None
    payload: dict = Field(default_factory=dict)


class ConfigPatch(BaseModel):
    production_strategy: str | None = None
    rate_limit_enabled: bool | None = None
    waiting_room_enabled: bool | None = None
    bookings_frozen: bool | None = None
    hold_ttl_s: int | None = None


class ResolveIn(BaseModel):
    table: Literal["bookings_lab", "bookings"] = "bookings_lab"
    cancel_ids: list[int] | None = Field(default=None, max_length=1000)


class RoleIn(BaseModel):
    role: Literal["member", "admin"]


class AdminCancelIn(BaseModel):
    reason: str = Field(default="", max_length=200)
