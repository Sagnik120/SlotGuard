"""One error envelope for the whole API.

{"error": {"code": "SLOT_TAKEN", "message": "...", "request_id": "...", "details": {...}}}
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code: int = 400
    code: str = "BAD_REQUEST"

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.headers = headers or {}


class SlotTaken(AppError):
    status_code = 409
    code = "SLOT_TAKEN"


class TooBusy(AppError):
    status_code = 429
    code = "TOO_BUSY"

    def __init__(self, message: str = "Server is at capacity, retry later", *, retry_after_s: int = 1, **kw: Any) -> None:
        super().__init__(message, headers={"Retry-After": str(retry_after_s)}, **kw)


class Unauthorized(AppError):
    status_code = 401
    code = "UNAUTHORIZED"


class Forbidden(AppError):
    status_code = 403
    code = "FORBIDDEN"


class NotFound(AppError):
    status_code = 404
    code = "NOT_FOUND"


class HoldExpired(AppError):
    status_code = 410
    code = "HOLD_EXPIRED"


class Conflict(AppError):
    status_code = 409
    code = "CONFLICT"


class IdempotencyKeyReused(AppError):
    status_code = 422
    code = "IDEMPOTENCY_KEY_REUSED"


class ValidationFailed(AppError):
    status_code = 422
    code = "VALIDATION_FAILED"


class AdmissionRequired(AppError):
    status_code = 403
    code = "ADMISSION_REQUIRED"


class Unavailable(AppError):
    status_code = 503
    code = "UNAVAILABLE"


def envelope(code: str, message: str, request_id: str | None, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "request_id": request_id, "details": details or {}}}
