"""Explicit rounding rules for financial values.

PRD §7.4 fixes one rule: **all rounding is half-up**, applied only at
presentation and export boundaries.  ``decimal.ROUND_HALF_UP`` rounds a tie
away from zero, which is the financial convention: ``2.5 → 3``, ``-2.5 → -3``.

Two boundary conventions matter in practice and are implemented here:

* **Negative zero is normalised to zero.** ``-0.00`` is a distinct ``Decimal``
  from ``0.00``; a canonical artefact must not depend on which one was
  produced, so any rounded result equal to zero is returned as positive zero.
* **Rounding is never silent about its loss.** :func:`round_to_exponent`
  returns the rounded value only; the caller that needs to know the discarded
  amount asks for it explicitly with :func:`rounding_remainder`.
"""

from __future__ import annotations

import decimal
from decimal import Decimal
from typing import Final

from finagentos.domain.context import ROUNDING_CONTEXT
from finagentos.domain.errors import InvalidAmountError

__all__ = [
    "ROUNDING_MODE_NAME",
    "is_zero",
    "normalise_negative_zero",
    "round_to_exponent",
    "rounding_remainder",
]

#: Human-readable name of the single rounding mode this product uses.
ROUNDING_MODE_NAME: Final[str] = "half-up"


def is_zero(value: Decimal) -> bool:
    """Return whether a decimal is zero, regardless of its sign.

    ``Decimal("-0.00") == 0`` is true in Python, so a plain equality test is
    sufficient; the helper exists to make the intent explicit at call sites.
    """
    return value == 0


def normalise_negative_zero(value: Decimal) -> Decimal:
    """Return the value with any negative zero rewritten to positive zero.

    A value that is not zero is returned unchanged.
    """
    if value.is_zero() and value.is_signed():
        return -value
    return value


def round_to_exponent(value: Decimal, exponent: int) -> Decimal:
    """Round a decimal to a fixed number of fraction digits, half-up.

    Args:
        value: the decimal to round.  Must be finite.
        exponent: the number of fraction digits to keep.  ``0`` rounds to a
            whole number, ``2`` to two decimals.

    Returns:
        The rounded decimal, with negative zero normalised to positive zero.

    Raises:
        InvalidAmountError: the value is NaN or infinite, or the exponent is
            negative (a negative exponent would round to tens of units, which
            is not a money operation).
    """
    if not value.is_finite():
        raise InvalidAmountError(f"cannot round non-finite value {value!r}")
    if exponent < 0:
        raise InvalidAmountError(f"rounding exponent must be non-negative, got {exponent}")
    quantum = Decimal(1).scaleb(-exponent)
    with decimal.localcontext(ROUNDING_CONTEXT):
        rounded = value.quantize(quantum)
    return normalise_negative_zero(rounded)


def rounding_remainder(value: Decimal, exponent: int) -> Decimal:
    """Return the amount discarded when rounding ``value`` to ``exponent``.

    The remainder is ``value - round_to_exponent(value, exponent)``; it is
    zero when the value was already exact at that precision.  The sign
    follows the discarded digits.
    """
    return normalise_negative_zero(value - round_to_exponent(value, exponent))
