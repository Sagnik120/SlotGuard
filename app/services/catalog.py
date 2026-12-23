"""The space catalog: listing with live "free now / next free" badges, day schedules, rules.

The list view computes badges for every space from ONE query (all live bookings for the
listed spaces over the next two local days), not one query per card.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.domain import TimeRange
from app.errors import NotFound, ValidationFailed
from app.policy import Busy, SpacePolicy, build_slots, day_bounds, next_free, violations

KINDS = {
    "room": "Meeting room",
    "desk": "Focus desk",
    "gpu": "GPU node",
    "lab_bench": "Lab bench",
    "exam_seat": "Exam seat",
    "studio": "Studio",
    "equipment": "Equipment",
}

SPACE_COLS = (
    "id, kind, name, capacity, version, description, location, features, open_minute, close_minute, "
    "max_minutes, slot_minutes, is_active, internal"
)

_LIVE_BUSY = text(
    """
    SELECT id, resource_id, user_id, lower(during) AS s, upper(during) AS e, status
    FROM bookings
    WHERE resource_id = ANY(:ids) AND during && tstzrange(:f, :t, '[)')
      AND (status = 'confirmed' OR (status = 'held' AND expires_at > now()))
    ORDER BY lower(during)
    """
)


def policy_of(row: dict[str, Any]) -> SpacePolicy:
    return SpacePolicy(
        is_active=row["is_active"],
        open_minute=row["open_minute"],
        close_minute=row["close_minute"],
        max_minutes=row["max_minutes"],
        slot_minutes=row["slot_minutes"],
    )


class CatalogService:
    def __init__(self, engine: AsyncEngine, tz_name: str) -> None:
        self.engine = engine
        self.tz = ZoneInfo(tz_name)

    def today(self, now: datetime | None = None) -> date:
        return (now or datetime.now(UTC)).astimezone(self.tz).date()

    # --------------------------------------------------------------------------- reads
    async def get(self, space_id: int) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            row = (await conn.execute(text(f"SELECT {SPACE_COLS} FROM resources WHERE id = :i"), {"i": space_id})).first()
        if row is None:
            raise NotFound(f"space {space_id} not found")
        return dict(row._mapping)

    async def list(
        self,
        *,
        kind: str | None = None,
        q: str | None = None,
        feature: str | None = None,
        min_capacity: int | None = None,
        include_inactive: bool = False,
        with_badges: bool = True,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        sql = f"SELECT {SPACE_COLS} FROM resources WHERE NOT internal"
        params: dict[str, Any] = {}
        if not include_inactive:
            sql += " AND is_active"
        if kind:
            sql += " AND kind = :k"
            params["k"] = kind
        if q:
            sql += " AND (name ILIKE :q OR location ILIKE :q OR description ILIKE :q)"
            params["q"] = f"%{q.strip()}%"
        if feature:
            sql += " AND :f = ANY(features)"
            params["f"] = feature
        if min_capacity:
            sql += " AND capacity >= :c"
            params["c"] = min_capacity
        sql += " ORDER BY kind, name LIMIT 500"
        async with self.engine.connect() as conn:
            spaces = [dict(r._mapping) for r in (await conn.execute(text(sql), params)).all()]
        if with_badges and spaces:
            await self._badges(spaces, now or datetime.now(UTC))
        return spaces

    async def _badges(self, spaces: list[dict[str, Any]], now: datetime) -> None:
        today = self.today(now)
        start, _ = day_bounds(today, self.tz)
        _, end = day_bounds(today + timedelta(days=1), self.tz)
        busy = await self._busy([s["id"] for s in spaces], start, end)
        for s in spaces:
            pol = policy_of(s)
            mine = busy.get(s["id"], [])
            today_slots = build_slots(today, pol, mine, now=now, tz=self.tz)
            slots = today_slots + build_slots(today + timedelta(days=1), pol, mine, now=now, tz=self.tz)
            s["next_free_at"] = next_free(slots)
            # "free now" = the very next bookable slot (starting within one slot length) is open
            soon = now + timedelta(minutes=pol.slot_minutes)
            s["free_now"] = any(sl["state"] == "free" and sl["start"] <= soon for sl in today_slots)
            bookable = [sl for sl in today_slots if sl["state"] != "past"]
            taken = sum(1 for sl in bookable if sl["state"] != "free")
            s["busy_today_pct"] = round(100 * taken / len(bookable)) if bookable else 100

    async def _busy(self, ids: list[int], start: datetime, end: datetime) -> dict[int, list[Busy]]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(_LIVE_BUSY, {"ids": ids, "f": start, "t": end})).all()
        out: dict[int, list[Busy]] = {}
        for r in rows:
            out.setdefault(r.resource_id, []).append(Busy(r.s, r.e, r.status, r.user_id, r.id))
        return out

    async def schedule(self, space_id: int, day: date, *, me: int | None = None, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        space = await self.get(space_id)
        if space["internal"]:
            raise NotFound(f"space {space_id} not found")
        start, end = day_bounds(day, self.tz)
        busy = (await self._busy([space_id], start, end)).get(space_id, [])
        slots = build_slots(day, policy_of(space), busy, now=now, tz=self.tz, me=me)
        return {"space": space, "date": day, "timezone": self.tz.key, "slots": slots}

    # --------------------------------------------------------------------------- rules
    async def check_bookable(self, space_id: int, rng: TimeRange, *, now: datetime | None = None) -> dict[str, Any]:
        space = await self.get(space_id)
        if space["internal"]:
            return space  # lab / benchmark rows carry no business rules
        problems = violations(policy_of(space), rng, now or datetime.now(UTC), self.tz)
        if problems:
            raise ValidationFailed(problems[0], details={"rules": problems, "space_id": space_id})
        return space

    # --------------------------------------------------------------------------- admin
    async def create(self, data: dict[str, Any]) -> dict[str, Any]:
        cols = [k for k in data if k in _WRITABLE]
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(f"INSERT INTO resources ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) RETURNING {SPACE_COLS}"),
                    {c: data[c] for c in cols},
                )
            ).one()
        return dict(row._mapping)

    async def update(self, space_id: int, data: dict[str, Any]) -> dict[str, Any]:
        cols = [k for k in data if k in _WRITABLE]
        if not cols:
            return await self.get(space_id)
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        f"UPDATE resources SET {', '.join(f'{c} = :{c}' for c in cols)} WHERE id = :id AND NOT internal RETURNING {SPACE_COLS}"
                    ),
                    {c: data[c] for c in cols} | {"id": space_id},
                )
            ).first()
        if row is None:
            raise NotFound(f"space {space_id} not found")
        return dict(row._mapping)


# Column names are whitelisted here: they are interpolated into SQL, values are bound.
_WRITABLE = frozenset(
    {
        "kind",
        "name",
        "capacity",
        "description",
        "location",
        "features",
        "open_minute",
        "close_minute",
        "max_minutes",
        "slot_minutes",
        "is_active",
    }
)
