"""FinAgentOS financial domain layer.

Pure value types for money, currency, periods, accounts, sign conventions,
variance favourability, rounding, canonical serialization and digests.  This
package is a **leaf** of the dependency graph: it imports nothing but the
standard library and other ``domain`` modules (ARCHITECTURE.md §4, rule R1).
It opens no socket, reads no clock and touches no database.

The invariants this layer guarantees:

* money is exact decimal, never binary floating point (PRD §7.1, FR-2);
* currencies are never silently mixed (PRD §7.1);
* precision is never silently lost — an inexact operation raises;
* rounding is half-up and happens only at declared boundaries (PRD §7.4);
* favourability derives from the account's sign rule alone (PRD §7.3);
* canonical serialization is independent of locale, platform and key order.
"""

from __future__ import annotations

from finagentos.domain.accounts import (
    Account,
    AccountCategory,
    AccountType,
    SignRule,
)
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.context import MONEY_CONTEXT, ROUNDING_CONTEXT, WORKING_PRECISION
from finagentos.domain.currency import CURRENCY_EXPONENTS, Currency, known_currencies
from finagentos.domain.errors import (
    CurrencyMismatchError,
    DomainError,
    InvalidAccountError,
    InvalidAmountError,
    InvalidCurrencyError,
    InvalidPeriodError,
    PrecisionError,
    UnknownCurrencyError,
    UnsupportedCalendarError,
)
from finagentos.domain.money import Money
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.domain.precision import (
    fraction_digits,
    has_currency_precision,
    quantize_to_currency,
    require_currency_precision,
)
from finagentos.domain.rounding import (
    ROUNDING_MODE_NAME,
    normalise_negative_zero,
    round_to_exponent,
    rounding_remainder,
)
from finagentos.domain.serialization import (
    canonical_json,
    canonical_json_bytes,
    sha256_digest,
    sha256_hexdigest,
)
from finagentos.domain.variance import Favourability, classify_variance, variance_amount

__all__ = [
    "CURRENCY_EXPONENTS",
    "MONEY_CONTEXT",
    "ROUNDING_CONTEXT",
    "ROUNDING_MODE_NAME",
    "WORKING_PRECISION",
    "Account",
    "AccountCategory",
    "AccountType",
    "Currency",
    "CurrencyMismatchError",
    "DomainError",
    "Favourability",
    "FiscalCalendar",
    "InvalidAccountError",
    "InvalidAmountError",
    "InvalidCurrencyError",
    "InvalidPeriodError",
    "Money",
    "Period",
    "PrecisionError",
    "SignRule",
    "UnknownCurrencyError",
    "UnsupportedCalendarError",
    "canonical_decimal",
    "canonical_json",
    "canonical_json_bytes",
    "classify_variance",
    "fraction_digits",
    "has_currency_precision",
    "known_currencies",
    "normalise_negative_zero",
    "quantize_to_currency",
    "require_currency_precision",
    "round_to_exponent",
    "rounding_remainder",
    "sha256_digest",
    "sha256_hexdigest",
    "variance_amount",
]
