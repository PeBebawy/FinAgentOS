"""Golden fixture: the seeded demo company's November 2026 P&L (AC-3.4).

Every expected value below is **independently hand-calculated** in this
docstring, from the raw minor-unit inputs — the kernel output is compared
against these numbers, never against a second implementation of the kernel.

Chart (EUR, minor unit = 0.01):

| Account   | Name                | Type     | Actual (m.u.) | Budget (m.u.) |
|-----------|---------------------|----------|---------------|---------------|
| REV-001   | Subscription rev.   | REVENUE  | 1,234,567     | 1,200,000     |
| REV-002   | Prof. services      | REVENUE  |   432,100     |   450,000     |
| COGS-001  | Cloud infrastructure| COGS     |   543,210     |   520,000     |
| OPEX-001  | Payroll             | OPEX     |   600,000     |   590,000     |
| OPEX-002  | Sales & marketing   | OPEX     |   150,000     |   160,000     |
| OPEX-003  | Office & admin      | OPEX     |    75,250     |    80,000     |
| OTH-001   | FX bank fee         | OTHER    |     1,250     |     1,000     |

Hand calculation (EUR):

    Revenue   actual 12345.67 + 4321.00 = 16666.67
              budget 12000.00 + 4500.00 = 16500.00
              total variance  +166.67  (profit-type, >0 -> Favourable)
    REV-001   variance  12345.67 - 12000.00 = +345.67 -> Favourable
              pct       345.67 / 12000 = 0.028805833... -> 0.0288
    REV-002   variance   4321.00 - 4500.00 = -179.00 -> Unfavourable
              pct       -179.00 / 4500 = -0.03977777... -> -0.0398
    COGS      actual 5432.10   budget 5200.00
              variance  +232.10 (cost-type, >0 -> Unfavourable)
              pct       232.10 / 5200 = 0.0446346... -> 0.0446
    Gross     actual 16666.67 - 5432.10 = 11234.57
    Profit    budget 16500.00 - 5200.00 = 11300.00
              variance   -65.43 (profit-type, <0 -> Unfavourable)
              pct       -65.43 / 11300 = -0.00579203... -> -0.0058
    Opex      actual 6000.00 + 1500.00 + 752.50 = 8252.50
              budget 5900.00 + 1600.00 + 800.00 = 8300.00
              variance   -47.50 (cost-type, <0 -> Favourable)
              pct       -47.50 / 8300 = -0.00572289... -> -0.0057
    Operating actual 11234.57 - 8252.50 = 2982.07
    Result    budget 11300.00 - 8300.00 = 3000.00
              variance   -17.93 (PROFIT-TYPE, <0 -> Unfavourable, AC-3.6)
              pct       -17.93 / 3000 = -0.00597666... -> -0.0060
    Other     actual 12.50, budget 10.00, variance +2.50
              (declared cost-type -> Unfavourable)

Articulation (AC-3.1): 16666.67 - 5432.10 - 8252.50 - 2982.07 = 0.00 and
16500.00 - 5200.00 - 8300.00 - 3000.00 = 0.00, exactly.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType, SignRule
from finagentos.domain.currency import Currency
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    Dataset,
    KernelRow,
    build_snapshot,
    pnl_lines,
    state_digest,
    variance_lines,
)

PERIOD = "2026-11"
EUR = Currency.of("EUR")

ACCOUNTS = (
    Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Professional services", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account(
        "OPEX-002",
        "Sales and marketing",
        AccountType.OPEX,
        ordinal=31,
        category=AccountCategory.SALES_AND_MARKETING,
    ),
    Account(
        "OPEX-003",
        "Office and administration",
        AccountType.OPEX,
        ordinal=32,
        category=AccountCategory.GENERAL_AND_ADMINISTRATION,
    ),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
    Account(
        "OTH-001",
        "Foreign-exchange bank fee",
        AccountType.OTHER,
        ordinal=110,
        sign_rule=SignRule.COST_TYPE,
        reason="Bank fees booked outside the operating cost categories",
    ),
)

ACTUAL_ROWS = (
    KernelRow("REV-001", PERIOD, "EUR", 1234567, "row-001", "batch-actual"),
    KernelRow("REV-002", PERIOD, "EUR", 432100, "row-002", "batch-actual"),
    KernelRow("COGS-001", PERIOD, "EUR", 543210, "row-003", "batch-actual"),
    KernelRow("OPEX-001", PERIOD, "EUR", 600000, "row-004", "batch-actual"),
    KernelRow("OPEX-002", PERIOD, "EUR", 150000, "row-005", "batch-actual"),
    KernelRow("OPEX-003", PERIOD, "EUR", 75250, "row-006", "batch-actual"),
    KernelRow("OTH-001", PERIOD, "EUR", 1250, "row-007", "batch-actual"),
)

BUDGET_ROWS = (
    KernelRow("REV-001", PERIOD, "EUR", 1200000, "row-101", "batch-budget"),
    KernelRow("REV-002", PERIOD, "EUR", 450000, "row-102", "batch-budget"),
    KernelRow("COGS-001", PERIOD, "EUR", 520000, "row-103", "batch-budget"),
    KernelRow("OPEX-001", PERIOD, "EUR", 590000, "row-104", "batch-budget"),
    KernelRow("OPEX-002", PERIOD, "EUR", 160000, "row-105", "batch-budget"),
    KernelRow("OPEX-003", PERIOD, "EUR", 80000, "row-106", "batch-budget"),
    KernelRow("OTH-001", PERIOD, "EUR", 1000, "row-107", "batch-budget"),
)

EXPECTED = {
    "REV-001": (
        Decimal("12345.67"),
        Decimal("12000.00"),
        Decimal("345.67"),
        Favourability.FAVOURABLE,
        Decimal("0.0288"),
    ),
    "REV-002": (
        Decimal("4321.00"),
        Decimal("4500.00"),
        Decimal("-179.00"),
        Favourability.UNFAVOURABLE,
        Decimal("-0.0398"),
    ),
    "COGS-001": (
        Decimal("5432.10"),
        Decimal("5200.00"),
        Decimal("232.10"),
        Favourability.UNFAVOURABLE,
        Decimal("0.0446"),
    ),
    "OPEX-001": (
        Decimal("6000.00"),
        Decimal("5900.00"),
        Decimal("100.00"),
        Favourability.UNFAVOURABLE,
        Decimal("0.0169"),
    ),
    "OPEX-002": (
        Decimal("1500.00"),
        Decimal("1600.00"),
        Decimal("-100.00"),
        Favourability.FAVOURABLE,
        Decimal("-0.0625"),
    ),
    "OPEX-003": (
        Decimal("752.50"),
        Decimal("800.00"),
        Decimal("-47.50"),
        Favourability.FAVOURABLE,
        Decimal("-0.0594"),
    ),
    "OTH-001": (
        Decimal("12.50"),
        Decimal("10.00"),
        Decimal("2.50"),
        Favourability.UNFAVOURABLE,
        Decimal("0.2500"),
    ),
}


@pytest.fixture()
def snapshot():
    """Build the demo-company snapshot for November 2026."""
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", ACTUAL_ROWS),
            Dataset("budget", "budget", BUDGET_ROWS),
        ),
        model_version="0.3.0",
    )


def line_of(stmt, code):
    found = stmt.line(code)
    assert found is not None
    return found


def statement(snapshot):
    return pnl_lines(snapshot, PERIOD)


def test_leaf_lines_match_the_hand_calculated_values(snapshot) -> None:
    stmt = statement(snapshot)
    for code, (actual, budget, _variance, _label, _pct) in EXPECTED.items():
        line = line_of(stmt, code)
        assert line is not None
        assert line.actual is not None and line.actual.amount == actual, code
        assert line.budget is not None and line.budget.amount == budget, code


def test_gross_profit_articulates_exactly(snapshot) -> None:
    stmt = statement(snapshot)
    gp = stmt.gross_profit()
    assert gp.actual is not None and gp.actual.amount == Decimal("11234.57")
    assert gp.budget is not None and gp.budget.amount == Decimal("11300.00")


def test_operating_result_articulates_exactly(snapshot) -> None:
    stmt = statement(snapshot)
    or_line = stmt.operating_result()
    assert or_line.actual is not None and or_line.actual.amount == Decimal("2982.07")
    assert or_line.budget is not None and or_line.budget.amount == Decimal("3000.00")


def test_articulation_residual_is_exactly_zero_on_both_sides(snapshot) -> None:
    from finagentos.kernel import articulation_residual

    stmt = statement(snapshot)
    assert articulation_residual(stmt, "actual") == Decimal("0")
    assert articulation_residual(stmt, "budget") == Decimal("0")


def test_variance_signs_and_labels_match_the_sign_convention_table(snapshot) -> None:
    lines = {line.account_code: line for line in variance_lines(snapshot, PERIOD)}
    for code, (_actual, _budget, variance, label, _pct) in EXPECTED.items():
        line = lines[code]
        assert line.variance is not None and line.variance.amount == variance, code
        assert line.favourability is label, code
    # Subtotals carry the derived favourability too (AC-3.6: operating
    # result is profit-type; a negative variance is Unfavourable).
    operating = next(line for line in lines.values() if line.kind == "operating_result")
    assert operating.variance is not None
    assert operating.variance.amount == Decimal("-17.93")
    assert operating.favourability is Favourability.UNFAVOURABLE
    assert operating.sign_rule == "profit_type"


def test_variance_percentages_match_the_hand_calculated_ratios(snapshot) -> None:
    lines = {line.account_code: line for line in variance_lines(snapshot, PERIOD)}
    for code, (_actual, _budget, _variance, _label, pct) in EXPECTED.items():
        line = lines[code]
        assert line.variance_pct_presented == pct, code
        assert line.variance_pct is not None
        assert abs(line.variance_pct - pct) < Decimal("0.00005")


def test_operating_result_percentage(snapshot) -> None:
    operating = next(
        line for line in variance_lines(snapshot, PERIOD) if line.kind == "operating_result"
    )
    assert operating.variance_pct_presented == Decimal("-0.0060")
    assert operating.variance_pct == Decimal("-17.93") / Decimal("3000")


def test_statement_digest_is_deterministic(snapshot) -> None:
    assert state_digest(snapshot) == state_digest(snapshot)
    rebuilt = build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("budget", "budget", BUDGET_ROWS),
            Dataset("actual", "actual", ACTUAL_ROWS),
        ),
        model_version="0.3.0",
    )
    assert state_digest(rebuilt) == state_digest(snapshot)


def test_lineage_carries_batch_ids_and_source_row_ids(snapshot) -> None:
    stmt = statement(snapshot)
    revenue = line_of(stmt, "REV-001")
    assert revenue is not None
    assert revenue.lineage_batch_ids == ("batch-actual", "batch-budget")
    assert revenue.lineage_row_ids == ("row-001", "row-101")
    assert revenue.model_version == "0.3.0"
    operating = stmt.operating_result()
    assert operating.lineage_row_ids == (
        "row-001",
        "row-002",
        "row-003",
        "row-004",
        "row-005",
        "row-006",
        "row-101",
        "row-102",
        "row-103",
        "row-104",
        "row-105",
        "row-106",
    )


def test_comparison_basis_is_explicit(snapshot) -> None:
    stmt = statement(snapshot)
    assert stmt.comparison_basis == "actual_vs_budget"
    for line in variance_lines(snapshot, PERIOD):
        assert line.comparison_basis == "actual_vs_budget"


def test_minor_unit_amounts_are_exact_integers(snapshot) -> None:
    stmt = statement(snapshot)
    for line in stmt.lines:
        for value in (line.actual, line.budget):
            if value is not None:
                assert value.to_minor_units() == int(value.amount * 100)


def test_period_isolation(snapshot) -> None:
    other = build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    *ACTUAL_ROWS,
                    KernelRow("REV-001", "2026-10", "EUR", 999999, "row-oct", "batch-actual"),
                ),
            ),
            Dataset("budget", "budget", BUDGET_ROWS),
        ),
        model_version="0.3.0",
    )
    stmt = pnl_lines(other, PERIOD)
    assert line_of(stmt, "REV-001") is not None
    assert line_of(stmt, "REV-001").actual.amount == Decimal("12345.67")
