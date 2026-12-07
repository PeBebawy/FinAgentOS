"""Unit tests of contribution ranking (B5.2, AC-5.1-AC-5.5).

Every expected amount is hand-derived from the raw minor-unit inputs and the
PRD identity ``total = sum(contributions) + other + residual``; the kernel is
never used to produce an expectation.

The chart below is used throughout:

| Account  | Type    | Actual | Budget | Natural V | Impact on GP | Impact on OR |
|----------|---------|--------|--------|-----------|--------------|--------------|
| REV-001  | REVENUE | 1200.00| 1000.00|  +200.00  | +200.00      | +200.00      |
| REV-002  | REVENUE |  500.00|  600.00|  -100.00  | -100.00      | -100.00      |
| COGS-001 | COGS    |  300.00|  200.00|  +100.00  | -100.00      | -100.00      |
| COGS-002 | COGS    |  800.00|  860.00|   -60.00  |  +60.00      |  +60.00      |
| OPEX-001 | OPEX    |  400.00|  350.00|   +50.00  | excluded     |  -50.00      |

Gross profit V = 200 - 100 + 60 = +60.00.  Operating result V = 60 - 50 =
+10.00.  The derived parent is never a contribution row.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    DEFAULT_MATERIALITY_RATE,
    AccountValue,
    Dataset,
    KernelLineage,
    KernelRow,
    RankingStatus,
    Snapshot,
    build_snapshot,
    contributions,
    drill_through,
)

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Services revenue", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account("COGS-002", "Payment fees", AccountType.COGS, ordinal=21),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)

ACTUAL = (
    KernelRow("REV-001", PERIOD, "EUR", 120_000, "a-rev-1", "batch-a", "sha-a"),
    KernelRow("REV-002", PERIOD, "EUR", 50_000, "a-rev-2", "batch-a", "sha-a"),
    KernelRow("COGS-001", PERIOD, "EUR", 30_000, "a-cogs-1", "batch-a", "sha-a"),
    KernelRow("COGS-002", PERIOD, "EUR", 80_000, "a-cogs-2", "batch-a", "sha-a"),
    KernelRow("OPEX-001", PERIOD, "EUR", 40_000, "a-opex-1", "batch-a", "sha-a"),
)
BUDGET = (
    KernelRow("REV-001", PERIOD, "EUR", 100_000, "b-rev-1", "batch-b", "sha-b"),
    KernelRow("REV-002", PERIOD, "EUR", 60_000, "b-rev-2", "batch-b", "sha-b"),
    KernelRow("COGS-001", PERIOD, "EUR", 20_000, "b-cogs-1", "batch-b", "sha-b"),
    KernelRow("COGS-002", PERIOD, "EUR", 86_000, "b-cogs-2", "batch-b", "sha-b"),
    KernelRow("OPEX-001", PERIOD, "EUR", 35_000, "b-opex-1", "batch-b", "sha-b"),
)


def snapshot(
    actual_rows: tuple[KernelRow, ...] = ACTUAL,
    budget_rows: tuple[KernelRow, ...] = BUDGET,
) -> Snapshot:
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", actual_rows),
            Dataset("budget", "budget", budget_rows),
        ),
        model_version="0.5.0",
    )


def money(value: Money | None) -> Money:
    assert value is not None
    return value


def test_gross_profit_ranks_leaves_by_absolute_signed_impact_and_preserves_sign() -> None:
    ranking = contributions(snapshot(), PERIOD, "GP-001")

    assert ranking.status is RankingStatus.OK
    assert money(ranking.total_variance).amount == Decimal("60")
    # +200, then the -100 tie (COGS-001 before REV-002), then +60.
    assert [row.account_code for row in ranking.contributions] == [
        "REV-001",
        "COGS-001",
        "REV-002",
        "COGS-002",
    ]
    assert [row.signed_contribution.amount for row in ranking.contributions] == [
        Decimal("200"),
        Decimal("-100"),
        Decimal("-100"),
        Decimal("60"),
    ]
    assert [row.favourability for row in ranking.contributions] == [
        Favourability.FAVOURABLE,
        Favourability.UNFAVOURABLE,
        Favourability.UNFAVOURABLE,
        Favourability.FAVOURABLE,
    ]
    # The parent subtotal itself is never a contribution: no double counting.
    assert all(row.account_type != AccountType.GROSS_PROFIT.value for row in ranking.rows)
    assert "GP-001" not in {row.account_id for row in ranking.rows}


def test_operating_result_adds_opex_and_never_the_gross_profit_parent() -> None:
    ranking = contributions(snapshot(), PERIOD, "operating_result")

    assert money(ranking.total_variance).amount == Decimal("10")
    assert {row.account_id for row in ranking.contributions} == {
        "REV-001",
        "REV-002",
        "COGS-001",
        "COGS-002",
        "OPEX-001",
    }
    assert "GP-001" not in {row.account_id for row in ranking.rows}
    assert sum(row.signed_contribution.amount for row in ranking.rows) == Decimal("10")
    assert ranking.other is not None
    assert ranking.other.signed_contribution.is_zero()


def test_leaf_selection_uses_the_accounts_own_variance() -> None:
    ranking = contributions(snapshot(), PERIOD, "COGS-001")

    assert len(ranking.contributions) == 1
    row = ranking.contributions[0]
    assert row.account_id == "COGS-001"
    assert row.signed_contribution.amount == Decimal("100")
    assert row.impact_sign == 1
    assert row.favourability is Favourability.UNFAVOURABLE
    assert money(ranking.total_variance).amount == Decimal("100")


def test_default_materiality_is_one_percent_of_absolute_unfavourable_variance() -> None:
    ranking = contributions(snapshot(), PERIOD, "GP-001")

    # Unfavourable contributions: COGS-001 -100 and REV-002 -100 -> basis 200.
    assert money(ranking.materiality_basis).amount == Decimal("200")
    assert money(ranking.materiality_threshold).amount == Decimal("2")
    assert ranking.materiality_rate == DEFAULT_MATERIALITY_RATE == Decimal("0.01")


def test_minimum_threshold_is_one_minor_unit_when_basis_is_zero() -> None:
    actual = (KernelRow("REV-001", PERIOD, "EUR", 10_500, "a", "batch-a"),)
    budget = (KernelRow("REV-001", PERIOD, "EUR", 10_000, "b", "batch-b"),)
    ranking = contributions(snapshot(actual, budget), PERIOD, "REV-001")

    assert money(ranking.materiality_basis).amount == Decimal("0")
    assert money(ranking.materiality_threshold).amount == Decimal("0.01")


def test_top_n_reconciles_a_signed_other_row() -> None:
    ranking = contributions(snapshot(), PERIOD, "GP-001", top_n=2)

    assert [row.account_code for row in ranking.contributions] == ["REV-001", "COGS-001"]
    assert [row.rank for row in ranking.contributions] == [1, 2]
    assert ranking.other is not None
    # REV-002 -100 + COGS-002 +60 = -40, aggregated unrounded and signed.
    assert ranking.other.signed_contribution.amount == Decimal("-40")
    assert ranking.other.is_other is True
    assert ranking.other.rank is None
    assert money(ranking.total_variance).amount == Decimal("60")
    assert money(ranking.sum_presented).amount == Decimal("60")
    assert money(ranking.rounding_residual).amount == Decimal("0")
    # 200 - 100 - 40 = 60 exactly.
    assert sum(row.signed_contribution.amount for row in ranking.rows) == Decimal("60")


def test_materiality_boundary_is_strictly_below_and_rounds_other_once() -> None:
    accounts = ACCOUNTS[:3]
    actual = (
        KernelRow("REV-001", PERIOD, "EUR", 10_000, "a1", "batch-a"),
        KernelRow("REV-002", PERIOD, "EUR", 10_001, "a2", "batch-a"),
        KernelRow("COGS-001", PERIOD, "EUR", 9_999, "a3", "batch-a"),
    )
    budget = (
        KernelRow("REV-001", PERIOD, "EUR", 0, "b1", "batch-b"),
        KernelRow("REV-002", PERIOD, "EUR", 0, "b2", "batch-b"),
        KernelRow("COGS-001", PERIOD, "EUR", 0, "b3", "batch-b"),
    )
    snap = build_snapshot(
        accounts=accounts,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", actual),
            Dataset("budget", "budget", budget),
        ),
        model_version="0.5.0",
    )
    ranking = contributions(
        snap, PERIOD, "gross_profit", materiality_threshold=Money(Decimal("100.00"), EUR)
    )

    # REV-001 = 100.00 (not below: material), REV-002 = 100.01 (material),
    # COGS-001 = 99.99 natural cost -> -99.99 impact (below: other).
    assert [row.account_code for row in ranking.contributions] == ["REV-002", "REV-001"]
    assert ranking.other is not None
    assert ranking.other.signed_contribution.amount == Decimal("-99.99")
    assert money(ranking.materiality_threshold).amount == Decimal("100.00")
    assert money(ranking.total_variance).amount == Decimal("100.02")


def test_zero_variance_is_explicit_and_not_a_zero_contribution() -> None:
    ranking = contributions(snapshot(ACTUAL, ACTUAL), PERIOD, "GP-001")

    assert ranking.status is RankingStatus.ZERO_VARIANCE
    assert ranking.missing_reason == "zero_variance"
    assert ranking.contributions == ()
    assert ranking.other is None
    assert money(ranking.total_variance).is_zero()
    assert ranking.total_presented == money(ranking.total_variance)


def test_missing_budget_is_explicit_missing_data_not_zero() -> None:
    ranking = contributions(snapshot(ACTUAL, ()), PERIOD, "GP-001")

    assert ranking.status is RankingStatus.MISSING_DATA
    assert ranking.missing_reason == "missing_budget"
    assert ranking.contributions == ()
    assert ranking.total_variance is None
    assert ranking.other is None


def test_multiple_source_rows_are_summed_once_and_all_evidence_is_preserved() -> None:
    extra = (*ACTUAL, KernelRow("COGS-001", PERIOD, "EUR", 5_000, "a-cogs-1b", "batch-a"))
    ranking = contributions(snapshot(extra, BUDGET), PERIOD, "COGS-001")

    row = ranking.contributions[0]
    assert row.actual == Money(Decimal("350.00"), EUR)
    assert row.budget == Money(Decimal("200.00"), EUR)
    assert row.signed_contribution == Money(Decimal("150.00"), EUR)
    assert [(e.dataset_label, e.row_id, e.amount.amount) for e in row.evidence] == [
        ("actual", "a-cogs-1", Decimal("300")),
        ("actual", "a-cogs-1b", Decimal("50")),
        ("budget", "b-cogs-1", Decimal("200")),
    ]
    assert row.sort_row_id == "a-cogs-1"


def test_drill_through_exposes_account_period_datasets_and_source_rows() -> None:
    ranking = contributions(snapshot(), PERIOD, "GP-001")
    row = drill_through(ranking, "2026-11:contribution:GP-001:REV-001")

    assert row.account_id == "REV-001"
    assert row.period_id == PERIOD
    assert row.evidence_status == "available"
    assert [(e.dataset_label, e.dataset_kind, e.row_id) for e in row.evidence] == [
        ("actual", "actual", "a-rev-1"),
        ("budget", "budget", "b-rev-1"),
    ]
    assert [e.account_id for e in row.evidence] == ["REV-001", "REV-001"]
    assert [e.period_id for e in row.evidence] == [PERIOD, PERIOD]
    assert [e.amount.amount for e in row.evidence] == [Decimal("1200"), Decimal("1000")]
    assert [e.batch_id for e in row.evidence] == ["batch-a", "batch-b"]
    assert [e.source_sha256 for e in row.evidence] == ["sha-a", "sha-b"]


def test_drill_through_preserves_per_row_dimensions_and_missing_values() -> None:
    actual = (
        KernelRow(
            "REV-001",
            PERIOD,
            "EUR",
            120_000,
            "a-rev-1",
            "batch-a",
            "sha-a",
            (("vendor", "Acme"), ("cost_centre", "CC-100")),
        ),
        KernelRow(
            "REV-001",
            PERIOD,
            "EUR",
            5_000,
            "a-rev-1b",
            "batch-a",
            "sha-a",
            (("cost_centre", "CC-200"),),
        ),
        KernelRow("REV-001", PERIOD, "EUR", 2_500, "a-rev-1c", "batch-a", "sha-a"),
    )
    budget = (
        KernelRow(
            "REV-001",
            PERIOD,
            "EUR",
            100_000,
            "b-rev-1",
            "batch-b",
            "sha-b",
            (("vendor", "Beta"),),
        ),
    )
    ranking = contributions(snapshot(actual, budget), PERIOD, "REV-001")

    row = drill_through(ranking, "2026-11:contribution:REV-001:REV-001")
    assert row.signed_contribution.amount == Decimal("275")
    assert [(e.dataset_label, e.row_id, e.amount.amount) for e in row.evidence] == [
        ("actual", "a-rev-1", Decimal("1200")),
        ("actual", "a-rev-1b", Decimal("50")),
        ("actual", "a-rev-1c", Decimal("25")),
        ("budget", "b-rev-1", Decimal("1000")),
    ]
    # Each source row keeps its own dimensions; None was invented for a row
    # that never carried them.
    assert [e.dimension_map for e in row.evidence] == [
        {"cost_centre": "CC-100", "vendor": "Acme"},
        {"cost_centre": "CC-200"},
        {},
        {"vendor": "Beta"},
    ]
    assert row.evidence[2].dimensions == ()
    assert "cost_centre" not in row.evidence[3].dimension_map


def test_unavailable_evidence_keeps_the_number_but_never_invents_a_row() -> None:
    actual_value = AccountValue(
        "COGS-001",
        PERIOD,
        Money(Decimal("300.00"), EUR),
        KernelLineage("0.5.0", ("batch-a",), ("a-cogs-1",), ("sha-a",), "COGS-001", "manual"),
    )
    budget_value = AccountValue(
        "COGS-001",
        PERIOD,
        Money(Decimal("200.00"), EUR),
        KernelLineage("0.5.0", ("batch-b",), ("b-cogs-1",), ("sha-b",), "COGS-001", "manual"),
    )
    snap = Snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(Dataset("actual", "actual", ()), Dataset("budget", "budget", ())),
        actual_label="actual",
        comparison_basis="budget",
        model_version="0.5.0",
        drivers=(),
        _values={
            ("actual", "COGS-001", PERIOD): actual_value,
            ("budget", "COGS-001", PERIOD): budget_value,
        },
        _driver_map={},
    )
    ranking = contributions(snap, PERIOD, "COGS-001")

    assert len(ranking.contributions) == 1
    row = ranking.contributions[0]
    assert row.signed_contribution.amount == Decimal("100")
    assert row.evidence == ()
    assert row.evidence_status == "unavailable"


def test_top_n_zero_puts_every_material_contribution_in_other() -> None:
    ranking = contributions(snapshot(), PERIOD, "GP-001", top_n=0)

    assert ranking.contributions == ()
    assert ranking.other is not None
    assert ranking.other.signed_contribution.amount == Decimal("60")
    assert money(ranking.total_variance).amount == Decimal("60")
    assert ranking.rounding_residual is not None
    assert ranking.residual_bound_minor_units == Decimal("0.5")


def test_invalid_inputs_are_refused() -> None:
    snap = snapshot()
    with pytest.raises(ValueError):
        contributions(snap, PERIOD, "GP-001", top_n=-1)
    with pytest.raises(ValueError):
        contributions(snap, PERIOD, "GP-001", materiality_rate=Decimal("-0.01"))
    with pytest.raises(ValueError):
        contributions(
            snap,
            PERIOD,
            "GP-001",
            materiality_threshold=Money(Decimal("1.00"), Currency.of("USD")),
        )
