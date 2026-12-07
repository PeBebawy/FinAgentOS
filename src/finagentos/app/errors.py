"""Application-level errors with the documented CLI exit codes.

The exit-code map is the PRD AC-10.2 contract: ``0`` success, ``1`` validation
failure, ``2`` verification failure, ``3`` input/usage error, ``4`` internal
error.  Every application error carries a stable code and a message; a CLI
envelope never leaks a traceback or an absolute personal path.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "AppError",
    "InternalError",
    "SnapshotConflictError",
    "UsageError",
    "ValidationFailure",
    "VerificationFailure",
]

EXIT_VALIDATION: Final[int] = 1
EXIT_VERIFICATION: Final[int] = 2
EXIT_USAGE: Final[int] = 3
EXIT_INTERNAL: Final[int] = 4


class AppError(Exception):
    """Base application error with a stable code and exit status."""

    code: str = "E_APP"
    exit_code: int = EXIT_INTERNAL

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        detail: str | None = None,
    ) -> None:
        """Create an error with an optional stable code and detail."""
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.detail = detail


class ValidationFailure(AppError):
    """Financial input or snapshot validation failed (exit 1)."""

    code = "E_VALIDATION"
    exit_code = EXIT_VALIDATION


class SnapshotConflictError(ValidationFailure):
    """A snapshot id already exists with different content (exit 1)."""

    code = "E_SNAPSHOT_CONFLICT"


class VerificationFailure(AppError):
    """Unsupported claims under ``--strict`` (exit 2)."""

    code = "E_VERIFICATION"
    exit_code = EXIT_VERIFICATION


class UsageError(AppError):
    """The command line is malformed or a path is unsafe (exit 3)."""

    code = "E_USAGE"
    exit_code = EXIT_USAGE


class InternalError(AppError):
    """An unexpected internal failure (exit 4)."""

    code = "E_INTERNAL"
    exit_code = EXIT_INTERNAL
