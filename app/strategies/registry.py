"""Strategy registries.

* ``build_strategies``: the *lab* set. Each app-level strategy writes to ``bookings_lab``
  (no constraint) so its own correctness is measured. Selected per request with
  ``X-Strategy`` (benchmarks, race lab).
* ``build_production_strategies``: what real users book through. Every app-level
  strategy runs against ``bookings``, where the exclusion constraint is the backstop. An
  admin picks one at runtime (runtime_config ``production_strategy``).
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db.sql import GUARDED
from app.errors import ValidationFailed
from app.strategies.base import BookingStrategy
from app.strategies.constraint import ConstraintStrategy
from app.strategies.naive import NaiveStrategy
from app.strategies.optimistic import OptimisticStrategy
from app.strategies.pessimistic import AdvisoryLockStrategy, PessimisticStrategy
from app.strategies.serializable import SerializableStrategy
from app.strategies.temporal import TemporalPKStrategy


def build_strategies(settings: Settings, *, temporal_available: bool = True) -> dict[str, BookingStrategy]:
    strategies: list[BookingStrategy] = [
        NaiveStrategy(race_window_ms=settings.naive_race_window_ms),
        PessimisticStrategy(),
        AdvisoryLockStrategy(),
        OptimisticStrategy(settings.optimistic_max_retries, settings.backoff_base_ms, settings.backoff_cap_ms),
        ConstraintStrategy(),
        SerializableStrategy(settings.serializable_max_retries, settings.backoff_base_ms, settings.backoff_cap_ms),
    ]
    if temporal_available:
        strategies.append(TemporalPKStrategy())
    return {s.name: s for s in strategies}


PRODUCTION_CHOICES = ("constraint", "pessimistic", "pessimistic_advisory", "optimistic", "serializable", "naive")


def build_production_strategies(settings: Settings) -> dict[str, BookingStrategy]:
    strategies: list[BookingStrategy] = [
        ConstraintStrategy(),
        PessimisticStrategy(table=GUARDED),
        AdvisoryLockStrategy(table=GUARDED),
        OptimisticStrategy(settings.optimistic_max_retries, settings.backoff_base_ms, settings.backoff_cap_ms, table=GUARDED),
        SerializableStrategy(settings.serializable_max_retries, settings.backoff_base_ms, settings.backoff_cap_ms, table=GUARDED),
        NaiveStrategy(race_window_ms=settings.naive_race_window_ms, table=GUARDED),
    ]
    return {s.name: s for s in strategies}


async def temporal_table_exists(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        return bool((await conn.execute(text("SELECT to_regclass('public.bookings_temporal') IS NOT NULL"))).scalar())


def pick(strategies: dict[str, BookingStrategy], name: str) -> BookingStrategy:
    try:
        return strategies[name]
    except KeyError:
        raise ValidationFailed(f"unknown strategy {name!r}", details={"available": sorted(strategies)}) from None
