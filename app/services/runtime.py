"""Runtime switches an admin can flip without a redeploy.

Stored in Postgres (`runtime_config`), read through a tiny per-process TTL cache, so with
N API replicas a change is visible everywhere within `runtime_config_ttl_s` (2 s by
default) and the hot path costs no query most of the time. Defaults come from the env.
Every change is written to `audit_log` in the same transaction.
"""

from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.errors import ValidationFailed
from app.strategies.registry import PRODUCTION_CHOICES

SPEC: dict[str, tuple[type, str]] = {
    "production_strategy": (str, "Concurrency strategy for member bookings (the exclusion constraint is always the backstop)"),
    "rate_limit_enabled": (bool, "Global token bucket on booking writes (Redis + Lua)"),
    "waiting_room_enabled": (bool, "Virtual FIFO waiting room before booking (for registration-opening spikes)"),
    "bookings_frozen": (bool, "Maintenance mode: reads keep working, every booking write returns 503"),
    "hold_ttl_s": (int, "How long a hold reserves a slot before the sweeper releases it"),
}


def defaults(settings: Settings) -> dict[str, Any]:
    strategy = settings.default_strategy if settings.default_strategy in PRODUCTION_CHOICES else "constraint"
    return {
        "production_strategy": strategy,
        "rate_limit_enabled": settings.rate_limit_enabled,
        "waiting_room_enabled": settings.waiting_room_enabled,
        "bookings_frozen": False,
        "hold_ttl_s": settings.hold_ttl_s,
    }


def validate(changes: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if key not in SPEC:
            raise ValidationFailed(f"unknown setting {key!r}", details={"known": sorted(SPEC)})
        typ = SPEC[key][0]
        if typ is bool and not isinstance(value, bool):
            raise ValidationFailed(f"{key} must be true or false")
        if typ is int and (isinstance(value, bool) or not isinstance(value, int)):
            raise ValidationFailed(f"{key} must be an integer")
        if typ is str and not isinstance(value, str):
            raise ValidationFailed(f"{key} must be a string")
        if key == "production_strategy" and value not in PRODUCTION_CHOICES:
            raise ValidationFailed("unknown strategy", details={"available": list(PRODUCTION_CHOICES)})
        if key == "hold_ttl_s" and not (30 <= value <= 3600):
            raise ValidationFailed("hold_ttl_s must be between 30 and 3600 seconds")
        out[key] = value
    return out


class RuntimeConfig:
    def __init__(self, engine: AsyncEngine, settings: Settings) -> None:
        self.engine = engine
        self.settings = settings
        self.ttl_s = settings.runtime_config_ttl_s
        self._cache: dict[str, Any] | None = None
        self._loaded_at = 0.0

    async def get(self) -> dict[str, Any]:
        if self._cache is not None and time.monotonic() - self._loaded_at < self.ttl_s:
            return self._cache
        values = defaults(self.settings)
        try:
            async with self.engine.connect() as conn:
                rows = (await conn.execute(text("SELECT key, value FROM runtime_config"))).all()
            for r in rows:
                if r.key in SPEC:
                    values[r.key] = r.value
        except Exception:  # noqa: BLE001 - config read must never take bookings down; fall back to env
            if self._cache is not None:
                return self._cache
        self._cache, self._loaded_at = values, time.monotonic()
        return values

    async def describe(self) -> list[dict[str, Any]]:
        values = await self.get()
        base = defaults(self.settings)
        return [{"key": k, "value": values[k], "default": base[k], "type": SPEC[k][0].__name__, "description": SPEC[k][1]} for k in SPEC]

    async def update(self, changes: dict[str, Any], actor_id: int | None) -> dict[str, Any]:
        clean = validate(changes)
        if not clean:
            return await self.get()
        before = await self.get()
        async with self.engine.begin() as conn:
            for key, value in clean.items():
                await conn.execute(
                    text(
                        "INSERT INTO runtime_config (key, value, updated_by) VALUES (:k, CAST(:v AS jsonb), :a) "
                        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now(), updated_by = EXCLUDED.updated_by"
                    ),
                    {"k": key, "v": json.dumps(value), "a": actor_id},
                )
            await conn.execute(
                text(
                    "INSERT INTO audit_log (actor_id, action, target, details) VALUES (:a, 'config.update', 'runtime_config', CAST(:d AS jsonb))"
                ),
                {"a": actor_id, "d": json.dumps({k: {"from": before.get(k), "to": v} for k, v in clean.items()})},
            )
        self._cache = None  # this replica sees it immediately; others within ttl_s
        return await self.get()
