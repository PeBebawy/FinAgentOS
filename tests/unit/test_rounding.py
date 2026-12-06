"""Rounding-rule tests (AC-3.1, PRD §7.4).

The expected values are hand-derived from the half-up rule (ties away from
zero), not read back from the implementation.
"""

from __future__ import annotations

import decimal

import pytest

from finagentos.domain.errors import InvalidAmountError
from finagentos.domain.rounding import (
    normalise_negative_zero,
    round_to_exponent,
    rounding_remainder,
)

D = decimal.Decimal


@pytest.mark.parametrize(
    ("value", "exponent", "expected"),
    [
        ("2.4", 0, "2"),
        ("2.5", 0, "3"),
        ("3.5", 0, "4"),
        ("-2.5", 0, "-3"),
        ("-2.4", 0, "-2"),
        ("1.005", 2, "1.01"),
        ("1.004", 2, "1.00"),
        ("-1.005", 2, "-1.01"),
        ("-1.004", 2, "-1.00"),
        ("2.675", 2, "2.68"),
        ("0.125", 2, "0.13"),
        ("-0.125", 2, "-0.13"),
        ("0.999", 2, "1.00"),
        ("12.345", 3, "12.345"),
    ],
)
def test_half_up_rounding_boundaries(value: str, exponent: int, expected: str) -> None:
    """Half-up rounds ties away from zero, in both directions."""
    assert round_to_exponent(D(value), exponent) == D(expected)


def test_half_up_is_not_bankers_rounding() -> None:
    """2.5 rounds to 3, not to 2 (banker's rounding would give 2)."""
    assert round_to_exponent(D("2.5"), 0) == D("3")
    assert round_to_exponent(D("3.5"), 0) == D("4")


def test_negative_zero_is_normalised_by_rounding() -> None:
    """Rounding a tiny negative value to zero yields positive zero."""
    rounded = round_to_exponent(D("-0.004"), 2)
    assert rounded == 0
    assert not rounded.is_signed()


def test_normalise_negative_zero_leaves_other_values_alone() -> None:
    """Only a signed zero is rewritten."""
    assert normalise_negative_zero(D("-0.00")) == D("0.00")
    assert not normalise_negative_zero(D("-0.00")).is_signed()
    assert normalise_negative_zero(D("-1.5")) == D("-1.5")


def test_rounding_remainder_reports_the_discarded_amount() -> None:
    """The remainder is value minus rounding, so it carries the discarded sign."""
    assert rounding_remainder(D("2.5"), 0) == D("-0.5")
    assert rounding_remainder(D("-2.5"), 0) == D("0.5")
    assert rounding_remainder(D("2.4"), 0) == D("0.4")
    assert rounding_remainder(D("2.000"), 2) == 0


def test_rounding_a_non_finite_value_is_refused() -> None:
    """NaN and infinity cannot be rounded."""
    with pytest.raises(InvalidAmountError):
        round_to_exponent(D("NaN"), 2)
    with pytest.raises(InvalidAmountError):
        round_to_exponent(D("Infinity"), 2)


def test_negative_exponent_is_refused() -> None:
    """Rounding to tens of units is not a money operation."""
    with pytest.raises(InvalidAmountError):
        round_to_exponent(D("25"), -1)
