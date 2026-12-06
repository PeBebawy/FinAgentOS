"""Domain error taxonomy for the financial value types.

Every error raised by :mod:`finagentos.domain` derives from
:class:`DomainError` and from a built-in exception category, so callers may
catch either the domain-specific type or the standard one (``ValueError``,
``TypeError``).  Downstream layers (kernel, ingest, verifier) translate these
into the stable error codes of ``docs/ARCHITECTURE.md`` §12.

The codes carried by these exceptions are the single source of truth for the
reason codes the rest of the product reports; the ingest layer maps them onto
the PRD §6 reason-code vocabulary (``unknown_account``, ``unparseable_amount``,
``currency_mismatch``, ``unsupported_calendar`` …).
"""

from __future__ import annotations

__all__ = [
    "CurrencyMismatchError",
    "DomainError",
    "InvalidAccountError",
    "InvalidAmountError",
    "InvalidCurrencyError",
    "InvalidPeriodError",
    "PrecisionError",
    "UnknownCurrencyError",
    "UnsupportedCalendarError",
]


class DomainError(Exception):
    """Base class for every error raised by the financial domain layer."""


class InvalidAmountError(DomainError, ValueError):
    """Raised when a monetary amount is not a valid, finite decimal value.

    Covers non-``Decimal`` inputs, binary floating-point input, ``NaN`` and
    infinity (PRD §7.1: money is exact decimal form only).
    """


class CurrencyMismatchError(DomainError, ValueError):
    """Raised when an operation would silently mix two different currencies.

    The MVP supports exactly one currency per workspace (PRD §7.1); a
    cross-currency operation is an error, never a silent conversion.
    """


class PrecisionError(DomainError, ValueError):
    """Raised when an arithmetic operation would silently lose precision.

    Also raised when a value cannot be represented exactly in the minor unit of
    its currency and no explicit rounding was requested.
    """


class InvalidCurrencyError(DomainError, ValueError):
    """Raised when a currency code or its minor-unit exponent is invalid."""


class UnknownCurrencyError(InvalidCurrencyError):
    """Raised when an ISO 4217 code is not present in the currency registry."""


class InvalidPeriodError(DomainError, ValueError):
    """Raised when a period key is not a valid calendar month (``YYYY-MM``)."""


class UnsupportedCalendarError(DomainError, ValueError):
    """Raised for any calendar other than standard calendar months.

    4-4-5 retail period labelling is out of scope for the MVP and is rejected
    with the ``unsupported_calendar`` reason code rather than being mapped onto
    calendar months (PRD §7.2, U-7).
    """


class InvalidAccountError(DomainError, ValueError):
    """Raised when an account definition violates the chart-of-accounts rules."""
