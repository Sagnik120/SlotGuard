"""Async engine with an explicit, bounded pool.

Pool discipline is a correctness-of-service concern: with max_overflow=0 and a short
pool_timeout, a burst of 2,000 clients against 20 connections turns into fast
`429 TOO_BUSY` responses instead of thousands of hung requests piling up in memory.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings


def make_engine(settings: Settings, *, pool_size: int | None = None) -> AsyncEngine:
    return create_async_engine(
        settings.database_url,
        pool_size=pool_size or settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_s,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={
            "server_settings": {
                "application_name": "slotguard",
                "statement_timeout": str(settings.db_statement_timeout_ms),
                "lock_timeout": str(settings.db_lock_timeout_ms),
                "idle_in_transaction_session_timeout": "15000",
            }
        },
    )


def pool_stats(engine: AsyncEngine) -> dict[str, int]:
    pool = engine.pool
    try:
        return {
            "size": pool.size(),  # type: ignore[attr-defined]
            "checked_out": pool.checkedout(),  # type: ignore[attr-defined]
            "overflow": pool.overflow(),  # type: ignore[attr-defined]
        }
    except AttributeError:  # NullPool etc.
        return {"size": 0, "checked_out": 0, "overflow": 0}
