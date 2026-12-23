"""Accounts: register, log in (with brute-force throttling), demo accounts, admin listing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.errors import Conflict, NotFound, TooBusy, Unauthorized, ValidationFailed
from app.security import hash_password, verify_password
from app.services.redis_client import RedisGateway

DEMO_MEMBER_EMAIL = "demo@slotguard.dev"
DEMO_ADMIN_EMAIL = "admin@slotguard.dev"
DEMO_PASSWORD = "slotguard-demo"
LOGIN_WINDOW_S = 15 * 60

_COLS = "id, email, name, role, is_demo, created_at, last_login_at"


@dataclass(slots=True)
class User:
    id: int
    email: str
    name: str
    role: str
    is_demo: bool = False
    created_at: datetime | None = None
    last_login_at: datetime | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _user(row) -> User:
    return User(**row._mapping)


def _clean_email(email: str) -> str:
    email = email.strip().lower()
    if "@" not in email or len(email) > 254 or email.startswith("@"):
        raise ValidationFailed("enter a valid email address")
    return email


class UserService:
    def __init__(self, engine: AsyncEngine, redis: RedisGateway | None = None, max_failures: int = 10) -> None:
        self.engine = engine
        self.redis = redis
        self.max_failures = max_failures

    async def register(self, email: str, name: str, password: str, *, role: str = "member", is_demo: bool = False) -> User:
        email = _clean_email(email)
        if len(password) < 8:
            raise ValidationFailed("password must be at least 8 characters")
        name = name.strip()
        if not name:
            raise ValidationFailed("name is required")
        try:
            async with self.engine.begin() as conn:
                row = (
                    await conn.execute(
                        text(
                            f"INSERT INTO users (email, name, password_hash, role, is_demo) VALUES (:e, :n, :h, :r, :d) RETURNING {_COLS}"
                        ),
                        {"e": email, "n": name[:80], "h": hash_password(password), "r": role, "d": is_demo},
                    )
                ).one()
        except IntegrityError as exc:  # users_email_lower: the database decides uniqueness, not a pre-check
            raise Conflict("an account with this email already exists") from exc
        return _user(row)

    async def authenticate(self, email: str, password: str) -> User:
        email = _clean_email(email)
        key = f"login:fail:{email}"
        failures = await self.redis.safe(lambda r: r.get(key)) if self.redis else None
        if failures is not None and int(failures) >= self.max_failures:
            raise TooBusy("too many failed sign-in attempts, try again in a few minutes", retry_after_s=60)
        async with self.engine.connect() as conn:
            row = (await conn.execute(text(f"SELECT {_COLS}, password_hash FROM users WHERE lower(email) = :e"), {"e": email})).first()
        if row is None or not verify_password(password, row.password_hash):
            if self.redis:

                async def _bump(r):
                    n = await r.incr(key)
                    if n == 1:
                        await r.expire(key, LOGIN_WINDOW_S)
                    return n

                await self.redis.safe(_bump)
            raise Unauthorized("wrong email or password")  # same message either way: no account enumeration
        await self.touch_login(row.id)
        if self.redis:
            await self.redis.safe(lambda r: r.delete(key))
        m = dict(row._mapping)
        m.pop("password_hash")
        return User(**m)

    async def touch_login(self, user_id: int) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("UPDATE users SET last_login_at = now() WHERE id = :i"), {"i": user_id})

    async def get(self, user_id: int) -> User:
        async with self.engine.connect() as conn:
            row = (await conn.execute(text(f"SELECT {_COLS} FROM users WHERE id = :i"), {"i": user_id})).first()
        if row is None:
            raise NotFound("user not found")
        return _user(row)

    async def by_email(self, email: str) -> User | None:
        async with self.engine.connect() as conn:
            row = (await conn.execute(text(f"SELECT {_COLS} FROM users WHERE lower(email) = :e"), {"e": email.lower()})).first()
        return _user(row) if row else None

    async def rename(self, user_id: int, name: str) -> User:
        name = name.strip()
        if not (1 <= len(name) <= 80):
            raise ValidationFailed("name must be 1-80 characters")
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(text(f"UPDATE users SET name = :n WHERE id = :i RETURNING {_COLS}"), {"n": name, "i": user_id})
            ).first()
        if row is None:
            raise NotFound("user not found")
        return _user(row)

    async def set_role(self, user_id: int, role: str) -> User:
        if role not in ("member", "admin"):
            raise ValidationFailed("role must be member or admin")
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(text(f"UPDATE users SET role = :r WHERE id = :i RETURNING {_COLS}"), {"r": role, "i": user_id})
            ).first()
        if row is None:
            raise NotFound("user not found")
        return _user(row)

    async def list_with_stats(self, limit: int = 200) -> list[dict]:
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT {", ".join("u." + c for c in _COLS.split(", "))},
                               count(b.id) FILTER (WHERE b.status = 'confirmed')                          AS confirmed,
                               count(b.id) FILTER (WHERE b.status = 'confirmed' AND lower(b.during) > now()) AS upcoming,
                               count(b.id) FILTER (WHERE b.status = 'cancelled')                          AS cancelled
                        FROM users u LEFT JOIN bookings b ON b.user_id = u.id
                        GROUP BY u.id ORDER BY u.id LIMIT :l
                        """
                    ),
                    {"l": limit},
                )
            ).all()
        return [dict(r._mapping) for r in rows]
