"""Canonical decimal serialization.

ARCHITECTURE.md §6 fixes the format of a canonical decimal string:

    optional ``-``, digits, optional fraction, **no exponent**, **no trailing
    zeros**, and ``-0`` normalised to ``0``.

The format is a *string*, never a JSON float (AGENTS.md rule 7), so a
canonical decimal survives a round trip through any JSON reader without
losing a digit or acquiring a binary-float representation.

The serialization is independent of locale, platform and dictionary
insertion order: it is a pure function of the numeric value.
"""

from __future__ import annotations

import decimal

from finagentos.domain.errors import InvalidAmountError

__all__ = ["canonical_decimal"]


def canonical_decimal(value: decimal.Decimal) -> str:
    """Return the canonical decimal string of a decimal value.

    Examples:
        >>> canonical_decimal(decimal.Decimal("12.3400"))
        '12.34'
        >>> canonical_decimal(decimal.Decimal("-0.00"))
        '0'
        >>> canonical_decimal(decimal.Decimal("1E+3"))
        '1000'

    Raises:
        InvalidAmountError: the value is NaN or infinite.
    """
    if not isinstance(value, decimal.Decimal):
        raise InvalidAmountError(
            f"canonical decimal requires a Decimal, got {type(value).__name__}"
        )
    if not value.is_finite():
        raise InvalidAmountError(f"cannot canonicalise non-finite value {value!r}")

    if value.is_zero():
        return "0"

    sign, digits, raw_exponent = value.as_tuple()
    if not isinstance(raw_exponent, int):
        raise InvalidAmountError(f"cannot canonicalise non-finite value {value!r}")
    exponent = raw_exponent
    text = "".join(str(digit) for digit in digits)

    if exponent > 0:
        # A positive exponent means trailing zeros: 1E+3 is 1000.
        text += "0" * exponent
        integer_part = text
        fraction = ""
    elif exponent == 0:
        integer_part = text
        fraction = ""
    else:
        fraction_length = -exponent
        # Keep at least one digit before the separator: 0.5 has an integer part of "0".
        text = text.rjust(fraction_length + 1, "0")
        integer_part = text[:-fraction_length]
        fraction = text[-fraction_length:]

    # Strip trailing zeros of the fraction; the separator disappears with them.
    fraction = fraction.rstrip("0")
    canonical = f"{integer_part}.{fraction}" if fraction else integer_part
    if sign:
        canonical = f"-{canonical}"
    return canonical
