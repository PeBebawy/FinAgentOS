"""Unit tests of the kernel variance layer (B3).

Each expected value is hand-derived inline from the PRD sign-convention
table (§7.3) and the zero-budget rule (AC-3.3).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    Dataset,
    KernelRow,
    build_snapshot,
    variance_lines,
)

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Service revenue", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account(
        "OPEX-002",
        "Training",
        AccountType.OPEX,
        ordinal=31,
        category=AccountCategory.PEOPLE,
    ),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)


def row(account_id: str, amount_minor: int, row_id: str = "r", period: str = PERIOD) -> KernelRow:
    return KernelRow(account_id, period, "EUR", amount_minor, row_id, "batch-1")


def variance_of(line):
    assert line.variance is not None
    return line


def snapshot(*datasets: Dataset, comparison_basis: str | None = None):
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=datasets,
        model_version="0.3.0",
        comparison_basis=comparison_basis,
    )


def by_code(snapshot, period=PERIOD):
    return {line.account_code: line for line in variance_lines(snapshot, period)}


def test_revenue_favourability_in_both_directions() -> None:
    snap = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("REV-001", 110000, "r1"),  # above budget -> better
                row("REV-002", 90000, "r2"),  # below budget -> worse
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("REV-001", 100000, "r3"),
                row("REV-002", 100000, "r4"),
            ),
        ),
    )
    lines = by_code(snap)
    assert variance_of(lines["REV-001"]).variance.amount == Decimal("100.00")
    assert lines["REV-001"].favourability is Favourability.FAVOURABLE
    assert variance_of(lines["REV-002"]).variance.amount == Decimal("-100.00")
    assert lines["REV-002"].favourability is Favourability.UNFAVOURABLE


def test_cost_favourability_in_both_directions() -> None:
    snap = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("COGS-001", 110000, "r1"),  # overspend -> worse
                row("OPEX-001", 90000, "r2"),  # underspend -> better
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("COGS-001", 100000, "r3"),
                row("OPEX-001", 100000, "r4"),
            ),
        ),
    )
    lines = by_code(snap)
    assert lines["COGS-001"].favourability is Favourability.UNFAVOURABLE
    assert lines["OPEX-001"].favourability is Favourability.FAVOURABLE


def test_operating_result_favourability_in_both_directions_ac36() -> None:
    # Positive result variance: actual result above budget -> Favourable.
    favourable = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("REV-001", 120000, "r1"),
                row("COGS-001", 20000, "r2"),
                row("OPEX-001", 50000, "r3"),
                row("REV-002", 0, "r3b"),
                row("OPEX-002", 0, "r3c"),
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("REV-001", 100000, "r4"),
                row("COGS-001", 20000, "r5"),
                row("OPEX-001", 50000, "r6"),
                row("REV-002", 0, "r6b"),
                row("OPEX-002", 0, "r6c"),
            ),
        ),
    )
    operating = next(
        line for line in variance_lines(favourable, PERIOD) if line.kind == "operating_result"
    )
    assert variance_of(operating).variance.amount == Decimal("200.00")
    assert operating.favourability is Favourability.FAVOURABLE
    assert operating.sign_rule == "profit_type"

    # Negative result variance: actual result below budget -> Unfavourable.
    unfavourable = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("REV-001", 100000, "r1"),
                row("COGS-001", 30000, "r2"),
                row("OPEX-001", 50000, "r3"),
                row("REV-002", 0, "r3b"),
                row("OPEX-002", 0, "r3c"),
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("REV-001", 100000, "r4"),
                row("COGS-001", 20000, "r5"),
                row("OPEX-001", 50000, "r6"),
                row("REV-002", 0, "r6b"),
                row("OPEX-002", 0, "r6c"),
            ),
        ),
    )
    operating = next(
        line for line in variance_lines(unfavourable, PERIOD) if line.kind == "operating_result"
    )
    assert variance_of(operating).variance.amount == Decimal("-100.00")
    assert operating.favourability is Favourability.UNFAVOURABLE


def test_zero_variance_is_neutral() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget", "budget", (row("REV-001", 100000, "r2"),)),
    )
    line = by_code(snap)["REV-001"]
    assert variance_of(line).variance.amount == Decimal("0")
    assert line.favourability is Favourability.NEUTRAL
    assert line.variance_pct == Decimal("0")


def test_zero_budget_never_produces_a_ratio() -> None:
    snap = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("OPEX-002", 30000, "r1"),  # actual spend with no budget
                row("REV-001", 100000, "r2"),
                row("COGS-001", 20000, "r3"),
                row("OPEX-001", 50000, "r4"),
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("OPEX-002", 0, "r5"),  # a budgeted zero, not missing data
                row("REV-001", 100000, "r6"),
                row("COGS-001", 20000, "r7"),
                row("OPEX-001", 50000, "r8"),
            ),
        ),
    )
    line = by_code(snap)["OPEX-002"]
    assert line.budget.is_zero() and line.budget is not None
    assert variance_of(line).variance.amount == Decimal("300.00")
    assert line.favourability is Favourability.UNFAVOURABLE
    assert line.variance_pct is None
    assert line.variance_pct_presented is None
    assert line.zero_budget is True


def test_missing_actual_and_missing_budget_reasons() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget", "budget", (row("REV-002", 90000, "r2"),)),
    )
    lines = by_code(snap)
    assert lines["REV-001"].missing_reason == "missing_budget"
    assert lines["REV-001"].variance is None
    assert lines["REV-001"].favourability is None
    assert lines["REV-002"].missing_reason == "missing_actual"
    # OPEX-002 is missing on both sides.
    assert lines["OPEX-002"].missing_reason == "missing_both"


def test_subtotal_variance_is_unavailable_when_an_input_is_missing() -> None:
    snap = snapshot(
        Dataset(
            "actual",
            "actual",
            (
                row("REV-001", 100000, "r1"),
                row("COGS-001", 30000, "r2"),
                row("REV-002", 0, "r2b"),
                # OPEX-001 and OPEX-002 actual missing, budget present.
            ),
        ),
        Dataset(
            "budget",
            "budget",
            (
                row("REV-001", 90000, "r3"),
                row("COGS-001", 30000, "r4"),
                row("OPEX-001", 40000, "r5"),
                row("REV-002", 0, "r5b"),
                row("OPEX-002", 0, "r6"),
            ),
        ),
    )
    operating = next(
        line for line in variance_lines(snap, PERIOD) if line.kind == "operating_result"
    )
    assert operating.actual is None
    assert operating.variance is None
    assert operating.missing_reason == "missing_actual"


def test_percentage_sign_matches_the_variance_even_with_a_negative_budget() -> None:
    # A negative budget (a planned rebate line): the ratio's sign must match
    # the variance sign, so the denominator is the absolute budget.
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget", "budget", (row("REV-001", -50000, "r2"),)),
    )
    line = by_code(snap)["REV-001"]
    assert variance_of(line).variance.amount == Decimal("1500.00")
    assert line.variance_pct == Decimal("1500.00") / Decimal("500.00")
    assert line.variance_pct > 0


def test_comparison_basis_is_recorded_on_every_line() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget", "budget", (row("REV-001", 90000, "r2"),)),
    )
    for line in variance_lines(snap, PERIOD):
        assert line.comparison_basis == "actual_vs_budget"
        assert line.formula == "actual(actual) - budget"


def test_scenario_basis_is_used_when_selected_explicitly() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget", "budget", (row("REV-001", 90000, "r2"),)),
        Dataset("downside", "scenario", (row("REV-001", 80000, "r3"),)),
        comparison_basis="downside",
    )
    lines = by_code(snap)
    assert variance_of(lines["REV-001"]).variance.amount == Decimal("200.00")
    assert lines["REV-001"].comparison_basis == "actual_vs_downside"


def test_no_dataset_matches_an_unknown_basis() -> None:
    snap = snapshot(
        Dataset("actual", "actual", (row("REV-001", 100000, "r1"),)),
        Dataset("budget", "budget", (row("REV-001", 90000, "r2"),)),
    )
    with pytest.raises(Exception, match="matches no dataset"):
        snap.basis("forecast")
