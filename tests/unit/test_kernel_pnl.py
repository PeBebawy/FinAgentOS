"""Unit tests of the kernel P&L: edge cases and integrity rules (B3).

Each expected value is hand-derived inline from the PRD rules, never from
another run of the kernel.

Helper convention: a leaf account of the chart that carries no rows on a
side is *missing data*, and a derived subtotal is unavailable whenever one
of its inputs is missing.  Tests that need a complete articulation therefore
feed every leaf account (zeros are allowed: a zero row is a genuine zero,
not missing data).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType, SignRule
from finagentos.domain.currency import Currency
from finagentos.kernel import (
    AmbiguousDatasetError,
    Dataset,
    KernelRow,
    LineKind,
    MissingReason,
    articulation_residual,
    build_snapshot,
    cost_of_goods_total,
    operating_expenses_total,
    pnl_lines,
    revenue_total,
    state_digest,
)

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Service revenue", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
    Account(
        "OTH-001",
        "FX bank fee",
        AccountType.OTHER,
        ordinal=110,
        sign_rule=SignRule.COST_TYPE,
        reason="Bank fees outside the operating cost categories",
    ),
)

LEAF_CODES = ("REV-001", "REV-002", "COGS-001", "OPEX-001")


def row(account_id, amount_minor, row_id="r", period=PERIOD):
    return KernelRow(account_id, period, "EUR", amount_minor, row_id, "batch-1")


def complete(actual_amounts, budget_amounts):
    """Build an actual and a budget dataset covering every leaf account."""
    actual = Dataset(
        "actual",
        "actual",
        tuple(row(code, amount, f"a-{code}") for code, amount in actual_amounts.items()),
    )
    budget = Dataset(
        "budget",
        "budget",
        tuple(row(code, amount, f"b-{code}") for code, amount in budget_amounts.items()),
    )
    return actual, budget


def line_of(stmt, code):
    found = stmt.line(code)
    assert found is not None
    return found


def actual_of(line):
    assert line.actual is not None
    return line


def budget_of(line):
    assert line.budget is not None
    return line


def snapshot(*datasets: Dataset, comparison_basis: str | None = None):
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=datasets,
        model_version="0.3.0",
        comparison_basis=comparison_basis,
    )


def test_normal_articulation_revenue_minus_cogs_minus_opex() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000},
    )
    stmt = pnl_lines(snapshot(actual, budget), PERIOD)
    # actual: 1000.00 + 500.00 - 300.00 = 1200.00; - 400.00 = 800.00
    assert actual_of(stmt.gross_profit()).actual.amount == Decimal("1200.00")
    assert actual_of(stmt.operating_result()).actual.amount == Decimal("800.00")
    # budget: 900.00 + 400.00 - 300.00 = 1000.00; - 400.00 = 600.00
    assert budget_of(stmt.gross_profit()).budget.amount == Decimal("1000.00")
    assert actual_of(stmt.operating_result()).budget.amount == Decimal("600.00")
    assert articulation_residual(stmt, "actual") == Decimal("0")
    assert articulation_residual(stmt, "budget") == Decimal("0")


def test_multiple_detail_rows_of_one_account_are_summed_exactly() -> None:
    actual, budget = complete(
        dict.fromkeys(LEAF_CODES, 0),
        dict.fromkeys(LEAF_CODES, 0),
    )
    actual = Dataset(
        "actual",
        "actual",
        (
            row("REV-001", 10001, "r1"),
            row("REV-001", 20002, "r2"),
            row("REV-002", 0, "r2b"),
            row("COGS-001", 0, "r2c"),
            row("OPEX-001", 0, "r2d"),
        ),
    )
    stmt = pnl_lines(snapshot(actual, budget), PERIOD)
    assert line_of(stmt, "REV-001").actual.amount == Decimal("300.03")
    # The leaf line carries only the lineage of its own account on both sides.
    assert line_of(stmt, "REV-001").lineage_row_ids == ("b-REV-001", "r1", "r2")


def test_genuine_zero_is_not_missing_data() -> None:
    actual, budget = complete(
        {"REV-001": 0, "REV-002": 0, "COGS-001": 0, "OPEX-001": 50000},
        {"REV-001": 0, "REV-002": 0, "COGS-001": 0, "OPEX-001": 50000},
    )
    stmt = pnl_lines(snapshot(actual, budget), PERIOD)
    revenue = line_of(stmt, "REV-001")
    assert revenue.actual is not None and revenue.actual.is_zero()
    assert revenue.missing_reason is None
    # Gross profit is computable: all inputs are present (some are zero).
    assert actual_of(stmt.gross_profit()).actual.amount == Decimal("0")
    assert actual_of(stmt.gross_profit()).missing_reason is None


def test_missing_actual_makes_the_subtotals_unavailable_on_that_side() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"), row("REV-002", 50000, "r1b"))),
        Dataset(
            "budget",
            "budget",
            (
                row("REV-001", 90000, "r4"),
                row("REV-002", 40000, "r4b"),
                row("COGS-001", 30000, "r5"),
                row("OPEX-001", 40000, "r6"),
            ),
        ),
    )
    stmt = pnl_lines(snap, PERIOD)
    assert line_of(stmt, "COGS-001").actual is None
    assert line_of(stmt, "COGS-001").missing_reason is MissingReason.NO_ROWS
    # Budget side is complete, so the budget gross profit is computed...
    assert budget_of(stmt.gross_profit()).budget.amount == Decimal("1000.00")
    # ...but the actual side is not: a missing COGS is not a zero COGS.
    assert stmt.gross_profit().actual is None
    assert stmt.gross_profit().missing_reason is MissingReason.MISSING_INPUT
    assert articulation_residual(stmt, "budget") == Decimal("0")
    assert articulation_residual(stmt, "actual") is None


def test_negative_financial_values_are_handled() -> None:
    # A revenue refund (negative revenue) and a cost credit (negative cost).
    actual, budget = complete(
        {"REV-001": -20000, "REV-002": 30000, "COGS-001": 50000, "OPEX-001": 60000},
        {"REV-001": 90000, "REV-002": 30000, "COGS-001": 50000, "OPEX-001": 60000},
    )
    stmt = pnl_lines(snapshot(actual, budget), PERIOD)
    assert line_of(stmt, "REV-001").actual.amount == Decimal("-200.00")
    # actual GP: (-200.00 + 300.00) - 500.00 = -400.00
    assert actual_of(stmt.gross_profit()).actual.amount == Decimal("-400.00")
    # actual result: -400.00 - 600.00 = -1000.00; budget result: 100.00
    assert actual_of(stmt.operating_result()).actual.amount == Decimal("-1000.00")
    assert articulation_residual(stmt, "actual") == Decimal("0")
    # Negative revenue is worse than budget: variance -1100.00, Unfavourable.
    operating = stmt.operating_result()
    assert actual_of(operating).actual.amount < budget_of(operating).budget.amount


def test_other_accounts_are_informational_and_outside_the_articulation() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000},
    )
    snap = snapshot(
        Dataset("actual", "actual", (*actual.rows, row("OTH-001", 1000, "a-OTH-001"))),
        Dataset("budget", "budget", (*budget.rows, row("OTH-001", 0, "b-OTH-001"))),
    )
    stmt = pnl_lines(snap, PERIOD)
    # The operating result ignores the OTHER line by design: 800.00 as above.
    assert actual_of(stmt.operating_result()).actual.amount == Decimal("800.00")
    assert articulation_residual(stmt, "actual") == Decimal("0")
    other = line_of(stmt, "OTH-001")
    assert other.account_type == "other"
    assert other.actual.amount == Decimal("10.00")


def test_a_derived_account_cannot_receive_import_rows() -> None:
    with pytest.raises(Exception, match="derived account"):
        snapshot(
            Dataset("actual", "actual", (row("GP-001", 1000, "r1"),)),
            Dataset("budget", "budget", (row("REV-001", 1000, "r2"),)),
        )


def test_an_unknown_account_is_refused() -> None:
    with pytest.raises(Exception, match="not in the chart of accounts"):
        snapshot(
            Dataset("actual", "actual", (row("REV-999", 1000, "r1"),)),
            Dataset("budget", "budget", (row("REV-001", 1000, "r2"),)),
        )


def test_duplicate_account_period_rows_across_batches_are_refused() -> None:
    batch_two = KernelRow("REV-001", PERIOD, "EUR", 5000, "r1", "batch-2")
    with pytest.raises(Exception, match="import batches"):
        snapshot(
            Dataset("actual", "actual", (row("REV-001", 1000, "r1"), batch_two)),
            Dataset("budget", "budget", (row("REV-001", 1000, "r3"),)),
        )


def test_duplicate_dataset_labels_are_refused() -> None:
    with pytest.raises(Exception, match="not unique"):
        snapshot(
            Dataset("actual", "actual", (row("REV-001", 1000, "r1"),)),
            Dataset("actual", "budget", (row("REV-001", 1000, "r2"),)),
        )


def test_mixed_currencies_are_refused() -> None:
    usd_row = KernelRow("REV-001", PERIOD, "USD", 1000, "r1", "batch-1")
    with pytest.raises(Exception, match="never combines currencies"):
        snapshot(
            Dataset("actual", "actual", (usd_row,)),
            Dataset("budget", "budget", (row("REV-001", 1000, "r2"),)),
        )


def test_rows_for_another_period_do_not_leak_into_the_statement() -> None:
    snap = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("REV-001", 100000, "r1"),
                row("REV-001", 100000, "r2", period="2026-12"),
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("REV-001", 90000, "r3"),
                KernelRow("REV-001", "2026-12", "EUR", 777777, "r4", "batch-1"),
            ),
        ),
    )
    stmt = pnl_lines(snap, PERIOD)
    assert line_of(stmt, "REV-001").actual.amount == Decimal("1000.00")
    assert line_of(stmt, "REV-001").budget.amount == Decimal("900.00")
    # December has its own isolated statement.
    december = pnl_lines(snap, "2026-12")
    assert line_of(december, "REV-001").actual.amount == Decimal("1000.00")
    assert line_of(december, "REV-001").budget.amount == Decimal("7777.77")


def test_input_order_does_not_change_the_result() -> None:
    rows_a = (
        row("REV-001", 100000, "r1"),
        row("REV-002", 50000, "r2"),
        row("COGS-001", 30000, "r3"),
        row("OPEX-001", 40000, "r4"),
    )
    rows_b = tuple(reversed(rows_a))
    snap_a = snapshot(Dataset("actual", "actual", rows_a), Dataset("budget", "budget", rows_a))
    snap_b = snapshot(Dataset("actual", "actual", rows_b), Dataset("budget", "budget", rows_b))
    stmt_a = pnl_lines(snap_a, PERIOD)
    stmt_b = pnl_lines(snap_b, PERIOD)
    assert state_digest(snap_a) == state_digest(snap_b)
    assert actual_of(stmt_a.operating_result()).actual.amount == (
        actual_of(stmt_b.operating_result()).actual.amount
    )
    assert [line.actual.amount for line in stmt_a.lines if line.actual] == [
        line.actual.amount for line in stmt_b.lines if line.actual
    ]


def test_dimensions_are_evidence_only_for_the_digest() -> None:
    base = KernelRow("REV-001", PERIOD, "EUR", 100000, "r1", "batch-1")
    missing = KernelRow(
        "REV-001", PERIOD, "EUR", 100000, "r1", "batch-1", dimensions=(("vendor", ""),)
    )
    tagged = KernelRow(
        "REV-001",
        PERIOD,
        "EUR",
        100000,
        "r1",
        "batch-1",
        dimensions=(("vendor", "Acme"), ("cost_centre", "CC-100")),
    )
    reordered = KernelRow(
        "REV-001",
        PERIOD,
        "EUR",
        100000,
        "r1",
        "batch-1",
        dimensions=(("cost_centre", "CC-100"), ("vendor", "Acme")),
    )

    def digest(item: KernelRow) -> str:
        return state_digest(
            snapshot(
                Dataset("actual", "actual", (item,)),
                Dataset("budget", "budget", (item,)),
            )
        )

    assert digest(base) == digest(missing)
    assert digest(tagged) == digest(reordered)
    assert digest(tagged) != digest(base)


def test_ambiguous_basis_refused_when_two_budget_datasets_exist() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget-v1", "budget", (row("REV-001", 90000, "r2"),)),
        Dataset("budget-v2", "budget", (row("REV-001", 95000, "r3"),)),
        comparison_basis="budget-v2",
    )
    with pytest.raises(AmbiguousDatasetError):
        snap.basis("budget")
    # An explicit label resolves it.
    assert snap.basis("budget-v2").label == "budget-v2"
    assert snap.basis("budget-v1").label == "budget-v1"


def test_no_budget_dataset_requires_an_explicit_comparison_basis() -> None:
    with pytest.raises(Exception, match="comparison_basis is required"):
        snapshot(Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)))


def test_a_scenario_can_be_selected_as_the_explicit_comparison_basis() -> None:
    snap = build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
            Dataset("budget", "budget", (row("REV-001", 90000, "r2"),)),
            Dataset("stretch", "scenario", (row("REV-001", 120000, "r3"),)),
        ),
        model_version="0.3.0",
        comparison_basis="stretch",
    )
    stmt = pnl_lines(snap, PERIOD)
    assert stmt.comparison_basis == "actual_vs_stretch"
    assert line_of(stmt, "REV-001").budget.amount == Decimal("1200.00")


def test_invalid_period_in_a_row_is_refused() -> None:
    with pytest.raises(Exception, match="YYYY-MM"):
        snapshot(
            Dataset("actual", "actual", (KernelRow("REV-001", "2026-1", "EUR", 1, "r1", "b"),)),
            Dataset("budget", "budget", (row("REV-001", 1, "r2"),)),
        )


def test_statement_lines_are_in_statement_order() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000},
    )
    snap = snapshot(
        Dataset("actual", "actual", (*actual.rows, row("OTH-001", 1000, "a-OTH-001"))),
        Dataset("budget", "budget", (*budget.rows, row("OTH-001", 0, "b-OTH-001"))),
    )
    stmt = pnl_lines(snap, PERIOD)
    kinds = [line.kind for line in stmt.lines]
    assert kinds == [
        LineKind.LEAF,
        LineKind.LEAF,
        LineKind.LEAF,
        LineKind.GROSS_PROFIT,
        LineKind.LEAF,
        LineKind.OPERATING_RESULT,
        LineKind.LEAF,
    ]
    assert [line.account_code for line in stmt.lines] == [
        "REV-001",
        "REV-002",
        "COGS-001",
        "GP-001",
        "OPEX-001",
        None,
        "OTH-001",
    ]


def test_revenue_total_sums_leaf_revenue_exactly() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000},
    )
    snap = snapshot(actual, budget)
    stmt = pnl_lines(snap, PERIOD)
    actual_total = revenue_total(snap, stmt, "actual")
    budget_total = revenue_total(snap, stmt, "budget")
    assert actual_total is not None
    assert budget_total is not None
    assert actual_total.amount == Decimal("1500.00")
    assert budget_total.amount == Decimal("1300.00")


def test_revenue_total_is_unavailable_when_a_revenue_leaf_is_missing() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "COGS-001": 30000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 40000, "COGS-001": 30000, "OPEX-001": 40000},
    )
    snap = snapshot(actual, budget)
    stmt = pnl_lines(snap, PERIOD)
    # REV-002 has no actual rows: the total is missing, never zero.
    assert revenue_total(snap, stmt, "actual") is None


def test_cost_and_opex_totals_are_exact_leaf_sums() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "REV-002": 50000, "COGS-001": 30000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 40000, "COGS-001": 25000, "OPEX-001": 45000},
    )
    snap = snapshot(actual, budget)
    stmt = pnl_lines(snap, PERIOD)
    cogs_actual = cost_of_goods_total(snap, stmt, "actual")
    cogs_budget = cost_of_goods_total(snap, stmt, "budget")
    opex_actual = operating_expenses_total(snap, stmt, "actual")
    opex_budget = operating_expenses_total(snap, stmt, "budget")
    assert cogs_actual is not None and cogs_actual.amount == Decimal("300.00")
    assert cogs_budget is not None and cogs_budget.amount == Decimal("250.00")
    assert opex_actual is not None and opex_actual.amount == Decimal("400.00")
    assert opex_budget is not None and opex_budget.amount == Decimal("450.00")


def test_cost_total_is_unavailable_when_the_leaf_is_missing() -> None:
    actual, budget = complete(
        {"REV-001": 100000, "REV-002": 50000, "OPEX-001": 40000},
        {"REV-001": 90000, "REV-002": 40000, "COGS-001": 25000, "OPEX-001": 45000},
    )
    snap = snapshot(actual, budget)
    stmt = pnl_lines(snap, PERIOD)
    assert cost_of_goods_total(snap, stmt, "actual") is None
