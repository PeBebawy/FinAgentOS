"""Golden tests of multi-period aggregation (B14, v0.3).

All expectations are hand-derived from the minor-unit inputs below; no
expectation is read back from the kernel.

| Month   | Revenue actual | Revenue budget | COGS actual | COGS budget |
|---------|----------------|----------------|-------------|-------------|
| 2026-01 | 1,000.00       |   900.00       |   400.00    |   450.00    |
| 2026-02 | 1,200.00       | 1,100.00       |   500.00    |   500.00    |
| 2026-03 | 1,400.00       | 1,300.00       |   600.00    |   550.00    |

YTD revenue  = 3,600.00 actual / 3,300.00 budget -> variance 300.00,
percentage 300 / 3,300 = 0.090909... presented 0.0909.
YTD gross profit = 3,600 - 1,500 = 2,100.00 actual; budget 3,300 - 1,500 =
1,800.00; margin = 2,100 / 3,600 = 0.583333... vs 1,800 / 3,300 =
0.545454...; difference 0.037878... presented 0.0379.
The average of the monthly actual margins (0.6, 0.583333..., 0.571428...)
is 0.5849206..., a different number: the window ratio is not an average.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.periods import FiscalCalendar
from finagentos.kernel import (
    AggregateStatus,
    Dataset,
    KernelRow,
    aggregate_margin,
    aggregate_metric,
    build_snapshot,
    period_window,
    quarter_to_date,
    year_to_date,
)
from finagentos.kernel.snapshot import Snapshot

EUR = Currency.of("EUR")

ACCOUNTS = (
    Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
)

ACTUAL = (
    KernelRow("REV-001", "2026-01", "EUR", 100_000, "a-r-1", "batch-a", "sha-a"),
    KernelRow("REV-001", "2026-02", "EUR", 120_000, "a-r-2", "batch-a", "sha-a"),
    KernelRow("REV-001", "2026-03", "EUR", 140_000, "a-r-3", "batch-a", "sha-a"),
    KernelRow("COGS-001", "2026-01", "EUR", 40_000, "a-c-1", "batch-a", "sha-a"),
    KernelRow("COGS-001", "2026-02", "EUR", 50_000, "a-c-2", "batch-a", "sha-a"),
    KernelRow("COGS-001", "2026-03", "EUR", 60_000, "a-c-3", "batch-a", "sha-a"),
    KernelRow("OPEX-001", "2026-01", "EUR", 30_000, "a-o-1", "batch-a", "sha-a"),
    KernelRow("OPEX-001", "2026-02", "EUR", 30_000, "a-o-2", "batch-a", "sha-a"),
    KernelRow("OPEX-001", "2026-03", "EUR", 30_000, "a-o-3", "batch-a", "sha-a"),
)
BUDGET = (
    KernelRow("REV-001", "2026-01", "EUR", 90_000, "b-r-1", "batch-b", "sha-b"),
    KernelRow("REV-001", "2026-02", "EUR", 110_000, "b-r-2", "batch-b", "sha-b"),
    KernelRow("REV-001", "2026-03", "EUR", 130_000, "b-r-3", "batch-b", "sha-b"),
    KernelRow("COGS-001", "2026-01", "EUR", 45_000, "b-c-1", "batch-b", "sha-b"),
    KernelRow("COGS-001", "2026-02", "EUR", 50_000, "b-c-2", "batch-b", "sha-b"),
    KernelRow("COGS-001", "2026-03", "EUR", 55_000, "b-c-3", "batch-b", "sha-b"),
    KernelRow("OPEX-001", "2026-01", "EUR", 31_000, "b-o-1", "batch-b", "sha-b"),
    KernelRow("OPEX-001", "2026-02", "EUR", 31_000, "b-o-2", "batch-b", "sha-b"),
    KernelRow("OPEX-001", "2026-03", "EUR", 31_000, "b-o-3", "batch-b", "sha-b"),
)


def snapshot(actual=ACTUAL) -> Snapshot:
    """Build the fixture snapshot; ``actual`` may omit a period."""
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", tuple(actual)),
            Dataset("budget", "budget", BUDGET),
        ),
        model_version="0.6.0",
    )


def test_year_to_date_revenue_is_exact() -> None:
    result = aggregate_metric(snapshot(), metric="revenue", periods=year_to_date("2026-03"))
    assert result.status is AggregateStatus.COMPLETE
    assert result.actual == Money(Decimal("3600.00"), EUR)
    assert result.comparison == Money(Decimal("3300.00"), EUR)
    assert result.variance == Money(Decimal("300.00"), EUR)
    assert result.variance_pct_presented == Decimal("0.0909")
    assert result.favourability == "favourable"
    assert result.missing_actual_periods == ()
    assert result.comparison_label == "budget"
    assert "2026-01..2026-03" in result.metric_identity


def test_window_margin_uses_summed_numerator_and_denominator() -> None:
    result = aggregate_margin(snapshot(), kind="gross_margin", periods=year_to_date("2026-03"))
    assert result.status is AggregateStatus.COMPLETE
    assert result.numerator_actual == Money(Decimal("2100.00"), EUR)
    assert result.denominator_actual == Money(Decimal("3600.00"), EUR)
    assert result.actual_ratio == Decimal("0.5833333333333333333333333333")
    assert result.comparison_ratio == Decimal("0.5454545454545454545454545455")
    assert result.difference_presented == Decimal("0.0379")
    # Not the average of the monthly actual margins.
    assert result.actual_ratio != (
        (Decimal("0.6") + Decimal("2100") / Decimal("3600") + Decimal("800") / Decimal("1400")) / 3
    )


def test_incomplete_window_publishes_no_subtotal_and_names_missing_period() -> None:
    partial = tuple(row for row in ACTUAL if row.period_id != "2026-02")
    result = aggregate_metric(snapshot(partial), metric="revenue", periods=year_to_date("2026-03"))
    assert result.status is AggregateStatus.PARTIAL
    assert result.actual is None
    assert result.variance is None
    assert result.missing_actual_periods == ("2026-02",)
    assert result.missing_reason == "incomplete_window"
    assert result.actual_periods_present == ("2026-01", "2026-03")


def test_period_identity_binds_the_window_and_basis() -> None:
    first = aggregate_metric(snapshot(), metric="revenue", periods=("2026-01",))
    ytd = aggregate_metric(snapshot(), metric="revenue", periods=year_to_date("2026-03"))
    assert first.metric_identity != ytd.metric_identity
    assert first.periods == ("2026-01",)
    assert ytd.periods == ("2026-01", "2026-02", "2026-03")


def test_window_must_be_contiguous() -> None:
    with pytest.raises(ValueError, match="contiguous"):
        aggregate_metric(snapshot(), metric="revenue", periods=("2026-01", "2026-03"))


def test_quarter_to_date_follows_the_fiscal_calendar() -> None:
    assert quarter_to_date("2026-03") == ("2026-01", "2026-02", "2026-03")
    # A July fiscal year puts March in Q3 (Jan-Mar of the fiscal year).
    july = FiscalCalendar(7)
    assert quarter_to_date("2027-03", calendar=july) == ("2027-01", "2027-02", "2027-03")
    assert quarter_to_date("2026-09", calendar=july) == ("2026-07", "2026-08", "2026-09")


def test_window_bounds() -> None:
    assert period_window("2026-11", "2027-02") == (
        "2026-11",
        "2026-12",
        "2027-01",
        "2027-02",
    )
    with pytest.raises(ValueError):
        period_window("2026-03", "2026-01")
