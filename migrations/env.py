"""Alembic env: async engine, URL taken from SLOTGUARD_DATABASE_URL (never from alembic.ini)."""

from __future__ import annotations

import asyncio
import os

from alembic import context
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings

config = context.config

# Several replicas run `alembic upgrade head` at boot. A session-level advisory lock makes them
# take turns: the first migrates, the rest wake up, see the schema is at head and do nothing.
MIGRATION_LOCK_KEY = 727_274_001


def _url() -> str:
    return config.attributes.get("url") or os.environ.get("SLOTGUARD_DATABASE_URL") or get_settings().database_url


def _run(sync_conn) -> None:
    context.configure(connection=sync_conn, target_metadata=None, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


async def _main() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
        await conn.commit()  # end the implicit tx; the session-level lock survives commits
        try:
            await conn.run_sync(_run)
            await conn.commit()
        finally:
            await conn.rollback()
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK_KEY})
            await conn.commit()
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_main())
