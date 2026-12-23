"""Shared fixtures.

Integration / concurrency / property tests need a real PostgreSQL (>=16; 18 for the
temporal-PK strategy) and Redis. Point them at throwaway instances:

    SLOTGUARD_TEST_DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/slotguard_test
    SLOTGUARD_TEST_REDIS_URL=redis://localhost:6379/15

If the database is unreachable those tests are SKIPPED (unit tests still run).
The schema is (re)built once per session with Alembic, i.e. the real migration is tested too.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings

TEST_DB = os.environ.get("SLOTGUARD_TEST_DATABASE_URL", "postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard_test")
TEST_REDIS = os.environ.get("SLOTGUARD_TEST_REDIS_URL", "redis://localhost:6379/15")

TABLES = (
    "booking_notes, bookings, bookings_lab, outbox, notifications, seat_claims, seat_pools, resources, users, runtime_config, audit_log"
)


async def _db_reachable() -> bool:
    eng = create_async_engine(TEST_DB)
    try:
        async with eng.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        await eng.dispose()


_reachable: bool | None = None


def db_available() -> bool:
    global _reachable
    if _reachable is None:
        _reachable = asyncio.run(_db_reachable())
    return _reachable


def pytest_collection_modifyitems(config, items):
    needs_db = ("integration", "concurrency", "property_db")
    for item in items:
        if any(m in item.keywords for m in needs_db) and not db_available():
            item.add_marker(pytest.mark.skip(reason=f"PostgreSQL not reachable at {TEST_DB}"))


@pytest.fixture(scope="session")
def migrated() -> str:
    """Drop everything and run the real Alembic migration once per test session."""
    if not db_available():
        pytest.skip("database not reachable")
    from alembic import command
    from alembic.config import Config

    async def _reset():
        eng = create_async_engine(TEST_DB)
        async with eng.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await eng.dispose()

    asyncio.run(_reset())
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    cfg.attributes["url"] = TEST_DB
    command.upgrade(cfg, "head")
    return TEST_DB


def make_settings(**overrides) -> Settings:
    base = dict(
        database_url=TEST_DB,
        redis_url=TEST_REDIS,
        db_pool_size=40,
        db_pool_timeout_s=5.0,
        rate_limit_enabled=False,
        waiting_room_enabled=False,
        hold_ttl_s=300,
        log_level="WARNING",
        allow_user_header=True,  # most tests speak X-User-Id; auth tests use real tokens
        seed_demo_on_startup=False,
        runtime_config_ttl_s=0.0,  # admin switches visible immediately inside a test
        jwt_secret="test-secret",
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
async def engine(migrated) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(TEST_DB, pool_size=60, max_overflow=0)
    async with eng.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
        if (await conn.execute(text("SELECT to_regclass('public.bookings_temporal')"))).scalar():
            await conn.execute(text("TRUNCATE bookings_temporal RESTART IDENTITY"))
    yield eng
    await eng.dispose()


@pytest.fixture
async def redis_gw():
    from app.services.redis_client import RedisGateway

    gw = RedisGateway(TEST_REDIS, socket_timeout=1.0)
    await gw.client.flushdb()
    yield gw
    await gw.close()


async def _client_for(settings: Settings) -> AsyncIterator[tuple[AsyncClient, object]]:
    from app.main import create_app

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        await app.state.ctx.redis.client.flushdb()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, app


@pytest.fixture
async def client(engine, settings):
    async for c, _app in _client_for(settings):
        yield c


@pytest.fixture
def client_factory(engine):
    """Build a client with custom settings: `async with client_factory(rate_limit_enabled=True) as (c, app)`."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _factory(**overrides):
        gen = _client_for(make_settings(**overrides))
        pair = await gen.__anext__()
        try:
            yield pair
        finally:
            await gen.aclose()

    return _factory


async def make_resource(engine: AsyncEngine, kind: str = "gpu", name: str = "r") -> int:
    async with engine.begin() as conn:
        return int(
            (
                await conn.execute(text("INSERT INTO resources (kind, name) VALUES (:k, :n) RETURNING id"), {"k": kind, "n": name})
            ).scalar_one()
        )


def token_for(user_id: int, role: str = "member", name: str = "Test", secret: str = "test-secret") -> str:
    from app.security import encode_token

    return encode_token({"sub": str(user_id), "role": role, "name": name}, secret, 3600)


def auth(user_id: int, role: str = "member") -> dict[str, str]:
    return {"Authorization": f"Bearer {token_for(user_id, role)}"}


ADMIN = auth(999_001, "admin")


async def make_space(engine: AsyncEngine, **cols) -> int:
    """A catalog space with booking rules (make_resource creates a rule-free one)."""
    base = {"kind": "room", "name": "Room", "open_minute": None, "close_minute": None, "max_minutes": None, "slot_minutes": 30}
    base.update(cols)
    keys = ", ".join(base)
    vals = ", ".join(f":{k}" for k in base)
    async with engine.begin() as conn:
        return int((await conn.execute(text(f"INSERT INTO resources ({keys}) VALUES ({vals}) RETURNING id"), base)).scalar_one())
