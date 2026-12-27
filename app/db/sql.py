"""Shared SQL helpers: SQLSTATE extraction, row mapping, common statements.

Raw SQL (via SQLAlchemy `text`) is deliberate: the whole point of this repo is to
show exactly which statements run inside which transaction.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.domain import Booking, BookingRequest

# PostgreSQL SQLSTATE codes we act on
UNIQUE_VIOLATION = "23505"
EXCLUSION_VIOLATION = "23P01"
SERIALIZATION_FAILURE = "40001"
DEADLOCK_DETECTED = "40P01"
LOCK_NOT_AVAILABLE = "55P03"
QUERY_CANCELED = "57014"

# Tables a strategy may write to. Whitelisted because table names cannot be bind params.
GUARDED = "bookings"  # has the EXCLUDE USING gist constraint (production table)
LAB = "bookings_lab"  # identical, but NO constraint: app-level strategies prove themselves
TEMPORAL = "bookings_temporal"  # PG18: PRIMARY KEY (resource_id, during WITHOUT OVERLAPS)
TABLES = frozenset({GUARDED, LAB, TEMPORAL})


def sqlstate(exc: BaseException) -> str | None:
    """Dig the SQLSTATE out of SQLAlchemy -> asyncpg adapter -> asyncpg exception chain."""
    cur: BaseException | None = exc
    seen = 0
    while cur is not None and seen < 6:
        for attr in ("sqlstate", "pgcode"):
            code = getattr(cur, attr, None)
            if isinstance(code, str) and len(code) == 5:
                return code
        cur = getattr(cur, "orig", None) or cur.__cause__
        seen += 1
    return None


def constraint_name(exc: BaseException) -> str | None:
    cur: BaseException | None = exc
    seen = 0
    while cur is not None and seen < 6:
        name = getattr(cur, "constraint_name", None)
        if name:
            return name
        cur = getattr(cur, "orig", None) or cur.__cause__
        seen += 1
    return None


def is_sqlstate(exc: BaseException, *codes: str) -> bool:
    return isinstance(exc, DBAPIError) and sqlstate(exc) in codes


def _check(table: str) -> str:
    if table not in TABLES:
        raise ValueError(f"unknown bookings table {table!r}")
    return table


def row_to_booking(row: Any) -> Booking:
    m = row._mapping
    return Booking(
        id=m["id"],
        resource_id=m["resource_id"],
        user_id=m["user_id"],
        start=m["start"],
        end=m["end"],
        status=m["status"],
        idem_key=m["idem_key"],
        created_at=m.get("created_at"),
        expires_at=m.get("expires_at"),
    )


def _cols(table: str) -> str:
    extra = ", expires_at" if table != TEMPORAL else ", NULL::timestamptz AS expires_at"
    return f'id, resource_id, user_id, lower(during) AS "start", upper(during) AS "end", status, idem_key, created_at{extra}'


async def find_by_idem(conn: AsyncConnection, table: str, user_id: int, idem_key: str) -> tuple[Booking, str] | None:
    t = _check(table)
    row = (
        await conn.execute(
            text(f"SELECT {_cols(t)}, request_hash FROM {t} WHERE user_id = :u AND idem_key = :k"),
            {"u": user_id, "k": idem_key},
        )
    ).first()
    if row is None:
        return None
    return row_to_booking(row), row._mapping["request_hash"]


async def overlap_exists(conn: AsyncConnection, table: str, resource_id: int, start: datetime, end: datetime) -> bool:
    t = _check(table)
    row = (
        await conn.execute(
            text(
                f"SELECT 1 FROM {t} WHERE resource_id = :r AND during && tstzrange(:s, :e, '[)') AND status IN ('held','confirmed') LIMIT 1"
            ),
            {"r": resource_id, "s": start, "e": end},
        )
    ).first()
    return row is not None


async def insert_booking(
    conn: AsyncConnection,
    table: str,
    req: BookingRequest,
    *,
    status: str = "confirmed",
    expires_at: datetime | None = None,
) -> Booking:
    t = _check(table)
    params: dict[str, Any] = {
        "r": req.resource_id,
        "u": req.user_id,
        "s": req.during.start,
        "e": req.during.end,
        "st": status,
        "k": req.idem_key,
        "h": req.fingerprint(),
    }
    if t == TEMPORAL:
        sql = (
            f"INSERT INTO {t} (resource_id, user_id, during, status, idem_key, request_hash) "
            "VALUES (:r, :u, tstzrange(:s, :e, '[)'), :st, :k, :h) "
            f"RETURNING {_cols(t)}"
        )
    else:
        params["x"] = expires_at
        sql = (
            f"INSERT INTO {t} (resource_id, user_id, during, status, idem_key, request_hash, expires_at) "
            "VALUES (:r, :u, tstzrange(:s, :e, '[)'), :st, :k, :h, :x) "
            f"RETURNING {_cols(t)}"
        )
    row = (await conn.execute(text(sql), params)).one()
    booking = row_to_booking(row)
    if t == GUARDED and status == "confirmed":
        await enqueue_outbox(conn, "booking.confirmed", booking)
    return booking


async def enqueue_outbox(conn: AsyncConnection, topic: str, booking: Booking) -> None:
    """Written in the SAME transaction as the booking: either both commit or neither does."""
    await conn.execute(
        text("INSERT INTO outbox (topic, aggregate_id, payload) VALUES (:t, :a, CAST(:p AS jsonb))"),
        {
            "t": topic,
            "a": booking.id,
            "p": json.dumps(
                {
                    "booking_id": booking.id,
                    "resource_id": booking.resource_id,
                    "user_id": booking.user_id,
                    "start": booking.start.isoformat(),
                    "end": booking.end.isoformat(),
                }
            ),
        },
    )


# Holds past their expiry that the sweeper has not reached yet still occupy the slot.
# Expire the overlapping ones lazily, in the same transaction as the booking, so a stale
# hold never blocks a real booking (the sweeper then only does background housekeeping).
LAZY_EXPIRE = text(
    "UPDATE bookings SET status = 'expired', updated_at = now() "
    "WHERE resource_id = :r AND during && tstzrange(:s, :e, '[)') "
    "AND status = 'held' AND expires_at <= now()"
)


AUDIT_SQL = """
SELECT count(*) FROM {t} a JOIN {t} b
  ON a.resource_id = b.resource_id AND a.id < b.id
 AND a.during && b.during
 AND a.status IN ('held','confirmed') AND b.status IN ('held','confirmed')
"""


# Interactive audits (admin console, landing page) must answer in milliseconds even after
# `make seed` has put 5M benchmark rows in the tables: the self-join costs one index probe per
# row. They therefore check member spaces plus the most recent race/benchmark resources. The
# full-table audit is bench/audit.sql (and `make audit`).
RECENT_RESOURCES = 200
AUDIT_SCOPES = {
    "public": "SELECT id FROM resources WHERE NOT internal",
    "recent": f"SELECT id FROM resources WHERE NOT internal UNION (SELECT id FROM resources ORDER BY id DESC LIMIT {RECENT_RESOURCES})",
}
AUDIT_SCOPE_LABEL = f"member spaces + the {RECENT_RESOURCES} most recent race/benchmark resources"


async def audit_double_bookings(conn: AsyncConnection, table: str, resource_ids: list[int] | None = None, scope: str | None = None) -> int:
    """The headline metric: number of overlapping live booking pairs. Must be 0."""
    t = _check(table)
    sql = AUDIT_SQL.format(t=t)
    params: dict[str, Any] = {}
    if resource_ids is not None:
        sql += " AND a.resource_id = ANY(:ids)"
        params["ids"] = resource_ids
    if scope:  # a trusted, constant subquery from AUDIT_SCOPES (never user input)
        sql += f" AND a.resource_id IN ({scope})"
    return int((await conn.execute(text(sql), params)).scalar_one())
