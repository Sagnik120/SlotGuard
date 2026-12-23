"""Availability search: free gaps for one resource in a window.

SQL does the interval algebra with multiranges (PG14+):

    free = tstzmultirange(window) - range_agg(booked ranges clipped to window)

The GiST index behind the exclusion constraint serves `resource_id = :r AND during && :w`.

Cache-aside per (resource, UTC day), with a per-resource *generation* number:

    key = avail:v1:{resource}:{generation}:{day}

A write bumps the generation (INCR) after commit. Readers that computed a value from the
old snapshot can only write it under the *old* generation's key, which nobody reads any
more. That closes the classic cache-aside race (read old DB -> writer invalidates ->
reader sets stale value) without locks. TTL bounds memory; staleness = 0 for our own
writes, and <= TTL only for out-of-band DB edits.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import metrics
from app.domain import TimeRange
from app.errors import NotFound, ValidationFailed
from app.services.redis_client import RedisGateway

MAX_WINDOW = timedelta(days=31)

_FREE_SQL = text(
    """
    WITH win AS (SELECT tstzrange(:f, :t, '[)') AS w),
    busy AS (
      SELECT range_agg(b.during * win.w) AS m
      FROM bookings b, win
      WHERE b.resource_id = :r
        AND b.during && win.w
        AND (b.status = 'confirmed' OR (b.status = 'held' AND b.expires_at > now()))
    )
    SELECT lower(x) AS s, upper(x) AS e
    FROM win, busy,
         unnest(tstzmultirange(win.w) - coalesce(busy.m, '{}'::tstzmultirange)) AS x
    ORDER BY 1
    """
)


class AvailabilityService:
    def __init__(self, engine: AsyncEngine, redis: RedisGateway | None, ttl_s: int = 60) -> None:
        self.engine = engine
        self.redis = redis
        self.ttl_s = ttl_s

    async def free_slots(self, resource_id: int, window: TimeRange, *, use_cache: bool = True) -> list[tuple[datetime, datetime]]:
        if window.end - window.start > MAX_WINDOW:
            raise ValidationFailed("window may not exceed 31 days")
        await self._ensure_resource(resource_id)
        if not (use_cache and self.redis):
            return await self._query(resource_id, window.start, window.end)

        gen = await self.redis.safe(lambda r: r.get(f"avail:gen:{resource_id}"))
        gen = gen or "0"
        pieces: list[tuple[datetime, datetime]] = []
        for day in window.days():
            day_end = day + timedelta(days=1)
            key = f"avail:v1:{resource_id}:{gen}:{day.date().isoformat()}"
            cached = await self.redis.safe(lambda r, k=key: r.get(k))
            if cached is not None:
                metrics.CACHE_REQUESTS.labels("availability", "hit").inc()
                day_free = [(datetime.fromisoformat(s), datetime.fromisoformat(e)) for s, e in json.loads(cached)]
            else:
                metrics.CACHE_REQUESTS.labels("availability", "miss").inc()
                day_free = await self._query(resource_id, day, day_end)
                payload = json.dumps([(s.isoformat(), e.isoformat()) for s, e in day_free])
                await self.redis.safe(lambda r, k=key, p=payload: r.set(k, p, ex=self.ttl_s))
            pieces.extend(day_free)
        return clip_and_merge(pieces, window.start, window.end)

    async def invalidate(self, resource_id: int) -> None:
        if self.redis:
            await self.redis.safe(lambda r: r.incr(f"avail:gen:{resource_id}"))

    async def _ensure_resource(self, resource_id: int) -> None:
        async with self.engine.connect() as conn:
            if (await conn.execute(text("SELECT 1 FROM resources WHERE id = :r"), {"r": resource_id})).first() is None:
                raise NotFound(f"resource {resource_id} not found")

    async def _query(self, resource_id: int, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(_FREE_SQL, {"r": resource_id, "f": start, "t": end})).all()
        return [(r.s, r.e) for r in rows]


def clip_and_merge(pieces: list[tuple[datetime, datetime]], start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Clip per-day free intervals to the window and merge ones that touch at day boundaries."""
    clipped = sorted((max(s, start), min(e, end)) for s, e in pieces if s < end and e > start)
    merged: list[tuple[datetime, datetime]] = []
    for s, e in clipped:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged
