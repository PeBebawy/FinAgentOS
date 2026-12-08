"""Golden identity tests for an aggregate KPI variance (B11 financial correctness).

An overview card displays four numbers for one metric: actual, comparison
amount, signed variance and percentage.  These tests assert the identity
independently with ``Decimal`` arithmetic written in the test, never by
calling the function under test to derive its own expectation.

The bug this guards against: the overview once showed total revenue
(EUR 48,100, variance +4,100) beside the *subscription account's*
percentage (4,100 / 30,000 == 13.67 %) instead of the aggregate percentage
(4,100 / 44,000 == 9.32 %).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import SignRule
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability
from finagentos.kernel.variance import aggregate_variance

EUR = Currency.of("EUR")


def _measure(actual_minor: int | None, budget_minor: int | None):
    actual = None if actual_minor is None else Money(Decimal(actual_minor), EUR)
    budget = None if budget_minor is None else Money(Decimal(budget_minor), EUR)
    return aggregate_variance(
        metric_identity="revenue_total:2026-11",
        period_id="2026-11",
        currency="EUR",
        actual=actual,
        budget=budget,
        sign_rule=SignRule.PROFIT_TYPE,
        comparison_basis="actual_vs_budget",
    )


def test_revenue_identity_is_measured_on_the_aggregate_not_a_line() -> None:
    # Hand-derived: actual 48,100.00, budget 44,000.00.
    # variance = 4,100.00; percentage = 4100 / 44000 = 0.0931818...
    result = _measure(48100, 44000)
    assert result.actual == Money(Decimal("48100"), EUR)
    assert result.budget == Money(Decimal("44000"), EUR)
    assert result.variance is not None
    assert result.variance.amount == Decimal("4100")
    expected_ratio = Decimal(4100) / Decimal(44000)
    assert result.variance_pct is not None
    assert abs(result.variance_pct - expected_ratio) < Decimal("1e-25")
    assert result.variance_pct_presented == Decimal("0.0932")
    assert result.favourability is Favourability.FAVOURABLE


def test_aggregate_percentage_differs_from_the_first_account_line() -> None:
    # Subscription account: 34,100 vs 30,000 -> 13.6667 %.
    # Aggregate: 48,100 vs 44,000 -> 9.3182 %.  They must never be mixed.
    aggregate = _measure(48100, 44000)
    assert aggregate.variance_pct is not None
    assert aggregate.variance_pct_presented == Decimal("0.0932")
    account_ratio = (Decimal(34100) - Decimal(30000)) / abs(Decimal(30000))
    assert aggregate.variance_pct != account_ratio
    assert abs(aggregate.variance_pct - account_ratio) > Decimal("0.04")


def test_negative_budget_uses_the_absolute_denominator() -> None:
    # Operating result: -22,085 vs -23,000 -> variance +915, ratio 915/23000.
    result = _measure(-22085, -23000)
    assert result.variance is not None
    assert result.variance.amount == Decimal("915")
    assert result.variance_pct is not None
    assert abs(result.variance_pct - Decimal(915) / abs(Decimal(-23000))) < Decimal("1e-25")
    assert result.variance_pct > 0
    assert result.favourability is Favourability.FAVOURABLE


@pytest.mark.parametrize(
    "variance_minor,budget_minor", [(4100, 44000), (4535, 33000), (915, 23000)]
)
def test_identity_holds_for_every_kpi_pair(variance_minor: int, budget_minor: int) -> None:
    actual_minor = budget_minor + variance_minor
    result = _measure(actual_minor, budget_minor)
    assert result.variance is not None and result.variance_pct is not None
    assert result.variance.amount == Decimal(variance_minor)
    expected = Decimal(variance_minor) / Decimal(abs(budget_minor))
    assert abs(result.variance_pct - expected) < Decimal("1e-25")


def test_zero_budget_keeps_the_amount_and_refuses_the_ratio() -> None:
    result = _measure(500, 0)
    assert result.variance is not None
    assert result.variance.amount == Decimal("500")
    assert result.variance_pct is None
    assert result.variance_pct_presented is None
    assert result.zero_budget is True
    assert result.favourability is Favourability.FAVOURABLE


def test_missing_sides_are_unavailable_never_zero() -> None:
    missing_budget = _measure(48100, None)
    assert missing_budget.variance is None
    assert missing_budget.variance_pct is None
    assert missing_budget.missing_reason == "missing_budget"

    missing_actual = _measure(None, 44000)
    assert missing_actual.variance is None
    assert missing_actual.missing_reason == "missing_actual"

    missing_both = _measure(None, None)
    assert missing_both.missing_reason == "missing_both"


def test_aggregate_variance_rejects_a_currency_mismatch() -> None:
    usd = Currency.of("USD")
    with pytest.raises(ValueError):
        aggregate_variance(
            metric_identity="revenue_total:2026-11",
            period_id="2026-11",
            currency="EUR",
            actual=Money(Decimal(1), EUR),
            budget=Money(Decimal(1), usd),
            sign_rule=SignRule.PROFIT_TYPE,
            comparison_basis="actual_vs_budget",
        )
