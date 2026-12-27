"""Operator console queries: overview KPIs, analytics, conflict audit + resolution, outbox ops.

Everything here is read-mostly SQL over the same tables the product writes. Expensive
audits are bounded by the connection's statement_timeout and degrade to `null` instead
of failing the whole page.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.engine import pool_stats
from app.db.sql import AUDIT_SCOPE_LABEL, AUDIT_SCOPES, GUARDED, LAB, TABLES, TEMPORAL, audit_double_bookings
from app.errors import ValidationFailed
from app.services.redis_client import RedisGateway

log = logging.getLogger(__name__)

CONFLICTS_KEY = "stats:conflicts_prevented"
HOTSPOTS_KEY = "stats:contention"
LIVE = "('held','confirmed')"


async def record_conflict(redis: RedisGateway | None, resource_id: int) -> None:
    """A 409 the product returned: count it and remember which space was contested."""
    if redis is None:
        return

    async def _rec(r):
        pipe = r.pipeline(transaction=False)
        pipe.incr(CONFLICTS_KEY)
        pipe.zincrby(HOTSPOTS_KEY, 1, str(resource_id))
        return await pipe.execute()

    await redis.safe(_rec)


class AdminService:
    def __init__(self, engine: AsyncEngine, redis: RedisGateway, tz_name: str) -> None:
        self.engine = engine
        self.redis = redis
        self.tz = ZoneInfo(tz_name)

    # ------------------------------------------------------------------------- overview
    async def _audit(self, table: str, scope: str = "recent") -> int | None:
        try:
            async with self.engine.connect() as conn:
                if table == TEMPORAL and not (await conn.execute(text("SELECT to_regclass('public.bookings_temporal')"))).scalar():
                    return None
                return await audit_double_bookings(conn, table, scope=AUDIT_SCOPES[scope])
        except Exception:  # noqa: BLE001 - a slow audit (huge lab table) must not break the page
            log.warning("audit of %s failed or timed out", table)
            return None

    async def overview(self) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            k = (
                await conn.execute(
                    text(
                        """
                        SELECT
                          (SELECT count(*) FROM resources WHERE is_active AND NOT internal)                    AS spaces_active,
                          (SELECT count(*) FROM users)                                                       AS users,
                          count(*) FILTER (WHERE b.status = 'confirmed'
                              AND (lower(b.during) AT TIME ZONE :tz)::date = (now() AT TIME ZONE :tz)::date)  AS bookings_today,
                          count(*) FILTER (WHERE b.status = 'confirmed' AND lower(b.during) > now()
                              AND lower(b.during) < now() + interval '7 days')                               AS upcoming_7d,
                          count(*) FILTER (WHERE b.status = 'held' AND b.expires_at > now())                 AS active_holds,
                          count(*) FILTER (WHERE b.status = 'held' AND b.expires_at <= now())                AS stale_holds,
                          count(*) FILTER (WHERE b.status = 'confirmed')                                     AS confirmed_total,
                          count(*) FILTER (WHERE b.status = 'cancelled')                                     AS cancelled_total,
                          count(*) FILTER (WHERE b.status = 'expired')                                       AS expired_total,
                          count(*) FILTER (WHERE b.created_at > now() - interval '24 hours')                 AS created_24h
                        FROM bookings b JOIN resources r ON r.id = b.resource_id AND NOT r.internal
                        """
                    ),
                    {"tz": self.tz.key},
                )
            ).one()
            o = (
                await conn.execute(
                    text(
                        """
                        SELECT count(*) FILTER (WHERE published_at IS NULL AND dead_at IS NULL)              AS pending,
                               count(*) FILTER (WHERE dead_at IS NOT NULL)                                   AS dead,
                               count(*) FILTER (WHERE published_at > now() - interval '24 hours')            AS published_24h,
                               coalesce(extract(epoch FROM now() - min(created_at)
                                   FILTER (WHERE published_at IS NULL AND dead_at IS NULL)), 0)              AS oldest_pending_s,
                               (SELECT count(*) FROM notifications)                                          AS notifications_sent
                        FROM outbox
                        """
                    )
                )
            ).one()
        conflicts = await self.redis.safe(lambda r: r.get(CONFLICTS_KEY))
        redis_ok = await self.redis.ping()
        return {
            "kpis": dict(k._mapping),
            "outbox": {key: (round(float(v), 1) if key == "oldest_pending_s" else int(v)) for key, v in o._mapping.items()},
            "integrity": {
                "bookings": await self._audit(GUARDED),
                "bookings_temporal": await self._audit(TEMPORAL),
                "bookings_lab": await self._audit(LAB),
            },
            "conflicts_prevented": int(conflicts or 0),
            "infra": {"pool": pool_stats(self.engine), "redis": redis_ok, "redis_breaker": self.redis.breaker.state},
        }

    # ------------------------------------------------------------------------ analytics
    async def analytics(self, back_days: int = 14, fwd_days: int = 14) -> dict[str, Any]:
        now = datetime.now(UTC)
        win_from, win_to = now - timedelta(days=7), now + timedelta(days=7)
        p = {"tz": self.tz.key, "back": back_days, "fwd": fwd_days}
        async with self.engine.connect() as conn:
            daily = (
                await conn.execute(
                    text(
                        """
                        WITH days AS (
                          SELECT generate_series((now() AT TIME ZONE :tz)::date - CAST(:back AS int),
                                                 (now() AT TIME ZONE :tz)::date + CAST(:fwd AS int), interval '1 day')::date AS d
                        ),
                        b AS (
                          SELECT (lower(b.during) AT TIME ZONE :tz)::date AS d, b.status,
                                 extract(epoch FROM upper(b.during) - lower(b.during)) / 3600.0 AS hours
                          FROM bookings b JOIN resources r ON r.id = b.resource_id AND NOT r.internal
                          WHERE lower(b.during) >= now() - make_interval(days => CAST(:back AS int) + 1)
                            AND lower(b.during) <  now() + make_interval(days => CAST(:fwd AS int) + 1)
                        )
                        SELECT days.d AS day,
                               count(b.d) FILTER (WHERE b.status = 'confirmed')                AS confirmed,
                               count(b.d) FILTER (WHERE b.status IN ('cancelled','expired'))  AS cancelled,
                               coalesce(sum(b.hours) FILTER (WHERE b.status = 'confirmed'), 0) AS hours
                        FROM days LEFT JOIN b ON b.d = days.d
                        GROUP BY days.d ORDER BY days.d
                        """
                    ),
                    p,
                )
            ).all()
            heat = (
                await conn.execute(
                    text(
                        """
                        SELECT extract(isodow FROM lower(b.during) AT TIME ZONE :tz)::int AS dow,
                               extract(hour   FROM lower(b.during) AT TIME ZONE :tz)::int AS hour,
                               count(*) AS n
                        FROM bookings b JOIN resources r ON r.id = b.resource_id AND NOT r.internal
                        WHERE b.status = 'confirmed' AND lower(b.during) > now() - interval '30 days'
                          AND lower(b.during) < now() + interval '14 days'
                        GROUP BY 1, 2
                        """
                    ),
                    {"tz": self.tz.key},
                )
            ).all()
            spaces = (
                await conn.execute(
                    text(
                        """
                        SELECT r.id, r.name, r.kind, r.open_minute, r.close_minute, count(b.id) AS bookings,
                               coalesce(sum(extract(epoch FROM upper(b.during * win.w) - lower(b.during * win.w))) / 60.0, 0) AS booked_min
                        FROM resources r
                        CROSS JOIN (SELECT tstzrange(:f, :t, '[)') AS w) win
                        LEFT JOIN bookings b ON b.resource_id = r.id AND b.status = 'confirmed' AND b.during && win.w
                        WHERE NOT r.internal AND r.is_active
                        GROUP BY r.id ORDER BY booked_min DESC
                        """
                    ),
                    {"f": win_from, "t": win_to},
                )
            ).all()
            mix = (
                await conn.execute(
                    text(
                        """
                        SELECT r.kind, count(*) FILTER (WHERE b.status = 'confirmed') AS confirmed,
                               avg(extract(epoch FROM upper(b.during) - lower(b.during)) / 60.0) FILTER (WHERE b.status = 'confirmed') AS avg_min,
                               avg(extract(epoch FROM lower(b.during) - b.created_at) / 3600.0)
                                   FILTER (WHERE b.status = 'confirmed' AND lower(b.during) > b.created_at) AS lead_h,
                               count(*) FILTER (WHERE b.status = 'cancelled')::float / greatest(count(*), 1) AS cancel_rate
                        FROM bookings b JOIN resources r ON r.id = b.resource_id AND NOT r.internal
                        GROUP BY r.kind ORDER BY confirmed DESC
                        """
                    )
                )
            ).all()
        utilization = []
        for s in spaces:
            per_day = (s.close_minute - s.open_minute) if s.open_minute is not None and s.close_minute is not None else 1440
            open_min = per_day * 14
            utilization.append(
                {
                    "id": s.id,
                    "name": s.name,
                    "kind": s.kind,
                    "bookings": s.bookings,
                    "booked_hours": round(float(s.booked_min) / 60, 1),
                    "utilization_pct": round(100 * float(s.booked_min) / open_min, 1) if open_min else 0.0,
                }
            )
        return {
            "timezone": self.tz.key,
            "daily": [{"day": r.day, "confirmed": r.confirmed, "cancelled": r.cancelled, "hours": round(float(r.hours), 1)} for r in daily],
            "heatmap": [{"dow": r.dow, "hour": r.hour, "n": r.n} for r in heat],
            "utilization": utilization,
            "by_kind": [
                {
                    "kind": r.kind,
                    "confirmed": r.confirmed,
                    "avg_minutes": round(float(r.avg_min or 0), 1),
                    "lead_hours": round(float(r.lead_h or 0), 1),
                    "cancel_rate": round(float(r.cancel_rate or 0), 3),
                }
                for r in mix
            ],
        }

    # ------------------------------------------------------------------------ conflicts
    def _conflict_table(self, table: str) -> str:
        if table not in TABLES:
            raise ValidationFailed("unknown table", details={"tables": sorted(TABLES)})
        return table

    async def conflicts(self, table: str = LAB, limit: int = 200) -> dict[str, Any]:
        t = self._conflict_table(table)
        if t == TEMPORAL:
            async with self.engine.connect() as conn:
                if not (await conn.execute(text("SELECT to_regclass('public.bookings_temporal')"))).scalar():
                    return {"table": t, "total_pairs": 0, "pairs": [], "resources_affected": 0}
        status_col = "a.status" if t != TEMPORAL else "'confirmed'"
        live_a = f"a.status IN {LIVE}" if t != TEMPORAL else "true"
        live_b = f"b.status IN {LIVE}" if t != TEMPORAL else "true"
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT a.id AS a_id, b.id AS b_id, a.resource_id, r.name AS space_name,
                               lower(a.during) AS a_start, upper(a.during) AS a_end, a.user_id AS a_user, a.created_at AS a_created,
                               lower(b.during) AS b_start, upper(b.during) AS b_end, b.user_id AS b_user, b.created_at AS b_created,
                               {status_col} AS status
                        FROM {t} a JOIN {t} b
                          ON a.resource_id = b.resource_id AND a.id < b.id AND a.during && b.during AND {live_a} AND {live_b}
                        JOIN resources r ON r.id = a.resource_id
                        WHERE a.resource_id IN ({AUDIT_SCOPES["recent"]})
                        ORDER BY a.resource_id, a.id, b.id
                        LIMIT :l
                        """
                    ),
                    {"l": limit},
                )
            ).all()
        total = await self._audit(t)
        return {
            "table": t,
            "total_pairs": total,
            "resources_affected": len({r.resource_id for r in rows}),
            "scope": AUDIT_SCOPE_LABEL,
            "pairs": [dict(r._mapping) for r in rows],
        }

    async def resolve_conflicts(self, table: str, actor_id: int, *, cancel_ids: list[int] | None = None) -> dict[str, Any]:
        """First-come-first-served repair: per space, keep the earliest-committed live booking of
        every overlapping cluster (greedy by created_at, id) and cancel the rest. Or cancel the
        exact rows an operator picked. One transaction; written to the audit log.
        """
        t = self._conflict_table(table)
        if t == TEMPORAL:
            raise ValidationFailed("the temporal table cannot hold overlaps (its primary key forbids them)")
        async with self.engine.begin() as conn:
            if cancel_ids:
                losers = list(dict.fromkeys(cancel_ids))
            else:
                rows = (
                    await conn.execute(
                        text(
                            f"""
                            SELECT id, resource_id, during FROM {t}
                            WHERE status IN {LIVE} AND resource_id IN (
                              SELECT a.resource_id FROM {t} a JOIN {t} b
                                ON a.resource_id = b.resource_id AND a.id < b.id AND a.during && b.during
                               AND a.status IN {LIVE} AND b.status IN {LIVE}
                             WHERE a.resource_id IN ({AUDIT_SCOPES["recent"]}))
                            ORDER BY resource_id, created_at, id
                            FOR UPDATE
                            """
                        )
                    )
                ).all()
                kept: dict[int, list] = {}
                losers = []
                for r in rows:
                    keep = kept.setdefault(r.resource_id, [])
                    if any(k.lower < r.during.upper and r.during.lower < k.upper for k in keep):
                        losers.append(r.id)
                    else:
                        keep.append(r.during)
            done = []
            if losers:
                done = (
                    (
                        await conn.execute(
                            text(
                                f"UPDATE {t} SET status = 'cancelled', updated_at = now() WHERE id = ANY(:ids) AND status IN {LIVE} RETURNING id"
                            ),
                            {"ids": losers},
                        )
                    )
                    .scalars()
                    .all()
                )
            await conn.execute(
                text("INSERT INTO audit_log (actor_id, action, target, details) VALUES (:a, 'conflicts.resolve', :t, CAST(:d AS jsonb))"),
                {
                    "a": actor_id,
                    "t": t,
                    "d": json.dumps({"policy": "manual" if cancel_ids else "first_come_first_served", "cancelled": done}),
                },
            )
        return {"table": t, "cancelled": list(done), "remaining_pairs": await self._audit(t), "scope": AUDIT_SCOPE_LABEL}

    async def hotspots(self, limit: int = 10) -> list[dict[str, Any]]:
        raw = await self.redis.safe(lambda r: r.zrevrange(HOTSPOTS_KEY, 0, limit - 1, withscores=True)) or []
        if not raw:
            return []
        ids = [int(m) for m, _ in raw]
        async with self.engine.connect() as conn:
            names = {
                r.id: r for r in (await conn.execute(text("SELECT id, name, kind FROM resources WHERE id = ANY(:ids)"), {"ids": ids})).all()
            }
        return [
            {
                "resource_id": int(m),
                "name": names[int(m)].name if int(m) in names else f"#{m}",
                "kind": names[int(m)].kind if int(m) in names else None,
                "conflicts": int(sc),
            }
            for m, sc in raw
        ]

    # ---------------------------------------------------------------------------- lists
    async def bookings(
        self,
        *,
        status: str | None = None,
        q: str | None = None,
        resource_id: int | None = None,
        when: str = "all",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT b.id, b.resource_id, r.name AS space_name, r.kind AS space_kind, b.user_id, u.email, u.name AS user_name,
                   lower(b.during) AS start, upper(b.during) AS "end", b.status, b.created_at, b.expires_at, n.title
            FROM bookings b JOIN resources r ON r.id = b.resource_id AND NOT r.internal
            LEFT JOIN users u ON u.id = b.user_id
            LEFT JOIN booking_notes n ON n.booking_id = b.id
            WHERE true
        """
        params: dict[str, Any] = {"l": limit}
        if status:
            sql += " AND b.status = :st"
            params["st"] = status
        if resource_id:
            sql += " AND b.resource_id = :r"
            params["r"] = resource_id
        if q:
            sql += " AND (u.email ILIKE :q OR u.name ILIKE :q OR r.name ILIKE :q OR n.title ILIKE :q)"
            params["q"] = f"%{q.strip()}%"
        if when == "upcoming":
            sql += " AND upper(b.during) > now()"
        elif when == "past":
            sql += " AND upper(b.during) <= now()"
        sql += " ORDER BY lower(b.during) DESC, b.id DESC LIMIT :l"
        async with self.engine.connect() as conn:
            return [dict(r._mapping) for r in (await conn.execute(text(sql), params)).all()]

    async def holds(self) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT b.id, b.resource_id, r.name AS space_name, b.user_id, u.email, lower(b.during) AS start,
                               upper(b.during) AS "end", b.expires_at, b.created_at,
                               greatest(0, extract(epoch FROM b.expires_at - now()))::int AS seconds_left
                        FROM bookings b JOIN resources r ON r.id = b.resource_id LEFT JOIN users u ON u.id = b.user_id
                        WHERE b.status = 'held' ORDER BY b.expires_at LIMIT 200
                        """
                    )
                )
            ).all()
        return [dict(r._mapping) for r in rows]

    async def outbox(self, status: str = "all", limit: int = 100) -> dict[str, Any]:
        where = {
            "pending": "published_at IS NULL AND dead_at IS NULL",
            "published": "published_at IS NOT NULL",
            "dead": "dead_at IS NOT NULL",
            "all": "true",
        }.get(status)
        if where is None:
            raise ValidationFailed("status must be pending, published, dead or all")
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"SELECT id, topic, aggregate_id, payload, created_at, published_at, attempts, next_attempt_at, last_error, dead_at "
                        f"FROM outbox WHERE {where} ORDER BY id DESC LIMIT :l"
                    ),
                    {"l": limit},
                )
            ).all()
            counts = (
                await conn.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE published_at IS NULL AND dead_at IS NULL) AS pending, "
                        "count(*) FILTER (WHERE published_at IS NOT NULL) AS published, count(*) FILTER (WHERE dead_at IS NOT NULL) AS dead, "
                        "count(*) AS total FROM outbox"
                    )
                )
            ).one()
            topics = (await conn.execute(text("SELECT topic, count(*) AS n FROM outbox GROUP BY topic ORDER BY n DESC"))).all()
        return {
            "counts": dict(counts._mapping),
            "topics": {r.topic: r.n for r in topics},
            "events": [dict(r._mapping) for r in rows],
        }

    async def retry_dead(self, actor_id: int, outbox_id: int | None = None) -> int:
        async with self.engine.begin() as conn:
            sql = "UPDATE outbox SET dead_at = NULL, attempts = 0, next_attempt_at = now(), last_error = NULL WHERE dead_at IS NOT NULL"
            params: dict[str, Any] = {}
            if outbox_id is not None:
                sql += " AND id = :i"
                params["i"] = outbox_id
            ids = (await conn.execute(text(sql + " RETURNING id"), params)).scalars().all()
            await conn.execute(
                text(
                    "INSERT INTO audit_log (actor_id, action, target, details) VALUES (:a, 'outbox.requeue', 'outbox', CAST(:d AS jsonb))"
                ),
                {"a": actor_id, "d": json.dumps({"ids": list(ids)})},
            )
        return len(ids)

    async def audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT a.id, a.actor_id, u.email AS actor_email, u.name AS actor_name, a.action, a.target, a.details, a.created_at "
                        "FROM audit_log a LEFT JOIN users u ON u.id = a.actor_id ORDER BY a.id DESC LIMIT :l"
                    ),
                    {"l": limit},
                )
            ).all()
        return [dict(r._mapping) for r in rows]

    async def log(self, actor_id: int | None, action: str, target: str, details: dict[str, Any] | None = None) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO audit_log (actor_id, action, target, details) VALUES (:a, :ac, :t, CAST(:d AS jsonb))"),
                {"a": actor_id, "ac": action, "t": target, "d": json.dumps(details or {}, default=str)},
            )
