"""Golden fixture: contribution ranking of a hand-calculated gross profit (B5.2).

The expected values are derived by hand in this docstring and in the table
below; they are never produced by calling the kernel twice.

Raw inputs (EUR, minor unit = 0.01):

| Account  | Type    | Actual  | Budget  | Natural variance | Impact on gross profit |
|----------|---------|---------|---------|------------------|------------------------|
| REV-001  | REVENUE | 1,200.00| 1,000.00|  +200.00         | +200.00                |
| REV-002  | REVENUE |   500.00|   600.00|  -100.00         | -100.00                |
| COGS-001 | COGS    |   300.00|   200.00|  +100.00         | -100.00                |
| COGS-002 | COGS    |   800.00|   860.00|   -60.00         |  +60.00                |

Gross profit: actual 1200 + 500 - 300 - 800 = 600.00;
budget 1000 + 600 - 200 - 860 = 540.00; V = +60.00.

Contributions (signed impact): +200.00, -100.00, -100.00, +60.00.
Absolute order: 200, then the -100 tie broken by account id
(COGS-001 before REV-002), then 60.  With top N = 2:

    ranked          REV-001 +200.00
                    COGS-001 -100.00
    other           REV-002 -100.00 + COGS-002 +60.00 = -40.00
    reconciliation  200.00 - 100.00 - 40.00 = 60.00 = V

Unfavourable signed contributions are COGS-001 (-100) and REV-002 (-100),
so the U-9 basis is 200.00 and the default threshold is
max(1 % x 200.00, 0.01) = 2.00.  Every contribution clears it, so "other"
contains only the top-N overflow.
"""

from __future__ import annotations

from decimal import Decimal

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability
from finagentos.kernel import Dataset, KernelRow, build_snapshot, contributions, drill_through

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("REV-002", "Services revenue", AccountType.REVENUE, ordinal=11),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account("COGS-002", "Payment fees", AccountType.COGS, ordinal=21),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)

ACTUAL = (
    KernelRow("REV-001", PERIOD, "EUR", 120_000, "a-rev-1", "batch-a", "sha-a"),
    KernelRow("REV-002", PERIOD, "EUR", 50_000, "a-rev-2", "batch-a", "sha-a"),
    KernelRow("COGS-001", PERIOD, "EUR", 30_000, "a-cogs-1", "batch-a", "sha-a"),
    KernelRow("COGS-002", PERIOD, "EUR", 80_000, "a-cogs-2", "batch-a", "sha-a"),
)
BUDGET = (
    KernelRow("REV-001", PERIOD, "EUR", 100_000, "b-rev-1", "batch-b", "sha-b"),
    KernelRow("REV-002", PERIOD, "EUR", 60_000, "b-rev-2", "batch-b", "sha-b"),
    KernelRow("COGS-001", PERIOD, "EUR", 20_000, "b-cogs-1", "batch-b", "sha-b"),
    KernelRow("COGS-002", PERIOD, "EUR", 86_000, "b-cogs-2", "batch-b", "sha-b"),
)


def build():
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", ACTUAL),
            Dataset("budget", "budget", BUDGET),
        ),
        model_version="0.5.0",
    )


def test_golden_gross_profit_contribution_ranking() -> None:
    ranking = contributions(build(), PERIOD, "GP-001", top_n=2)

    assert ranking.status.value == "ok"
    assert ranking.selected_line_kind.value == "gross_profit"
    assert ranking.total_variance == Money(Decimal("60.00"), EUR)
    assert ranking.total_presented == Money(Decimal("60.00"), EUR)
    assert ranking.materiality_basis == Money(Decimal("200.00"), EUR)
    assert ranking.materiality_threshold == Money(Decimal("2.00"), EUR)
    assert ranking.materiality_threshold_presented == Money(Decimal("2.00"), EUR)

    assert [(row.rank, row.account_code) for row in ranking.contributions] == [
        (1, "REV-001"),
        (2, "COGS-001"),
    ]
    assert [row.signed_contribution for row in ranking.contributions] == [
        Money(Decimal("200.00"), EUR),
        Money(Decimal("-100.00"), EUR),
    ]
    assert [row.favourability for row in ranking.contributions] == [
        Favourability.FAVOURABLE,
        Favourability.UNFAVOURABLE,
    ]
    assert ranking.other is not None
    assert ranking.other.signed_contribution == Money(Decimal("-40.00"), EUR)
    assert ranking.sum_presented == Money(Decimal("60.00"), EUR)
    assert ranking.rounding_residual == Money(Decimal("0.00"), EUR)
    assert ranking.residual_bound_minor_units == Decimal("1.5")

    assert sum(row.signed_contribution.amount for row in ranking.rows) == Decimal("60.00")
    assert ranking.lineage_row_ids == (
        "a-cogs-1",
        "a-cogs-2",
        "a-rev-1",
        "a-rev-2",
        "b-cogs-1",
        "b-cogs-2",
        "b-rev-1",
        "b-rev-2",
    )


def test_golden_drill_through_rows_are_the_raw_evidence() -> None:
    ranking = contributions(build(), PERIOD, "GP-001", top_n=2)
    row = drill_through(ranking, "2026-11:contribution:GP-001:COGS-001")

    assert row.account_id == "COGS-001"
    assert row.account_type == "cogs"
    assert row.impact_sign == -1
    assert row.variance == Money(Decimal("100.00"), EUR)
    assert row.signed_contribution == Money(Decimal("-100.00"), EUR)
    assert row.evidence_status == "available"
    assert [(e.dataset_label, e.row_id, e.amount.amount) for e in row.evidence] == [
        ("actual", "a-cogs-1", Decimal("300")),
        ("budget", "b-cogs-1", Decimal("200")),
    ]
