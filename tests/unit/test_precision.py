"""Currency precision validation tests (PRD §7.1).

Expected results are derived by hand: EUR carries two decimals, JPY none and
KWD three, so 12.345 is exact in KWD and out of precision in EUR.
"""

from __future__ import annotations

import decimal

import pytest

from finagentos.domain.currency import Currency
from finagentos.domain.errors import PrecisionError
from finagentos.domain.money import Money
from finagentos.domain.precision import (
    fraction_digits,
    has_currency_precision,
    quantize_to_currency,
    require_currency_precision,
)

D = decimal.Decimal


@pytest.mark.parametrize(
    ("value", "expected"),
    [("12.34", 2), ("12.340", 3), ("12", 0), ("0.000001", 6), ("1200", 0)],
)
def test_fraction_digits_are_counted_from_the_value(value: str, expected: int) -> None:
    """The number of fraction digits is a property of the written value."""
    assert fraction_digits(D(value)) == expected


def test_exponent_notation_carries_no_fraction_digits() -> None:
    """1E+3 is a whole number."""
    assert fraction_digits(D("1E+3")) == 0


def test_currency_precision_accepts_an_exact_minor_unit_amount() -> None:
    """12.34 is exactly representable in EUR."""
    assert has_currency_precision(D("12.34"), Currency("EUR", 2))
    require_currency_precision(D("12.34"), Currency("EUR", 2))


def test_currency_precision_rejects_a_finer_amount() -> None:
    """12.345 exceeds the EUR minor unit."""
    assert not has_currency_precision(D("12.345"), Currency("EUR", 2))
    with pytest.raises(PrecisionError):
        require_currency_precision(D("12.345"), Currency("EUR", 2))


def test_trailing_zeros_do_not_exceed_the_precision() -> None:
    """12.3400 is the same value as 12.34 and fits the EUR minor unit."""
    assert has_currency_precision(D("12.3400"), Currency("EUR", 2))


def test_zero_decimal_currency_accepts_only_whole_units() -> None:
    """JPY has no minor unit, so 0.5 is out of precision."""
    assert has_currency_precision(D("500"), Currency("JPY", 0))
    assert not has_currency_precision(D("500.5"), Currency("JPY", 0))


def test_three_decimal_currency_accepts_three_decimals() -> None:
    """KWD carries three decimals."""
    assert has_currency_precision(D("1.234"), Currency("KWD", 3))
    assert not has_currency_precision(D("1.2345"), Currency("KWD", 3))


def test_quantize_to_currency_rounds_half_up() -> None:
    """Quantising is an explicit half-up rounding to the minor unit."""
    assert quantize_to_currency(D("12.345"), Currency("EUR", 2)) == D("12.35")
    assert quantize_to_currency(D("12.344"), Currency("EUR", 2)) == D("12.34")
    assert quantize_to_currency(D("-12.345"), Currency("EUR", 2)) == D("-12.35")


def test_money_rounded_to_minor_unit_is_a_boundary_operation() -> None:
    """Money can round to its minor unit explicitly."""
    money = Money(D("12.345"), Currency("EUR", 2))
    assert money.rounded_to_minor_unit().amount == D("12.35")
    assert money.has_minor_unit_precision() is False
