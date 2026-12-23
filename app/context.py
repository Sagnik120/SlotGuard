"""Composition root: builds every dependency once per process and hangs it on app.state."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.services.admin import AdminService
from app.services.admission import TokenBucket, WaitingRoom
from app.services.availability import AvailabilityService
from app.services.booking import BookingService
from app.services.catalog import CatalogService
from app.services.holds import HoldService
from app.services.pools import SeatPoolService
from app.services.redis_client import RedisGateway
from app.services.runtime import RuntimeConfig
from app.services.users import UserService
from app.strategies.base import BookingStrategy
from app.strategies.registry import build_production_strategies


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
    production: dict[str, BookingStrategy]
    users: UserService
    runtime: RuntimeConfig
    catalog: CatalogService
    admin: AdminService
    lab_limiter: TokenBucket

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
            production=build_production_strategies(settings),
            users=UserService(engine, redis, settings.login_max_failures),
            runtime=RuntimeConfig(engine, settings),
            catalog=CatalogService(engine, settings.site_timezone),
            admin=AdminService(engine, redis, settings.site_timezone),
            # the public race demo writes to the database: keep anonymous visitors to a trickle
            lab_limiter=TokenBucket(redis, capacity=6, refill_per_s=0.5, key="rl:lab"),
        )
