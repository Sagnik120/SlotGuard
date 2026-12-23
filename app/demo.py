"""Demo data: spaces, demo accounts and ~3 weeks of realistic bookings around today.

Idempotent and multi-replica safe: runs under a transaction-scoped advisory lock and only
inserts what is missing, so two API replicas starting together seed exactly once.
Bookings are inserted with ON CONFLICT DO NOTHING: the exclusion constraint itself
discards any generated booking that would overlap an earlier one.

    python -m app.demo            # seed (no-op if already seeded)
    python -m app.demo --reset    # drop product bookings and re-generate them around today
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.security import hash_password
from app.services.users import DEMO_ADMIN_EMAIL, DEMO_MEMBER_EMAIL, DEMO_PASSWORD

SEED_LOCK = 727_274_001

# name, kind, capacity, location, features, open, close (minutes; None = 24h), max_minutes, slot, description
SPACES: list[tuple] = [
    (
        "Everest Boardroom",
        "room",
        12,
        "Tower A · Floor 9",
        ["video_conf", "screen", "whiteboard"],
        480,
        1260,
        240,
        30,
        'The big room: 12 seats, dual 85" screens and a room-wide mic array. Ideal for leadership reviews and client calls.',
    ),
    (
        "Kaveri Meeting Room",
        "room",
        8,
        "Tower B · Floor 2",
        ["video_conf", "whiteboard"],
        480,
        1260,
        180,
        30,
        "Mid-size room with a camera bar and a wall-to-wall whiteboard.",
    ),
    (
        "Nilgiri Huddle",
        "room",
        4,
        "Tower A · Floor 4",
        ["screen", "whiteboard"],
        480,
        1260,
        120,
        30,
        "Four seats and a screen: stand-ups, pairing, quick syncs.",
    ),
    (
        "Sahyadri Training Hall",
        "room",
        30,
        "Tower B · Ground floor",
        ["projector", "microphone", "video_conf"],
        540,
        1140,
        480,
        60,
        "Classroom layout for workshops, onboarding and all-hands.",
    ),
    (
        "Phone Booth P1",
        "room",
        1,
        "Tower A · Floor 4",
        ["soundproof"],
        480,
        1320,
        60,
        15,
        "A sound-isolated booth for interviews and focused calls.",
    ),
    (
        "Focus Desk D-12",
        "desk",
        1,
        "Tower A · Floor 6 · Quiet zone",
        ["monitor", "standing_desk"],
        420,
        1320,
        600,
        60,
        'Height-adjustable desk with a 27" 4K monitor in the quiet zone.',
    ),
    (
        "Window Desk W-03",
        "desk",
        1,
        "Tower A · Floor 6",
        ["monitor", "window"],
        420,
        1320,
        600,
        60,
        'Corner desk with a view and a 27" monitor.',
    ),
    (
        "A100 Node gpu-01",
        "gpu",
        1,
        "Datacenter · Rack 3",
        ["a100_80gb", "nvlink"],
        None,
        None,
        720,
        60,
        "8x A100 80GB with NVLink. Book whole-node time for training runs.",
    ),
    (
        "A100 Node gpu-02",
        "gpu",
        1,
        "Datacenter · Rack 3",
        ["a100_80gb", "nvlink"],
        None,
        None,
        720,
        60,
        "8x A100 80GB with NVLink. Twin of gpu-01.",
    ),
    (
        "H100 Node gpu-07",
        "gpu",
        1,
        "Datacenter · Rack 5",
        ["h100", "nvlink", "infiniband"],
        None,
        None,
        480,
        60,
        "8x H100 with InfiniBand. The most contended box in the building.",
    ),
    (
        "Wet Lab Bench L-2",
        "lab_bench",
        1,
        "Research wing · Lab 2",
        ["fume_hood", "centrifuge"],
        480,
        1200,
        240,
        30,
        "Bench with fume hood access and a shared centrifuge.",
    ),
    (
        "Electronics Bench E-5",
        "lab_bench",
        1,
        "Maker lab",
        ["oscilloscope", "soldering"],
        540,
        1260,
        240,
        30,
        "Oscilloscope, bench supply and a soldering station.",
    ),
    (
        "Podcast Studio",
        "studio",
        3,
        "Tower B · Floor 3",
        ["microphone", "soundproof", "mixer"],
        540,
        1260,
        180,
        30,
        "Three-mic treated studio with a mixer and recording PC.",
    ),
    (
        "Camera Kit · Sony A7 IV",
        "equipment",
        1,
        "AV desk · Tower B",
        ["4k", "tripod", "lights"],
        480,
        1200,
        480,
        60,
        "Mirrorless 4K kit with tripod and two LED panels. Pick up at the AV desk.",
    ),
    (
        "Exam Hall A · Seat 01",
        "exam_seat",
        1,
        "Exam centre · Hall A",
        ["proctored"],
        540,
        1080,
        180,
        30,
        "Proctored seat for certification exams.",
    ),
    (
        "Exam Hall A · Seat 02",
        "exam_seat",
        1,
        "Exam centre · Hall A",
        ["proctored"],
        540,
        1080,
        180,
        30,
        "Proctored seat for certification exams.",
    ),
]

PEOPLE = [
    (DEMO_MEMBER_EMAIL, "Demo Member", "member"),
    (DEMO_ADMIN_EMAIL, "Demo Admin", "admin"),
    ("priya@slotguard.dev", "Priya Sharma", "member"),
    ("rahul@slotguard.dev", "Rahul Verma", "member"),
    ("meera@slotguard.dev", "Meera Iyer", "member"),
    ("kabir@slotguard.dev", "Kabir Singh", "member"),
    ("ananya@slotguard.dev", "Ananya Rao", "member"),
]

TITLES = {
    "room": ["Sprint planning", "Design review", "1:1", "Customer call", "Interview loop", "Roadmap sync", "Retro", "Hiring debrief"],
    "desk": ["Deep work", "Focus block", "Writing day"],
    "gpu": ["Fine-tune run", "Eval sweep", "Pre-training shard", "Hyper-param search"],
    "lab_bench": ["Assay prep", "PCB bring-up", "Sample prep"],
    "studio": ["Podcast ep. recording", "Voice-over", "Webinar"],
    "equipment": ["Product shoot", "Event coverage"],
    "exam_seat": ["AWS certification", "Internal assessment"],
}


async def _ensure_users(conn: AsyncConnection) -> dict[str, int]:
    pw = hash_password(DEMO_PASSWORD)
    ids: dict[str, int] = {}
    for email, name, role in PEOPLE:
        row = (await conn.execute(text("SELECT id FROM users WHERE lower(email) = :e"), {"e": email})).first()
        if row is None:
            row = (
                await conn.execute(
                    text("INSERT INTO users (email, name, password_hash, role, is_demo) VALUES (:e, :n, :h, :r, true) RETURNING id"),
                    {"e": email, "n": name, "h": pw, "r": role},
                )
            ).one()
        ids[email] = row.id
    return ids


async def _ensure_spaces(conn: AsyncConnection) -> list[dict]:
    have = (await conn.execute(text("SELECT count(*) FROM resources WHERE NOT internal"))).scalar_one()
    if have == 0:
        for name, kind, cap, loc, feats, o, c, mx, slot, desc in SPACES:
            await conn.execute(
                text(
                    "INSERT INTO resources (kind, name, capacity, location, features, open_minute, close_minute, max_minutes, slot_minutes, description) "
                    "VALUES (:k, :n, :c, :l, :f, :o, :cl, :m, :s, :d)"
                ),
                {"k": kind, "n": name, "c": cap, "l": loc, "f": feats, "o": o, "cl": c, "m": mx, "s": slot, "d": desc},
            )
    rows = (
        await conn.execute(
            text(
                "SELECT id, kind, open_minute, close_minute, max_minutes, slot_minutes FROM resources WHERE NOT internal AND is_active ORDER BY id"
            )
        )
    ).all()
    return [dict(r._mapping) for r in rows]


async def _generate_bookings(conn: AsyncConnection, spaces: list[dict], users: dict[str, int], tz: ZoneInfo, *, seed: int = 7) -> int:
    rnd = random.Random(seed)
    now = datetime.now(UTC)
    today = now.astimezone(tz).date()
    others = [uid for email, uid in users.items() if email not in (DEMO_MEMBER_EMAIL, DEMO_ADMIN_EMAIL)]
    member = users[DEMO_MEMBER_EMAIL]
    created = 0
    member_rows: list[int] = []
    for offset in range(-14, 11):
        day: date = today + timedelta(days=offset)
        weekend = day.isoweekday() >= 6
        for sp in spaces:
            o = sp["open_minute"] if sp["open_minute"] is not None else 0
            c = sp["close_minute"] if sp["close_minute"] is not None else 1440
            step = sp["slot_minutes"]
            busy_factor = {"gpu": 5, "room": 4, "desk": 2, "studio": 2}.get(sp["kind"], 1)
            n = rnd.randint(0, busy_factor) if not weekend else rnd.randint(0, 1)
            for _ in range(n):
                span = rnd.choice([1, 2, 2, 3, 4]) * step
                if sp["max_minutes"]:
                    span = min(span, sp["max_minutes"])
                last_start = c - span
                if last_start < o:
                    continue
                start_min = o + rnd.randrange(0, (last_start - o) // step + 1) * step
                start = datetime.combine(day, time(0), tzinfo=tz) + timedelta(minutes=start_min)
                end = start + timedelta(minutes=span)
                owner = member if rnd.random() < 0.12 else rnd.choice(others)
                status = "cancelled" if rnd.random() < 0.08 else "confirmed"
                created_at = start - timedelta(hours=rnd.randint(2, 96))
                if created_at > now:
                    created_at = now - timedelta(minutes=rnd.randint(5, 600))
                row = (
                    await conn.execute(
                        text(
                            "INSERT INTO bookings (resource_id, user_id, during, status, idem_key, request_hash, created_at, updated_at) "
                            "VALUES (:r, :u, tstzrange(:s, :e, '[)'), :st, :k, 'seed', :c, :c) "
                            "ON CONFLICT DO NOTHING RETURNING id"
                        ),
                        {
                            "r": sp["id"],
                            "u": owner,
                            "s": start,
                            "e": end,
                            "st": status,
                            "k": f"seed-{seed}-{created}-{rnd.random()}",
                            "c": created_at,
                        },
                    )
                ).first()
                if row is None:
                    continue  # the exclusion constraint discarded an overlapping candidate
                created += 1
                if rnd.random() < 0.7:
                    await conn.execute(
                        text("INSERT INTO booking_notes (booking_id, title) VALUES (:b, :t)"),
                        {"b": row.id, "t": rnd.choice(TITLES.get(sp["kind"], ["Booking"]))},
                    )
                if owner == member and status == "confirmed":
                    member_rows.append(row.id)
    # the demo member's history arrives through the same outbox -> notification pipeline
    for bid in member_rows:
        ob = (
            await conn.execute(
                text(
                    "INSERT INTO outbox (topic, aggregate_id, payload, created_at, published_at, attempts) "
                    "SELECT 'booking.confirmed', b.id, CAST(:p AS jsonb), b.created_at, b.created_at + interval '1 second', 1 "
                    "FROM bookings b WHERE b.id = :b RETURNING id, created_at"
                ),
                {"b": bid, "p": json.dumps({"booking_id": bid, "user_id": member, "seeded": True})},
            )
        ).one()
        await conn.execute(
            text("INSERT INTO notifications (booking_id, outbox_id, sent_at) VALUES (:b, :o, :t) ON CONFLICT DO NOTHING"),
            {"b": bid, "o": ob.id, "t": ob.created_at + timedelta(seconds=2)},
        )
    return created


async def seed(engine: AsyncEngine, tz_name: str) -> dict[str, int]:
    tz = ZoneInfo(tz_name)
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SEED_LOCK})
        users = await _ensure_users(conn)
        spaces = await _ensure_spaces(conn)
        existing = (
            await conn.execute(text("SELECT count(*) FROM bookings b JOIN resources r ON r.id = b.resource_id WHERE NOT r.internal"))
        ).scalar_one()
        made = 0 if existing else await _generate_bookings(conn, spaces, users, tz)
    return {"users": len(users), "spaces": len(spaces), "bookings_created": made}


async def reset(engine: AsyncEngine, tz_name: str) -> dict[str, int]:
    """Throw away product bookings (lab/benchmark rows untouched) and regenerate them around today."""
    tz = ZoneInfo(tz_name)
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SEED_LOCK})
        ids = (
            (await conn.execute(text("SELECT b.id FROM bookings b JOIN resources r ON r.id = b.resource_id WHERE NOT r.internal")))
            .scalars()
            .all()
        )
        if ids:
            await conn.execute(text("DELETE FROM notifications WHERE booking_id = ANY(:ids)"), {"ids": list(ids)})
            await conn.execute(text("DELETE FROM outbox WHERE aggregate_id = ANY(:ids)"), {"ids": list(ids)})
            await conn.execute(text("DELETE FROM bookings WHERE id = ANY(:ids)"), {"ids": list(ids)})
        users = await _ensure_users(conn)
        spaces = await _ensure_spaces(conn)
        made = await _generate_bookings(conn, spaces, users, tz, seed=random.randint(1, 10_000))
    return {"deleted": len(ids), "bookings_created": made}


async def _main() -> None:
    from app.config import get_settings
    from app.db.engine import make_engine

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()
    settings = get_settings()
    engine = make_engine(settings, pool_size=2)
    try:
        out = await (reset if args.reset else seed)(engine, settings.site_timezone)
        print(json.dumps(out))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
