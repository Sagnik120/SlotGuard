"""Runtime configuration (12-factor: everything comes from env vars prefixed SLOTGUARD_)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SLOTGUARD_", env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard"
    redis_url: str = "redis://localhost:6379/0"

    # --- connection pool discipline (backpressure) -------------------------------------
    db_pool_size: int = 20
    db_max_overflow: int = 0  # never silently exceed the budget
    db_pool_timeout_s: float = 2.0  # fail fast -> 429 instead of hanging
    db_statement_timeout_ms: int = 5000
    db_lock_timeout_ms: int = 3000

    # --- booking strategies -------------------------------------------------------------
    default_strategy: str = "constraint"
    allow_strategy_header: bool = True  # X-Strategy for benchmarking
    optimistic_max_retries: int = 8
    serializable_max_retries: int = 8
    backoff_base_ms: float = 5.0
    backoff_cap_ms: float = 200.0
    # Widens the check-then-insert gap of the *naive* strategy so the race reproduces
    # deterministically in tests and demos (0 = real-world behaviour).
    naive_race_window_ms: int = 0

    # --- holds ----------------------------------------------------------------------------
    hold_ttl_s: int = 300
    sweeper_interval_s: float = 5.0
    sweeper_batch: int = 500

    # --- cache ----------------------------------------------------------------------------
    availability_cache_ttl_s: int = 60

    # --- admission control ----------------------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_capacity: int = 200  # burst size
    rate_limit_refill_per_s: float = 100.0  # sustained booking RPS admitted
    waiting_room_enabled: bool = False
    waiting_room_admit_per_s: int = 50
    admission_secret: str = Field(default="change-me-in-prod", repr=False)
    admission_token_ttl_s: int = 120

    # --- outbox ---------------------------------------------------------------------------
    outbox_batch: int = 100
    outbox_max_attempts: int = 5
    outbox_interval_s: float = 1.0

    # --- auth -----------------------------------------------------------------------------
    jwt_secret: str = Field(default="dev-only-jwt-secret-change-me", repr=False)
    jwt_ttl_s: int = 12 * 3600
    # Benchmark-only: accept a bare `X-User-Id` header instead of a bearer token, so k6 can
    # impersonate thousands of users without logging each one in. Never enable in public.
    allow_user_header: bool = False
    login_max_failures: int = 10  # per email per 15 minutes (Redis counter)

    # --- product ------------------------------------------------------------------------
    site_timezone: str = "Asia/Kolkata"  # opening hours and day grids are evaluated here
    demo_enabled: bool = True  # one-click demo member/admin accounts
    seed_demo_on_startup: bool = True  # idempotent: seeds spaces + demo users once
    runtime_config_ttl_s: float = 2.0  # how stale an admin switch may be on another replica

    # --- misc -----------------------------------------------------------------------------
    lab_enabled: bool = True  # /api/v1/lab/race live demo endpoint
    run_workers_in_api: bool = False  # handy for single-process demos
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
