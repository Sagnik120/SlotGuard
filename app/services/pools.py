"""Capacity > 1, the anonymous-counter alternative (e.g. "any of the 40 seats in Hall A").

    UPDATE seat_pools SET booked = booked + 1 WHERE id = :p AND booked < capacity

An atomic conditional update: the row lock serializes claimers and the WHERE is
re-checked after waiting, so `booked` can never exceed `capacity` (the CHECK constraint
is a second line of defense). Faster than per-seat rows (one row, no GiST probe), but
anonymous: no seat choice. Per-seat resources + exclusion constraint give seat choice.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.errors import NotFound, SlotTaken


class _SoldOut(Exception):
    pass


class SeatPoolService:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def create(self, name: str, capacity: int) -> dict:
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text("INSERT INTO seat_pools (name, capacity) VALUES (:n, :c) RETURNING id, name, capacity, booked"),
                    {"n": name, "c": capacity},
                )
            ).one()
        return dict(row._mapping)

    async def claim(self, pool_id: int, user_id: int) -> dict:
        try:
            async with self.engine.begin() as conn:
                inserted = (
                    await conn.execute(
                        text("INSERT INTO seat_claims (pool_id, user_id) VALUES (:p, :u) ON CONFLICT DO NOTHING RETURNING 1"),
                        {"p": pool_id, "u": user_id},
                    )
                ).first()
                if inserted is None:  # already claimed: idempotent success
                    row = (
                        await conn.execute(text("SELECT id, name, capacity, booked FROM seat_pools WHERE id = :p"), {"p": pool_id})
                    ).one()
                    return dict(row._mapping) | {"replayed": True}
                row = (
                    await conn.execute(
                        text(
                            "UPDATE seat_pools SET booked = booked + 1 WHERE id = :p AND booked < capacity "
                            "RETURNING id, name, capacity, booked"
                        ),
                        {"p": pool_id},
                    )
                ).first()
                if row is None:
                    raise _SoldOut()  # roll back the claim row too
            return dict(row._mapping) | {"replayed": False}
        except _SoldOut:
            raise SlotTaken("pool is full") from None
        except Exception as exc:  # FK violation -> unknown pool
            if "seat_claims_pool_id_fkey" in str(exc):
                raise NotFound(f"pool {pool_id} not found") from None
            raise
