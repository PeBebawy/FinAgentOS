"""Unit tests of the kernel margins (FAOS-B3 targeted review).

Each expected ratio is hand-derived in the test from the PRD rules with an
independent decimal division — never by calling the function under test.

Coverage:

* gross and operating margins on complete data, and the actual/budget
  difference in ratio units with its percentage-point presentation;
* zero revenue (reason ``zero_revenue``, no division error, no 0 %);
* missing revenue / missing profit (reason ``missing_input``, never zero);
* negative revenue (reason ``negative_revenue``, no invented ratio);
* a defined negative margin with positive revenue;
* the difference is favourable when positive (margins are profit-type);
* precision: unrounded ratios keep their full 28-digit precision; only
  ``difference_presented`` is rounded (half-up);
* lineage, comparison basis and model version travel with the margin.

The variance-percentage precision check at the end covers review item 3 for
the variance ratios as well: the unrounded ratio is never truncated before
the presentation boundary.
"""

from __future__ import annotations

import decimal
from decimal import Decimal

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    Dataset,
    KernelRow,
    MarginKind,
    build_snapshot,
    margin_lines,
    pnl_lines,
    presented_percentage,
    variance_lines,
)

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Service revenue", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)

#: Independent ratio oracle: 28 significant digits, half-up.
ORACLE_CONTEXT = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_UP)


def ratio(profit_minor: int, revenue_minor: int) -> Decimal:
    """Return profit/revenue as an unrounded 28-digit ratio (independent)."""
    with decimal.localcontext(ORACLE_CONTEXT):
        return Decimal(profit_minor) / Decimal(revenue_minor)


def row(account_id: str, amount_minor: int, row_id: str, batch_id: str = "batch-1") -> KernelRow:
    return KernelRow(account_id, PERIOD, "EUR", amount_minor, row_id, batch_id)


def dataset(kind: str, amounts: dict[str, int], prefix: str, batch_id: str = "batch-1") -> Dataset:
    return Dataset(
        kind,
        kind,
        tuple(row(code, amount, f"{prefix}-{code}", batch_id) for code, amount in amounts.items()),
    )


def snapshot(*datasets: Dataset):
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=datasets,
        model_version="0.3.0",
    )


def margins_for(actual: dict[str, int], budget: dict[str, int]):
    snap = snapshot(dataset("actual", actual, "a"), dataset("budget", budget, "b"))
    gross, operating = margin_lines(snap, PERIOD)
    return gross, operating


def test_normal_margins_and_percentage_point_difference() -> None:
    # actual: revenue 1500.00, COGS 300.00, opex 400.00
    #   -> gross profit 1200.00, operating result 800.00
    # budget: revenue 1300.00, COGS 300.00, opex 400.00
    #   -> gross profit 1000.00, operating result 600.00
    actual = {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, operating = margins_for(actual, budget)

    assert gross.margin_actual == ratio(120000, 150000) == Decimal("0.8")
    assert gross.margin_budget == ratio(100000, 130000)  # 10/13, unrounded
    assert gross.difference == ratio(120000, 150000) - ratio(100000, 130000)  # 2/65
    assert gross.difference_presented == Decimal("0.0308")
    assert gross.favourability is Favourability.FAVOURABLE
    assert gross.profit_actual is not None and gross.profit_actual.amount == Decimal("1200.00")
    assert gross.revenue_actual is not None and gross.revenue_actual.amount == Decimal("1500.00")
    assert gross.comparison_basis == "actual_vs_budget"
    assert gross.formula == "gross_profit / revenue"

    assert operating.margin_actual == ratio(80000, 150000)  # 8/15
    assert operating.margin_budget == ratio(60000, 130000)  # 6/13
    # 8/15 - 6/13 = 14/195 = 0.07179487179...
    assert operating.difference == ratio(80000, 150000) - ratio(60000, 130000)
    assert operating.difference_presented == Decimal("0.0718")
    assert operating.favourability is Favourability.FAVOURABLE
    assert operating.formula == "operating_result / revenue"
    assert operating.kind is MarginKind.OPERATING_MARGIN


def test_zero_revenue_never_divides_and_never_reports_a_margin() -> None:
    # actual: revenue 0.00 (a genuine zero row), COGS 300.00, opex 400.00
    #   -> gross profit -300.00 and operating result -700.00 exist,
    #      but the margin is undefined, not 0 % and not an error.
    actual = {"REV-001": 0, "REV-002": 0, "COGS-001": 30000, "OPEX-001": 40000}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, operating = margins_for(actual, budget)

    assert gross.margin_actual is None
    assert gross.reason_actual == "zero_revenue"
    assert operating.margin_actual is None
    assert operating.reason_actual == "zero_revenue"
    assert gross.difference is None
    assert gross.favourability is None
    # The budget side stays defined.
    assert gross.margin_budget == ratio(100000, 130000)
    assert gross.reason_budget is None


def test_missing_revenue_side_gives_missing_input_not_zero() -> None:
    # Actual side has no revenue rows at all: the gross profit and the
    # operating result are unavailable there, so the margin is unavailable
    # with an explicit reason — never silently 0 %.
    actual = {"COGS-001": 30000, "OPEX-001": 40000}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, operating = margins_for(actual, budget)

    assert gross.margin_actual is None
    assert gross.reason_actual == "missing_input"
    assert operating.margin_actual is None
    assert operating.reason_actual == "missing_input"
    assert gross.difference is None
    assert gross.reason_budget is None
    assert gross.margin_budget == ratio(100000, 130000)


def test_missing_cost_side_gives_missing_input() -> None:
    # Revenue is present on both sides but the actual COGS rows are missing:
    # gross profit (actual) is unavailable, hence the margin is unavailable.
    actual = {"REV-001": 100000, "REV-002": 50000, "OPEX-001": 40000}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, operating = margins_for(actual, budget)

    assert gross.margin_actual is None
    assert gross.reason_actual == "missing_input"
    assert gross.revenue_actual is not None
    assert gross.revenue_actual.amount == Decimal("1500.00")
    assert operating.margin_actual is None
    assert operating.reason_actual == "missing_input"
    assert gross.difference is None


def test_negative_revenue_does_not_invent_a_ratio() -> None:
    # actual: revenue -500.00 (credit notes exceed sales), COGS 0, opex 0.
    # A negative revenue makes the margin sign-ambiguous: it is undefined
    # with an explicit reason, and no exception escapes.
    actual = {"REV-001": -50000, "REV-002": 0, "COGS-001": 0, "OPEX-001": 0}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, operating = margins_for(actual, budget)

    assert gross.margin_actual is None
    assert gross.reason_actual == "negative_revenue"
    assert operating.margin_actual is None
    assert operating.reason_actual == "negative_revenue"
    assert gross.difference is None
    assert gross.reason_budget is None


def test_negative_margin_with_positive_revenue_is_defined() -> None:
    # actual: revenue 1000.00, COGS 1200.00 -> gross profit -200.00,
    # a real negative margin of -0.2, carried as an exact ratio.
    actual = {"REV-001": 100000, "REV-002": 0, "COGS-001": 120000, "OPEX-001": 0}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, _operating = margins_for(actual, budget)

    assert gross.margin_actual == ratio(-20000, 100000) == Decimal("-0.2")
    assert gross.difference == ratio(-20000, 100000) - ratio(100000, 130000)
    assert gross.difference_presented == presented_percentage(gross.difference)
    assert gross.favourability is Favourability.UNFAVOURABLE


def test_worse_margin_is_unfavourable() -> None:
    # actual: revenue 1000.00, COGS 500.00 -> gross margin 0.5
    # budget: revenue 1000.00, COGS 400.00 -> gross margin 0.6
    actual = {"REV-001": 100000, "REV-002": 0, "COGS-001": 50000, "OPEX-001": 0}
    budget = {"REV-001": 100000, "REV-002": 0, "COGS-001": 40000, "OPEX-001": 0}
    gross, _operating = margins_for(actual, budget)

    assert gross.margin_actual == Decimal("0.5")
    assert gross.margin_budget == Decimal("0.6")
    assert gross.difference == Decimal("-0.1")
    assert gross.difference_presented == Decimal("-0.1000")
    assert gross.favourability is Favourability.UNFAVOURABLE


def test_equal_margins_are_neutral() -> None:
    amounts = {"REV-001": 100000, "REV-002": 0, "COGS-001": 40000, "OPEX-001": 0}
    gross, operating = margins_for(amounts, amounts)

    assert gross.margin_actual == gross.margin_budget == Decimal("0.6")
    assert gross.difference == Decimal("0")
    assert gross.difference_presented == Decimal("0.0000")
    assert gross.favourability is Favourability.NEUTRAL
    assert operating.difference == Decimal("0")
    assert operating.favourability is Favourability.NEUTRAL


def test_unrounded_ratio_keeps_full_precision_until_presentation() -> None:
    # 10/13 repeats: the stored budget margin must be the full 28-digit
    # working precision, not the four-decimal presented value.
    actual = {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, _operating = margins_for(actual, budget)

    assert gross.margin_budget is not None
    assert gross.margin_budget.as_tuple().exponent == -28
    assert gross.margin_budget != presented_percentage(gross.margin_budget)
    assert gross.difference_presented == Decimal("0.0308")
    # Re-computing with a precomputed statement gives identical values
    # (deterministic, no hidden state).
    snap = snapshot(dataset("actual", actual, "a"), dataset("budget", budget, "b"))
    statement = pnl_lines(snap, PERIOD)
    gross_again, operating_again = margin_lines(snap, PERIOD, statement)
    assert gross_again == gross
    assert operating_again == _operating


def test_margin_lines_carry_merged_lineage_of_profit_and_revenue() -> None:
    actual = {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000}
    budget = {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000}
    gross, operating = margins_for(actual, budget)

    expected_rows = {
        "a-REV-001",
        "a-REV-002",
        "a-COGS-001",
        "a-OPEX-001",
        "b-REV-001",
        "b-REV-002",
        "b-COGS-001",
        "b-OPEX-001",
    }
    assert set(gross.lineage_row_ids) == expected_rows
    assert set(operating.lineage_row_ids) == expected_rows
    assert set(gross.lineage_batch_ids) == {"batch-1"}
    assert gross.model_version == "0.3.0"
    assert gross.cell_key == f"{PERIOD}:gross_margin"
    assert gross.metric_identity == f"margin:gross_margin:{PERIOD}"
    assert operating.cell_key == f"{PERIOD}:operating_margin"
    assert operating.metric_identity == f"margin:operating_margin:{PERIOD}"


def test_variance_percentage_is_unrounded_until_presentation() -> None:
    # Review item 3, applied to the variance ratios: with a budget of
    # 300.00 and actual 100.00 the ratio is -2/3; the stored value keeps
    # full precision, only variance_pct_presented is rounded.
    actual = {"REV-001": 100000, "REV-002": 0, "COGS-001": 40000, "OPEX-001": 0}
    budget = {"REV-001": 300000, "REV-002": 0, "COGS-001": 40000, "OPEX-001": 0}
    snap = snapshot(dataset("actual", actual, "a"), dataset("budget", budget, "b"))
    lines = variance_lines(snap, PERIOD)
    by_code = {line.account_code: line for line in lines}

    revenue = by_code["REV-001"]
    assert revenue.variance is not None and revenue.variance.amount == Decimal("-2000.00")
    assert revenue.variance_pct == ratio(-200000, 300000)  # -2/3, unrounded
    assert revenue.variance_pct.as_tuple().exponent == -28
    assert revenue.variance_pct_presented == Decimal("-0.6667")
    assert revenue.variance_pct != revenue.variance_pct_presented
    assert revenue.favourability is Favourability.UNFAVOURABLE
    assert revenue.comparison_basis == "actual_vs_budget"
