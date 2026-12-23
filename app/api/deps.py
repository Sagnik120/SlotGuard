"""FastAPI dependencies: context, caller identity + role, idempotency key, strategy, admission."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request

from app.context import AppContext
from app.errors import AdmissionRequired, Forbidden, TooBusy, Unauthorized, Unavailable, ValidationFailed
from app.security import InvalidToken, decode_token
from app.strategies.base import BookingStrategy
from app.strategies.registry import pick


def ctx(request: Request) -> AppContext:
    return request.app.state.ctx


Ctx = Annotated[AppContext, Depends(ctx)]


@dataclass(frozen=True, slots=True)
class Principal:
    id: int
    role: str = "member"
    name: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _principal_or_none(
    c: Ctx,
    authorization: Annotated[str | None, Header(description="`Bearer <token>` from /api/v1/auth/login")] = None,
    x_user_id: Annotated[int | None, Header(description="Benchmark mode only (SLOTGUARD_ALLOW_USER_HEADER=true)")] = None,
) -> Principal | None:
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise Unauthorized("Authorization header must be `Bearer <token>`")
        try:
            claims = decode_token(token, c.settings.jwt_secret)
        except InvalidToken as exc:
            raise Unauthorized(f"invalid token: {exc}") from None
        return Principal(id=int(claims["sub"]), role=claims.get("role", "member"), name=claims.get("name"))
    if x_user_id is not None and c.settings.allow_user_header:
        if x_user_id <= 0:
            raise ValidationFailed("X-User-Id must be a positive integer")
        return Principal(id=x_user_id)
    return None


def optional_principal(p: Annotated[Principal | None, Depends(_principal_or_none)]) -> Principal | None:
    return p


def principal(p: Annotated[Principal | None, Depends(_principal_or_none)]) -> Principal:
    if p is None:
        raise Unauthorized("sign in first (Authorization: Bearer <token>)")
    return p


def current_user(p: Annotated[Principal, Depends(principal)]) -> int:
    return p.id


def require_admin(p: Annotated[Principal, Depends(principal)]) -> Principal:
    if not p.is_admin:
        raise Forbidden("admin role required")
    return p


Me = Annotated[Principal, Depends(principal)]
MaybeMe = Annotated[Principal | None, Depends(optional_principal)]
User = Annotated[int, Depends(current_user)]
Admin = Annotated[Principal, Depends(require_admin)]


def idempotency_key(idempotency_key: Annotated[str | None, Header()] = None) -> str:
    if not idempotency_key or not (1 <= len(idempotency_key) <= 128):
        raise ValidationFailed("Idempotency-Key header (1-128 chars) is required for booking writes")
    return idempotency_key


IdemKey = Annotated[str, Depends(idempotency_key)]


async def strategy(
    c: Ctx, x_strategy: Annotated[str | None, Header(description="Benchmark only: run a *lab* strategy on its own table")] = None
) -> BookingStrategy:
    """X-Strategy (benchmarks) -> the lab registry, unchanged. Otherwise the production
    strategy an admin selected at runtime, always on the constraint-guarded table."""
    if x_strategy and c.settings.allow_strategy_header:
        return pick(c.strategies, x_strategy)
    name = (await c.runtime.get())["production_strategy"]
    return pick(c.production, name)


Strategy = Annotated[BookingStrategy, Depends(strategy)]


async def writable(c: Ctx) -> None:
    if (await c.runtime.get())["bookings_frozen"]:
        raise Unavailable("bookings are paused for maintenance; browsing still works", details={"retry": "later"})


async def admission(c: Ctx, user: User, x_admission_token: Annotated[str | None, Header()] = None) -> None:
    """Gate for booking writes: maintenance switch, waiting-room token (if on), then the token bucket."""
    cfg = await c.runtime.get()
    if cfg["bookings_frozen"]:
        raise Unavailable("bookings are paused for maintenance; browsing still works")
    if cfg["waiting_room_enabled"] and await c.redis.ping():
        if not c.waiting_room.verify_token(x_admission_token, user):
            raise AdmissionRequired("join the waiting room first: POST /api/v1/queue/{event}/join")
    if cfg["rate_limit_enabled"]:
        decision = await c.rate_limiter.take()
        if not decision.allowed:
            raise TooBusy("booking rate limit exceeded", retry_after_s=max(1, round(decision.retry_after_s + 0.5)))


Admitted = Depends(admission)
Writable = Depends(writable)
