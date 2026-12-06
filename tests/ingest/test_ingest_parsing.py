"""Unit tests for explicit amount and period parsing.

Independently derived expectations — no function under test computes them.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.ingest.parsing import MISSING, Missing, parse_amount, parse_period_text


def test_plain_decimal_amount() -> None:
    """A plain decimal amount parses exactly."""
    assert parse_amount("1200.00") == Decimal("1200.00")
    assert parse_amount("-450.10") == Decimal("-450.10")
    assert parse_amount("0") == Decimal("0")
    assert parse_amount(" 300 ") == Decimal("300")


def test_empty_amount_is_missing_not_zero() -> None:
    """An empty amount cell is the MISSING sentinel, never zero."""
    assert parse_amount("") is MISSING
    assert parse_amount("   ") is MISSING
    assert not isinstance(parse_amount(""), Decimal)


def test_undeclared_separator_is_refused() -> None:
    """An undeclared separator in an amount is refused, never guessed."""
    with pytest.raises(ValueError):
        parse_amount("1,234.56")
    with pytest.raises(ValueError):
        parse_amount("1 234,56")
    with pytest.raises(ValueError):
        parse_amount("1e3")
    with pytest.raises(ValueError):
        parse_amount("1200 USD")
    with pytest.raises(ValueError):
        parse_amount("12.3.4")


def test_european_format_with_declared_separators() -> None:
    """Declared decimal-comma and thousands-dot separators parse exactly."""
    assert parse_amount("1.234,56", decimal_separator=",", thousands_separator=".") == Decimal(
        "1234.56"
    )
    assert parse_amount("-12,5", decimal_separator=",") == Decimal("-12.5")
    assert parse_amount("1.000", decimal_separator=",", thousands_separator=".") == Decimal("1000")


def test_thousands_only_when_declared() -> None:
    """Thousands separators are stripped only when the mapping declares them."""
    assert parse_amount("1.000.000", decimal_separator=",", thousands_separator=".") == Decimal(
        "1000000"
    )
    with pytest.raises(ValueError):
        parse_amount("1.000.000", decimal_separator=".")


def test_monthly_period_parses() -> None:
    """A strict YYYY-MM period parses into a Period."""
    period = parse_period_text("2026-01", period_format="YYYY-MM")
    assert not isinstance(period, Missing)
    assert period.key == "2026-01"


def test_ambiguous_period_formats_are_refused() -> None:
    """Anything but the declared format is refused."""
    for text in ("2026-1", "01/2026", "Jan-2026", "202601", "26-01"):
        with pytest.raises(ValueError):
            parse_period_text(text, period_format="YYYY-MM")


def test_annual_period_parses_under_year_format() -> None:
    """A four-digit year parses under the YYYY format."""
    period = parse_period_text("2026", period_format="YYYY")
    assert not isinstance(period, Missing)
    assert period.key == "2026-01"


def test_empty_period_is_missing() -> None:
    """An empty period cell is MISSING, never the current month."""
    assert parse_period_text("", period_format="YYYY-MM") is MISSING
    assert parse_period_text("  ", period_format="YYYY-MM") is MISSING
