"""Currency precision validation.

A monetary amount may not carry more decimal places than its currency's minor
unit, unless the caller explicitly asks for rounding at a presentation
boundary (PRD §7.1, §7.4).  This module answers three questions about a
decimal amount and a currency:

* how many fraction digits does the amount actually carry;
* does it exceed the currency's minor-unit precision;
* what is the amount after an explicit half-up rounding to that precision.

The checks operate on the *value*, not on its textual form: ``12.340`` and
``12.34`` carry the same value, and ``D("1E+3")`` carries no fraction digits
at all.
"""

from __future__ import annotations

import decimal

from finagentos.domain.currency import Currency
from finagentos.domain.errors import PrecisionError
from finagentos.domain.rounding import round_to_exponent

__all__ = [
    "fraction_digits",
    "has_currency_precision",
    "quantize_to_currency",
    "require_currency_precision",
]


def fraction_digits(value: decimal.Decimal) -> int:
    """Return the number of significant fraction digits carried by a decimal.

    ``D("12.34")`` carries 2, ``D("12.340")`` carries 3, ``D("12")`` and
    ``D("1E+3")`` carry 0.  A negative zero carries the digits it is written
    with, which is why callers that compare values should use
    :func:`has_currency_precision` rather than this function.
    """
    if not value.is_finite():
        raise PrecisionError(f"cannot measure the precision of non-finite value {value!r}")
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):  # pragma: no cover - 'n'/'F' are non-finite
        raise PrecisionError(f"cannot measure the precision of non-finite value {value!r}")
    return max(0, -exponent)


def has_currency_precision(value: decimal.Decimal, currency: Currency) -> bool:
    """Return whether the value is exactly representable in minor units.

    The test is on the value: trailing zeros and exponent notation do not
    affect the answer.
    """
    if not value.is_finite():
        raise PrecisionError(f"cannot validate the precision of non-finite value {value!r}")
    with decimal.localcontext(decimal.Context(prec=64)):
        scaled = value.scaleb(currency.exponent)
    return scaled == scaled.to_integral_value()


def require_currency_precision(value: decimal.Decimal, currency: Currency) -> None:
    """Raise unless the value is exactly representable in minor units.

    Raises:
        PrecisionError: the value carries more precision than the currency
            supports, so storing it would lose digits.
    """
    if not has_currency_precision(value, currency):
        raise PrecisionError(
            f"{value} exceeds the {currency.exponent}-decimal precision of {currency.code}"
        )


def quantize_to_currency(value: decimal.Decimal, currency: Currency) -> decimal.Decimal:
    """Return the value rounded half-up to the currency's minor unit.

    This is an explicit, declared rounding operation for use at a
    presentation or export boundary (PRD §7.4).
    """
    return round_to_exponent(value, currency.exponent)
