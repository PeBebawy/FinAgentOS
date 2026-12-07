"""Errors raised at the verification boundary.

Verification failures are *data*, not exceptions: a wrong claim produces an
``unsupported`` verdict, never a crash.  The exceptions here exist only for
malformed API usage (a structurally impossible claim object, an illegal
reviewer transition), which the caller must fix rather than report as a
financial verdict.
"""

from __future__ import annotations

from finagentos.verify.reasons import ReasonCode

__all__ = [
    "ClaimSchemaError",
    "FactPackError",
    "LedgerError",
    "ReviewError",
    "VerificationError",
]


class VerificationError(Exception):
    """Base class for verification-boundary programming errors."""


class ClaimSchemaError(VerificationError):
    """A claim payload failed the schema gate.

    Attributes:
        reason: the documented reason code that describes the failure.
    """

    def __init__(self, reason: ReasonCode, message: str) -> None:
        """Record the reason code with the human-readable message."""
        super().__init__(message)
        self.reason = reason


class ReviewError(VerificationError):
    """A reviewer action is not allowed for the verdict's current status."""


class FactPackError(VerificationError):
    """Trusted fact-pack construction failed.

    Raised when an authoritative snapshot cannot be authenticated, a cell's
    recorded lineage disagrees with the snapshot it claims to belong to, or
    a kernel output cannot be bound to the snapshot that produced it.
    """


class LedgerError(VerificationError):
    """A ledger operation is inconsistent with the recorded verification.

    Raised for a verdict that does not match its claim, a reviewer action
    that cannot be applied to the stored verification result, or an attempt
    to persist a reviewer status as an original verification result.
    """
