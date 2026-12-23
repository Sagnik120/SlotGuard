"""Alembic env: async engine, URL taken from SLOTGUARD_DATABASE_URL (never from alembic.ini)."""

from __future__ import annotations

import asyncio
import os

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings

config = context.config


def _url() -> str:
    return config.attributes.get("url") or os.environ.get("SLOTGUARD_DATABASE_URL") or get_settings().database_url


def _run(sync_conn) -> None:
    context.configure(connection=sync_conn, target_metadata=None, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


async def _main() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_run)
        await conn.commit()
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_main())
