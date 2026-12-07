"""Property tests of contribution ranking (B5.2, AC-5.1-AC-5.5).

The oracles are exact identities, not a second implementation:

* signed contributions plus the signed "other" row equal the authoritative
  variance, and the presented identity holds within the documented bound;
* the ranking is descending by absolute impact with the documented
  account-id tie-break;
* every non-neutral account appears exactly once, and materiality moves a
  contribution to "other" only when its absolute impact is strictly below
  the threshold;
* each row's evidence sums exactly to its actual and budget amounts;
* input-row order never changes the result.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import (
    Dataset,
    KernelRow,
    RankingStatus,
    Snapshot,
    build_snapshot,
    contributions,
)

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account("COGS-002", "Payment fees", AccountType.COGS, ordinal=21),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)


def make_snapshot(
    actual: tuple[int, int, int],
    budget: tuple[int, int, int],
    *,
    reverse: bool = False,
) -> Snapshot:
    actual_rows: tuple[KernelRow, ...] = (
        KernelRow("REV-001", PERIOD, "EUR", actual[0], "a1", "batch-a"),
        KernelRow("COGS-001", PERIOD, "EUR", actual[1], "a2", "batch-a"),
        KernelRow("COGS-002", PERIOD, "EUR", actual[2], "a3", "batch-a"),
    )
    budget_rows: tuple[KernelRow, ...] = (
        KernelRow("REV-001", PERIOD, "EUR", budget[0], "b1", "batch-b"),
        KernelRow("COGS-001", PERIOD, "EUR", budget[1], "b2", "batch-b"),
        KernelRow("COGS-002", PERIOD, "EUR", budget[2], "b3", "batch-b"),
    )
    if reverse:
        actual_rows = tuple(reversed(actual_rows))
        budget_rows = tuple(reversed(budget_rows))
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", actual_rows),
            Dataset("budget", "budget", budget_rows),
        ),
        model_version="0.5.0",
    )


def expected_total(actual: tuple[int, int, int], budget: tuple[int, int, int]) -> int:
    """Return gross profit variance in minor units: +revenue -COGS -COGS."""
    return (actual[0] - budget[0]) - (actual[1] - budget[1]) - (actual[2] - budget[2])


def money(value: Money | None) -> Money:
    assert value is not None
    return value


@given(
    a1=st.integers(min_value=-100_000, max_value=100_000),
    a2=st.integers(min_value=-100_000, max_value=100_000),
    a3=st.integers(min_value=-100_000, max_value=100_000),
    b1=st.integers(min_value=-100_000, max_value=100_000),
    b2=st.integers(min_value=-100_000, max_value=100_000),
    b3=st.integers(min_value=-100_000, max_value=100_000),
    top_n=st.integers(min_value=0, max_value=3),
)
def test_reconciliation_and_ranking_order(
    a1: int, a2: int, a3: int, b1: int, b2: int, b3: int, top_n: int
) -> None:
    actual = (a1, a2, a3)
    budget = (b1, b2, b3)
    ranking = contributions(make_snapshot(actual, budget), PERIOD, "GP-001", top_n=top_n)
    expected = expected_total(actual, budget)

    assert money(ranking.total_variance).to_minor_units() == expected
    if expected == 0:
        assert ranking.status is RankingStatus.ZERO_VARIANCE
        assert ranking.rows == ()
        return
    assert ranking.status is RankingStatus.OK
    assert sum(row.signed_contribution.to_minor_units() for row in ranking.rows) == expected
    assert (
        money(ranking.sum_presented).to_minor_units()
        == money(ranking.total_presented).to_minor_units()
    )
    assert money(ranking.rounding_residual).is_zero()
    assert ranking.residual_bound_minor_units is not None
    assert Decimal(abs(money(ranking.rounding_residual).to_minor_units())) <= (
        ranking.residual_bound_minor_units
    )

    keys = [
        (-row.absolute_contribution.to_minor_units(), row.account_id or "")
        for row in ranking.contributions
    ]
    assert keys == sorted(keys)


@given(
    a=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
    b=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
)
def test_every_non_neutral_account_appears_exactly_once_with_no_threshold(
    a: tuple[int, int, int], b: tuple[int, int, int]
) -> None:
    ranking = contributions(
        make_snapshot(a, b),
        PERIOD,
        "GP-001",
        materiality_threshold=Money(Decimal("0"), EUR),
    )
    expected = expected_total(a, b)
    if expected == 0:
        assert ranking.status is RankingStatus.ZERO_VARIANCE
        return

    active = {
        "REV-001": a[0] - b[0],
        "COGS-001": -(a[1] - b[1]),
        "COGS-002": -(a[2] - b[2]),
    }
    non_neutral = {code for code, value in active.items() if value != 0}
    assert {row.account_id for row in ranking.contributions} == non_neutral
    assert len(ranking.contributions) == len(non_neutral)
    assert ranking.neutral_count == len(active) - len(non_neutral)
    assert ranking.other is not None
    assert ranking.other.signed_contribution.is_zero()


@given(
    a=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
    b=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
    threshold_minor=st.integers(min_value=0, max_value=50_000),
)
def test_materiality_boundary_is_strictly_below(
    a: tuple[int, int, int], b: tuple[int, int, int], threshold_minor: int
) -> None:
    ranking = contributions(
        make_snapshot(a, b),
        PERIOD,
        "GP-001",
        top_n=None,
        materiality_threshold=Money.from_minor_units(threshold_minor, EUR),
    )
    if ranking.status is not RankingStatus.OK:
        return

    threshold = Decimal(threshold_minor)
    active = {
        "REV-001": a[0] - b[0],
        "COGS-001": -(a[1] - b[1]),
        "COGS-002": -(a[2] - b[2]),
    }
    material = {code for code, value in active.items() if value != 0 and abs(value) >= threshold}
    assert {row.account_id for row in ranking.contributions} == material
    assert ranking.other is not None
    below = sum(abs(value) for value in active.values() if value != 0 and abs(value) < threshold)
    assert abs(ranking.other.signed_contribution.to_minor_units()) <= below
    assert sum(row.signed_contribution.to_minor_units() for row in ranking.rows) == expected_total(
        a, b
    )


@given(
    a=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
    b=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
)
def test_evidence_sums_to_each_contribution_amount(
    a: tuple[int, int, int], b: tuple[int, int, int]
) -> None:
    ranking = contributions(make_snapshot(a, b), PERIOD, "GP-001")
    if ranking.status is not RankingStatus.OK:
        return

    for row in ranking.contributions:
        assert row.evidence_status == "available"
        actual = sum(e.amount.to_minor_units() for e in row.evidence if e.dataset_label == "actual")
        budget = sum(e.amount.to_minor_units() for e in row.evidence if e.dataset_label == "budget")
        assert row.actual is not None
        assert row.budget is not None
        assert actual == row.actual.to_minor_units()
        assert budget == row.budget.to_minor_units()
        assert row.variance is not None
        assert row.variance.to_minor_units() == actual - budget


@given(
    a=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
    b=st.tuples(
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
        st.integers(min_value=-100_000, max_value=100_000),
    ),
)
def test_input_row_order_does_not_change_the_ranking(
    a: tuple[int, int, int], b: tuple[int, int, int]
) -> None:
    forward = contributions(make_snapshot(a, b), PERIOD, "GP-001", top_n=2)
    backward = contributions(make_snapshot(a, b, reverse=True), PERIOD, "GP-001", top_n=2)

    assert forward.rows == backward.rows
    assert forward.total_variance == backward.total_variance
    assert forward.materiality_threshold == backward.materiality_threshold
    assert forward.lineage_row_ids == backward.lineage_row_ids
