"""Property tests of the kernel (B3).

Generated scenarios assert the invariants that fail expensively later
(PRD §10.1: zero property-invariant violations over >= 10 000 generated
scenarios).  The registered Hypothesis profile lives in ``tests/conftest.py``
(``max_examples=1000``); with the five properties below this file generates
5 000 scenarios, and the golden + unit suites add their own deterministic
cases.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from finagentos.domain.accounts import Account, AccountCategory, AccountType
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

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Service revenue", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)

# Minor-unit amounts within a sane 64-bit range: -10^9..10^9 minor units.
AMOUNTS = st.integers(min_value=-(10**9), max_value=10**9)
BOUNDS = st.integers(min_value=0, max_value=10**9)


def dataset(kind: str, label: str, amounts: dict[str, int], tag: str):
    rows = tuple(
        KernelRow(code, PERIOD, "EUR", amount, f"{tag}-{code}", f"batch-{label}")
        for code, amount in amounts.items()
    )
    return Dataset(label, kind, rows)


def variance_of(line):
    assert line.variance is not None
    return line


def build_snapshot_with(actual_amounts, budget_amounts, reverse: bool = False):
    actual = dataset("actual", "actual", actual_amounts, "a")
    budget = dataset("budget", "budget", budget_amounts, "b")
    if reverse:
        actual = Dataset("actual", "actual", tuple(reversed(actual.rows)))
        budget = Dataset("budget", "budget", tuple(reversed(budget.rows)))
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(actual, budget),
        model_version="0.3.0",
    )


@given(
    revenue_1=AMOUNTS,
    revenue_2=AMOUNTS,
    cogs=BOUNDS,
    opex_1=BOUNDS,
    opex_2=BOUNDS,
)
def test_articulation_holds_for_generated_pnl(revenue_1, revenue_2, cogs, opex_1, opex_2) -> None:
    snapshot = build_snapshot_with(
        {
            "REV-001": revenue_1,
            "REV-002": revenue_2,
            "COGS-001": cogs,
            "OPEX-001": opex_1,
        },
        {
            "REV-001": revenue_2,
            "REV-002": revenue_1,
            "COGS-001": cogs,
            "OPEX-001": opex_2,
        },
    )
    stmt = pnl_lines(snapshot, PERIOD)
    gp = stmt.gross_profit()
    operating = stmt.operating_result()
    # Hand-derived identity, asserted on the kernel's exact values.
    assert gp.actual is not None
    assert gp.actual.amount == (Decimal(revenue_1 + revenue_2) - Decimal(cogs)) / 100
    assert operating.actual is not None
    assert operating.actual.amount == (Decimal(revenue_1 + revenue_2 - cogs - opex_1)) / 100
    from finagentos.kernel import articulation_residual

    assert articulation_residual(stmt, "actual") == Decimal("0")
    assert articulation_residual(stmt, "budget") == Decimal("0")


@given(
    actual=AMOUNTS,
    budget=st.one_of(AMOUNTS, st.none()),
    revenue=st.booleans(),
)
def test_variance_identity_and_favourability(actual, budget, revenue) -> None:
    amounts = {"REV-001": 0, "REV-002": 0, "COGS-001": 0, "OPEX-001": 0}
    budget_amounts = dict(amounts)
    code = "REV-001" if revenue else "COGS-001"
    amounts[code] = actual
    if budget is not None:
        budget_amounts[code] = budget
    else:
        budget_amounts.pop(code, None)  # the budget is genuinely missing
    snapshot = build_snapshot_with(amounts, budget_amounts)
    line = next(item for item in variance_lines(snapshot, PERIOD) if item.account_code == code)
    # Variance is always actual - budget (PRD §7.3).
    if budget is None:
        assert line.variance is None
        assert line.favourability is None
        assert line.missing_reason == "missing_budget"
        return
    expected = (Decimal(actual) - Decimal(budget)) / 100
    assert variance_of(line).variance.amount == expected
    if expected == 0:
        assert line.favourability is Favourability.NEUTRAL
    elif revenue:
        # Profit type: positive is favourable.
        assert line.favourability is (
            Favourability.FAVOURABLE if expected > 0 else Favourability.UNFAVOURABLE
        )
    else:
        # Cost type: positive is unfavourable.
        assert line.favourability is (
            Favourability.UNFAVOURABLE if expected > 0 else Favourability.FAVOURABLE
        )
    # A zero budget never produces a ratio (AC-3.3).
    if budget == 0:
        assert line.variance_pct is None
        assert line.zero_budget is True
    else:
        assert line.variance_pct is not None
        # The percentage sign matches the variance sign (abs denominator).
        assert (line.variance_pct > 0) == (expected > 0)


@given(
    revenue_1=AMOUNTS,
    revenue_2=AMOUNTS,
    cogs=BOUNDS,
    opex_1=BOUNDS,
    opex_2=BOUNDS,
)
def test_digest_is_independent_of_input_order(revenue_1, revenue_2, cogs, opex_1, opex_2) -> None:
    amounts = {
        "REV-001": revenue_1,
        "REV-002": revenue_2,
        "COGS-001": cogs,
        "OPEX-001": opex_1,
    }
    forward = build_snapshot_with(amounts, amounts, reverse=False)
    reversed_snapshot = build_snapshot_with(amounts, amounts, reverse=True)
    assert state_digest(forward) == state_digest(reversed_snapshot)
    stmt_a = pnl_lines(forward, PERIOD)
    stmt_b = pnl_lines(reversed_snapshot, PERIOD)
    assert [line.actual.amount for line in stmt_a.lines if line.actual] == [
        line.actual.amount for line in stmt_b.lines if line.actual
    ]


@given(revenue=AMOUNTS, cogs=BOUNDS, opex=BOUNDS)
def test_zero_budget_never_raises_and_never_divides(revenue, cogs, opex) -> None:
    actual = {
        "REV-001": revenue,
        "REV-002": 0,
        "COGS-001": cogs,
        "OPEX-001": opex,
    }
    budget = {
        "REV-001": 0,
        "REV-002": 0,
        "COGS-001": 0,
        "OPEX-001": 0,
    }
    snapshot = build_snapshot_with(actual, budget)
    for line in variance_lines(snapshot, PERIOD):
        # Every zero-budget line has a variance but no percentage.
        assert line.variance is not None
        assert line.variance_pct is None
        assert line.zero_budget is True


@given(
    revenue_1=AMOUNTS,
    revenue_2=AMOUNTS,
    cogs=BOUNDS,
    opex_1=BOUNDS,
    opex_2=BOUNDS,
)
def test_kernel_output_is_deterministic_across_recomputation(
    revenue_1, revenue_2, cogs, opex_1, opex_2
) -> None:
    amounts_a = {
        "REV-001": revenue_1,
        "REV-002": revenue_2,
        "COGS-001": cogs,
        "OPEX-001": opex_1,
    }
    amounts_b = {
        "REV-001": revenue_1,
        "REV-002": revenue_2,
        "COGS-001": cogs,
        "OPEX-001": opex_2,
    }
    first = build_snapshot_with(amounts_a, amounts_b)
    second = build_snapshot_with(amounts_a, amounts_b)
    assert state_digest(first) == state_digest(second)
    lines_a = variance_lines(first, PERIOD)
    lines_b = variance_lines(second, PERIOD)
    assert [
        (line.account_code, line.variance.amount if line.variance else None) for line in lines_a
    ] == [(line.account_code, line.variance.amount if line.variance else None) for line in lines_b]
