"""Stable API error envelopes.

The HTTP API reuses the application's stable error codes.  A response always
has the shape ``{"schema_version": ..., "error": {"code", "message",
"detail"}}``; no traceback, SQL, path or credential ever enters the payload.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from finagentos.api.config import API_SCHEMA_VERSION

__all__ = [
    "ApiError",
    "ConflictError",
    "ForbiddenError",
    "NotFoundError",
    "PayloadTooLargeError",
    "UnsupportedOperationError",
    "error_payload",
]


@dataclass(slots=True)
class ApiError(Exception):
    """A controlled API failure with a stable code and HTTP status."""

    code: str
    message: str
    status_code: int = 400
    detail: dict[str, Any] | None = None

    def __str__(self) -> str:
        """Return the human message."""
        return self.message

    def __post_init__(self) -> None:  # pragma: no cover - Exception quirk
        """Keep the Exception message in sync for generic handlers."""
        Exception.__init__(self, self.message)


class NotFoundError(ApiError):
    """A requested local resource does not exist."""

    def __init__(self, message: str, *, code: str = "E_NOT_FOUND") -> None:
        """Create a not-found failure."""
        super().__init__(code=code, message=message, status_code=404)


class ForbiddenError(ApiError):
    """The request failed the local authorisation boundary."""

    def __init__(self, message: str, *, code: str = "E_FORBIDDEN") -> None:
        """Create a forbidden failure."""
        super().__init__(code=code, message=message, status_code=403)


class ConflictError(ApiError):
    """The request conflicts with existing state."""

    def __init__(self, message: str, *, code: str = "E_CONFLICT") -> None:
        """Create a conflict failure."""
        super().__init__(code=code, message=message, status_code=409)


class PayloadTooLargeError(ApiError):
    """A request body exceeds the documented local limit."""

    def __init__(self, message: str, *, code: str = "E_PAYLOAD_TOO_LARGE") -> None:
        """Create a payload-limit failure."""
        super().__init__(code=code, message=message, status_code=413)


class UnsupportedOperationError(ApiError):
    """A documented operation is not available in this deployment mode."""

    def __init__(self, message: str, *, code: str = "E_UNSUPPORTED") -> None:
        """Create an unsupported-operation failure."""
        super().__init__(code=code, message=message, status_code=501)


def error_payload(error: ApiError) -> dict[str, Any]:
    """Return the canonical error envelope."""
    return {
        "schema_version": API_SCHEMA_VERSION,
        "error": {
            "code": error.code,
            "message": error.message,
            "detail": error.detail or {},
        },
    }
