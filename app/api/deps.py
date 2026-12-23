"""FastAPI dependencies: context, caller identity, idempotency key, strategy selection, admission."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from app.context import AppContext
from app.errors import AdmissionRequired, TooBusy, ValidationFailed
from app.strategies.base import BookingStrategy
from app.strategies.registry import pick


def ctx(request: Request) -> AppContext:
    return request.app.state.ctx


Ctx = Annotated[AppContext, Depends(ctx)]


def current_user(x_user_id: Annotated[int | None, Header(description="Caller id (stand-in for a verified JWT `sub`)")] = None) -> int:
    if x_user_id is None or x_user_id <= 0:
        raise ValidationFailed("X-User-Id header (positive integer) is required")
    return x_user_id


User = Annotated[int, Depends(current_user)]


def idempotency_key(idempotency_key: Annotated[str | None, Header()] = None) -> str:
    if not idempotency_key or not (1 <= len(idempotency_key) <= 128):
        raise ValidationFailed("Idempotency-Key header (1-128 chars) is required for booking writes")
    return idempotency_key


IdemKey = Annotated[str, Depends(idempotency_key)]


def strategy(
    c: Ctx, x_strategy: Annotated[str | None, Header(description="Benchmark only: override the booking strategy")] = None
) -> BookingStrategy:
    name = x_strategy if (x_strategy and c.settings.allow_strategy_header) else c.settings.default_strategy
    return pick(c.strategies, name)


Strategy = Annotated[BookingStrategy, Depends(strategy)]


async def admission(c: Ctx, user: User, x_admission_token: Annotated[str | None, Header()] = None) -> None:
    """Gate for booking writes: waiting-room token (if enabled), then the global token bucket."""
    if c.settings.waiting_room_enabled and await c.redis.ping():
        if not c.waiting_room.verify_token(x_admission_token, user):
            raise AdmissionRequired("join the waiting room first: POST /api/v1/queue/{event}/join")
    if c.settings.rate_limit_enabled:
        decision = await c.rate_limiter.take()
        if not decision.allowed:
            raise TooBusy("booking rate limit exceeded", retry_after_s=max(1, round(decision.retry_after_s + 0.5)))


Admitted = Depends(admission)
