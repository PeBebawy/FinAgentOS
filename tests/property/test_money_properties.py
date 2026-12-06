"""Property-based tests for the money value type (AC-1.2, AC-12.2).

The invariants asserted here are the ones the kernel will depend on:

* decimal addition and subtraction are exact — no float drift, no truncation;
* addition is commutative and associative, subtraction is the inverse of
  addition;
* a value in minor units converts to a money value and back without change;
* rounding half-up is idempotent and never moves a value by more than half a
  minor unit;
* a canonical decimal string parses back to the same value.

The expectations are derived from the algebraic laws of exact arithmetic, not
from the implementation.
"""

from __future__ import annotations

import decimal

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.currency import Currency
from finagentos.domain.errors import CurrencyMismatchError, PrecisionError
from finagentos.domain.money import Money
from finagentos.domain.rounding import round_to_exponent

D = decimal.Decimal

EUR = Currency("EUR", 2)
JPY = Currency("JPY", 0)
KWD = Currency("KWD", 3)

# Amounts bounded so that sums stay inside the 28-digit working precision.
amounts = st.decimals(
    min_value=D("-1000000000"),
    max_value=D("1000000000"),
    places=2,
    allow_nan=False,
    allow_infinity=False,
)
minor_units = st.integers(min_value=-(10**12), max_value=10**12)


@given(amounts, amounts)
def test_addition_is_exact_and_commutative(left: decimal.Decimal, right: decimal.Decimal) -> None:
    """The sum a + b is exact and equals b + a."""
    total = Money.of(left, EUR) + Money.of(right, EUR)
    assert total.amount == left + right
    assert total.amount == (Money.of(right, EUR) + Money.of(left, EUR)).amount


@given(amounts, amounts)
def test_subtraction_inverts_addition(left: decimal.Decimal, right: decimal.Decimal) -> None:
    """The difference (a + b) - b is exactly a."""
    a = Money.of(left, EUR)
    b = Money.of(right, EUR)
    assert (a + b) - b == a


@given(amounts, amounts, amounts)
def test_addition_is_associative(
    first: decimal.Decimal, second: decimal.Decimal, third: decimal.Decimal
) -> None:
    """The sums (a + b) + c and a + (b + c) are exactly equal."""
    left = (Money.of(first, EUR) + Money.of(second, EUR)) + Money.of(third, EUR)
    right = Money.of(first, EUR) + (Money.of(second, EUR) + Money.of(third, EUR))
    assert left.amount == right.amount


@given(amounts)
def test_adding_zero_changes_nothing(value: decimal.Decimal) -> None:
    """Adding zero is the identity."""
    money = Money.of(value, EUR)
    assert (money + Money.zero(EUR)).amount == value


@given(amounts)
def test_negation_cancels_addition(value: decimal.Decimal) -> None:
    """The sum a + (-a) is exactly zero."""
    money = Money.of(value, EUR)
    assert (money + (-money)).amount == 0
    assert (money - Money.zero(EUR)).amount == value


@given(amounts)
def test_money_never_carries_a_binary_float(value: decimal.Decimal) -> None:
    """The stored amount is always a Decimal, whatever the input was."""
    money = Money.of(value, EUR)
    assert isinstance(money.amount, decimal.Decimal)
    assert type(money.amount) is decimal.Decimal


@given(minor_units)
def test_minor_unit_round_trip_is_lossless(units: int) -> None:
    """Minor units convert to money and back to the same integer."""
    money = Money.from_minor_units(units, EUR)
    assert money.to_minor_units() == units
    assert money.amount == D(units).scaleb(-2)


@given(minor_units)
def test_zero_decimal_minor_unit_round_trip_is_lossless(units: int) -> None:
    """A zero-decimal currency round-trips too."""
    money = Money.from_minor_units(units, JPY)
    assert money.to_minor_units() == units
    assert money.amount == D(units)


@given(minor_units)
def test_three_decimal_minor_unit_round_trip_is_lossless(units: int) -> None:
    """A three-decimal currency round-trips too."""
    money = Money.from_minor_units(units, KWD)
    assert money.to_minor_units() == units
    assert money.amount == D(units).scaleb(-3)


@given(minor_units, st.sampled_from([EUR, JPY, KWD]))
def test_minor_unit_amount_is_exact_for_every_currency(units: int, currency: Currency) -> None:
    """A minor-unit amount is always exactly representable in its currency."""
    money = Money.from_minor_units(units, currency)
    assert money.has_minor_unit_precision()


@given(amounts)
def test_canonical_decimal_round_trips(value: decimal.Decimal) -> None:
    """A canonical decimal string parses back to the same value."""
    text = canonical_decimal(value)
    assert D(text) == value


@given(amounts)
def test_canonical_decimal_is_idempotent(value: decimal.Decimal) -> None:
    """Canonicalising an already canonical string changes nothing."""
    once = canonical_decimal(value)
    assert canonical_decimal(D(once)) == once


@given(amounts)
def test_canonical_decimal_has_no_trailing_zeros(value: decimal.Decimal) -> None:
    """The canonical form never ends in a fractional zero."""
    text = canonical_decimal(value)
    if "." in text:
        assert not text.endswith("0")


@given(st.integers(min_value=-(10**9), max_value=10**9))
def test_rounding_never_moves_a_value_by_more_than_half_a_minor_unit(units: int) -> None:
    """Half-up rounding stays within half a minor unit of the value."""
    value = D(units).scaleb(-2)
    rounded = round_to_exponent(value, 2)
    assert abs(rounded - value) <= D("0.005")


@given(st.integers(min_value=-(10**9), max_value=10**9))
def test_rounding_is_idempotent(units: int) -> None:
    """Rounding an already rounded value changes nothing."""
    value = D(units).scaleb(-2)
    once = round_to_exponent(value, 2)
    assert round_to_exponent(once, 2) == once


@given(st.integers(min_value=-(10**9), max_value=10**9))
def test_rounding_preserves_the_sign(units: int) -> None:
    """A non-zero value keeps its sign after rounding."""
    assume(units != 0)
    value = D(units).scaleb(-2)
    rounded = round_to_exponent(value, 2)
    assert (rounded > 0) == (value > 0)
    assert (rounded < 0) == (value < 0)


@given(amounts)
def test_negative_zero_is_normalised_everywhere(value: decimal.Decimal) -> None:
    """A zero amount is never stored as a negative zero."""
    money = Money.of(value, EUR)
    if money.amount.is_zero():
        assert not money.amount.is_signed()
    negated = Money.of(-value, EUR)
    if negated.amount.is_zero():
        assert not negated.amount.is_signed()


@given(amounts, amounts)
def test_currencies_are_never_silently_mixed(left: decimal.Decimal, right: decimal.Decimal) -> None:
    """Adding across currencies always raises."""
    with pytest.raises(CurrencyMismatchError):
        Money.of(left, EUR) + Money.of(right, JPY)


@given(st.decimals(min_value=D("0"), max_value=D("1000"), places=4, allow_nan=False))
def test_sub_minor_unit_conversion_raises_rather_than_rounding(value: decimal.Decimal) -> None:
    """A value finer than the minor unit never converts silently."""
    money = Money.of(value, EUR)
    if not money.has_minor_unit_precision():
        with pytest.raises(PrecisionError):
            money.to_minor_units()
