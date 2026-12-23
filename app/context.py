"""Composition root: builds every dependency once per process and hangs it on app.state."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.services.admission import TokenBucket, WaitingRoom
from app.services.availability import AvailabilityService
from app.services.booking import BookingService
from app.services.holds import HoldService
from app.services.pools import SeatPoolService
from app.services.redis_client import RedisGateway
from app.strategies.base import BookingStrategy


@dataclass
class AppContext:
    settings: Settings
    engine: AsyncEngine
    redis: RedisGateway
    strategies: dict[str, BookingStrategy]
    availability: AvailabilityService
    bookings: BookingService
    holds: HoldService
    pools: SeatPoolService
    rate_limiter: TokenBucket
    waiting_room: WaitingRoom

    @classmethod
    def build(cls, settings: Settings, engine: AsyncEngine, redis: RedisGateway, strategies: dict[str, BookingStrategy]) -> AppContext:
        availability = AvailabilityService(engine, redis, settings.availability_cache_ttl_s)
        bookings = BookingService(engine, availability)
        return cls(
            settings=settings,
            engine=engine,
            redis=redis,
            strategies=strategies,
            availability=availability,
            bookings=bookings,
            holds=HoldService(engine, bookings, availability, redis, settings.hold_ttl_s),
            pools=SeatPoolService(engine),
            rate_limiter=TokenBucket(redis, settings.rate_limit_capacity, settings.rate_limit_refill_per_s),
            waiting_room=WaitingRoom(redis, settings.waiting_room_admit_per_s, settings.admission_secret, settings.admission_token_ttl_s),
        )
