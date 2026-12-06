"""Smoke test for the money and currency value types (AC-1.2, AC-3.2).

The expectations here are derived by hand from the arithmetic rules, not from
the implementation: 0.1 + 0.2 is exactly 0.3 in decimal, and 1234 minor
units of EUR is exactly 12.34.
"""

from __future__ import annotations

import decimal
from decimal import Inexact

import pytest

from finagentos.domain.context import MONEY_CONTEXT
from finagentos.domain.currency import Currency
from finagentos.domain.errors import (
    CurrencyMismatchError,
    InvalidAmountError,
    InvalidCurrencyError,
    PrecisionError,
    UnknownCurrencyError,
)
from finagentos.domain.money import Money

D = decimal.Decimal


def test_ac_1_2_decimal_addition_is_exact() -> None:
    """0.1 + 0.2 is exactly 0.3 — never 0.30000000000000004."""
    eur = Currency("EUR", 2)
    total = Money.of(D("0.1"), eur) + Money.of(D("0.2"), eur)
    assert total.amount == D("0.3")
    assert str(total.amount) == "0.3"


def test_ac_1_2_money_is_decimal_typed_at_the_boundary() -> None:
    """The value crosses the boundary as Decimal, never as float."""
    money = Money.of(D("10.5"), Currency("EUR", 2))
    assert isinstance(money.amount, decimal.Decimal)
    assert type(money.amount) is decimal.Decimal


def test_currency_mismatch_is_rejected_not_converted() -> None:
    """EUR + USD raises instead of silently adding."""
    with pytest.raises(CurrencyMismatchError):
        Money.of(D("1"), Currency("EUR", 2)) + Money.of(D("1"), Currency("USD", 2))


def test_currency_mismatch_is_rejected_on_subtraction() -> None:
    """Subtraction across currencies raises too."""
    with pytest.raises(CurrencyMismatchError):
        Money.of(D("1"), Currency("EUR", 2)) - Money.of(D("1"), Currency("USD", 2))


def test_comparison_across_currencies_raises() -> None:
    """Ordering two currencies raises rather than comparing magnitudes."""
    with pytest.raises(CurrencyMismatchError):
        _ = Money.of(D("1"), Currency("EUR", 2)) > Money.of(D("2"), Currency("USD", 2))


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_amounts_are_rejected(bad: float) -> None:
    """NaN and infinity never enter a money value."""
    with pytest.raises(InvalidAmountError):
        Money.of(bad, Currency("EUR", 2))  # type: ignore[arg-type]


def test_nan_decimal_is_rejected() -> None:
    """A Decimal NaN is rejected as well as a float NaN."""
    with pytest.raises(InvalidAmountError):
        Money(D("NaN"), Currency("EUR", 2))


def test_infinity_decimal_is_rejected() -> None:
    """A Decimal infinity is rejected."""
    with pytest.raises(InvalidAmountError):
        Money(D("Infinity"), Currency("EUR", 2))


def test_float_amount_is_rejected() -> None:
    """Binary floating point cannot be used as a money amount."""
    with pytest.raises(InvalidAmountError):
        Money(0.1, Currency("EUR", 2))  # type: ignore[arg-type]


def test_minor_unit_round_trip_is_exact() -> None:
    """1234 minor units of EUR is exactly 12.34 and converts back."""
    eur = Currency("EUR", 2)
    money = Money.from_minor_units(1234, eur)
    assert money.amount == D("12.34")
    assert money.to_minor_units() == 1234


def test_zero_decimal_currency_round_trip() -> None:
    """A zero-decimal currency (JPY) has no fractional minor unit."""
    jpy = Currency("JPY", 0)
    money = Money.from_minor_units(500, jpy)
    assert money.amount == D("500")
    assert money.to_minor_units() == 500


def test_three_decimal_currency_round_trip() -> None:
    """A three-decimal currency (KWD) keeps its third digit."""
    kwd = Currency("KWD", 3)
    money = Money.from_minor_units(1234, kwd)
    assert money.amount == D("1.234")
    assert money.to_minor_units() == 1234


def test_sub_minor_unit_conversion_is_refused() -> None:
    """A value finer than the minor unit cannot be converted silently."""
    with pytest.raises(PrecisionError):
        Money.of(D("12.345"), Currency("EUR", 2)).to_minor_units()


def test_negative_amounts_are_preserved() -> None:
    """Negative amounts keep their sign through arithmetic."""
    eur = Currency("EUR", 2)
    negative = Money.of(D("-50.25"), eur)
    assert negative.amount == D("-50.25")
    assert negative.is_negative()
    assert (-negative).amount == D("50.25")


def test_negative_zero_is_normalised() -> None:
    """A negative zero amount is normalised to positive zero."""
    money = Money(D("-0.00"), Currency("EUR", 2))
    assert money.amount == D("0.00")
    assert not money.amount.is_signed()
    assert money.is_zero()


def test_currency_code_must_be_three_uppercase_letters() -> None:
    """A malformed currency code is rejected."""
    with pytest.raises(InvalidCurrencyError):
        Currency("euro", 2)
    with pytest.raises(InvalidCurrencyError):
        Currency("EU", 2)


def test_unknown_currency_code_raises() -> None:
    """A code absent from the registry cannot be resolved implicitly."""
    with pytest.raises(UnknownCurrencyError):
        Currency.of("XYZ")


def test_known_currency_exponents() -> None:
    """Registry exponents match ISO 4217 for the reference currencies."""
    assert Currency.of("EUR").exponent == 2
    assert Currency.of("USD").exponent == 2
    assert Currency.of("JPY").exponent == 0
    assert Currency.of("KWD").exponent == 3


def test_money_context_traps_inexact_results() -> None:
    """The working context refuses to discard digits silently (PRD §7.1)."""
    assert MONEY_CONTEXT.prec == 28
    assert MONEY_CONTEXT.traps[Inexact]


def test_arithmetic_that_would_lose_precision_raises() -> None:
    """An addition beyond the working precision raises instead of rounding."""
    # 28 nines is exactly representable; their sum needs 29 digits.
    huge = D("9" * 28)
    with pytest.raises(PrecisionError):
        Money.of(huge, Currency("EUR", 2)) + Money.of(huge, Currency("EUR", 2))


def test_scaling_that_would_lose_precision_raises() -> None:
    """A scaling that discards digits raises instead of rounding."""
    # 30 x 30 digits needs 60 significant digits, beyond the working precision.
    wide = D("123456789012345678901234567890")
    with pytest.raises(PrecisionError):
        Money.of(wide, Currency("EUR", 2)) * wide


def test_money_equality_and_hashing_are_consistent() -> None:
    """Equal amounts are equal and hash alike; different currencies are not."""
    first = Money.of(D("10.00"), Currency("EUR", 2))
    second = Money.of(D("10.0"), Currency("EUR", 2))
    third = Money.of(D("10.00"), Currency("USD", 2))
    assert first == second
    assert hash(first) == hash(second)
    assert first != third


def test_money_values_are_immutable() -> None:
    """A money value cannot be mutated in place."""
    money = Money.of(D("10.00"), Currency("EUR", 2))
    with pytest.raises((AttributeError, TypeError)):
        money.amount = D("1.00")  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        money.currency = Currency("USD", 2)  # type: ignore[misc]
