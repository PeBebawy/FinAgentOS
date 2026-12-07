"""Golden verification against authoritative kernel output (B6.1).

The kernel numbers are hand-calculated in the docstring below; the verifier
is compared against those numbers, never against a second verifier or a
reimplementation of the kernel.

Inputs (EUR, minor unit 0.01, period 2026-11):

| Account  | Type    | Actual (m.u.) | Budget (m.u.) |
|----------|---------|---------------|---------------|
| REV-001  | revenue | 120 000       | 100 000       |
| COGS-001 | cogs    |  50 000       |  60 000       |

Hand calculation:

    Revenue actual      1200.00
    Revenue budget      1000.00
    Revenue variance     200.00   (profit-type, > 0 -> favourable)
    Revenue pct            0.2    (200 / 1000, exact)
    Gross profit actual   700.00  (1200 - 500)
    Gross profit budget   400.00  (1000 - 600)
    Gross profit variance 300.00  (profit-type -> favourable)

A second snapshot sets the revenue budget to zero: the absolute variance is
100.00, the percentage is absent for reason ``zero_budget`` and no 0 % value
is invented (AC-3.3).
"""

from __future__ import annotations

from decimal import Decimal

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    Dataset,
    KernelRow,
    LineKind,
    Snapshot,
    VarianceLine,
    build_snapshot,
    state_digest,
    variance_lines,
)
from finagentos.verify import (
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FactCell,
    FactPack,
    FinancialClaim,
    Unit,
    UnitKind,
    verify_claim,
)

PERIOD = "2026-11"
EUR = Currency.of("EUR")
REGISTRY = "1.0.0"
MODEL_VERSION = "0.6.0"

ACCOUNTS = (
    Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
)


def row(account_id: str, amount_minor: int, row_id: str, dataset: str) -> KernelRow:
    return KernelRow(account_id, PERIOD, "EUR", amount_minor, row_id, f"batch-{dataset}")


def snapshot(*, revenue_budget_minor: int) -> Snapshot:
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    row("REV-001", 120_000, "a-rev", "actual"),
                    row("COGS-001", 50_000, "a-cogs", "actual"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    row("REV-001", revenue_budget_minor, "b-rev", "budget"),
                    row("COGS-001", 60_000, "b-cogs", "budget"),
                ),
            ),
        ),
        model_version=MODEL_VERSION,
    )


def variance_cells() -> tuple[VarianceLine, FactPack]:
    snap = snapshot(revenue_budget_minor=100_000)
    lines = {line.account_code: line for line in variance_lines(snap, PERIOD)}
    revenue = lines["REV-001"]
    gross_profit = next(
        line for line in variance_lines(snap, PERIOD) if line.kind is LineKind.GROSS_PROFIT
    )
    assert revenue.variance is not None
    assert revenue.variance_pct is not None
    assert gross_profit.variance is not None

    revenue_variance_cell = FactCell(
        snapshot_id="snap-golden",
        cell_key="variance:REV-001",
        metric_identity=revenue.metric_identity,
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=revenue.variance.amount,
        dataset_id="actual_vs_budget",
    )
    pct_cell = FactCell(
        snapshot_id="snap-golden",
        cell_key="variance:REV-001:pct",
        metric_identity=f"{revenue.metric_identity}:pct",
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.PERCENT),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=revenue.variance_pct,
        dataset_id="actual_vs_budget",
    )
    gross_profit_cell = FactCell(
        snapshot_id="snap-golden",
        cell_key="variance:gross_profit",
        metric_identity=gross_profit.metric_identity,
        account_id=None,
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=gross_profit.variance.amount,
        dataset_id="actual_vs_budget",
    )
    pack = FactPack.build(
        snapshot_id="snap-golden",
        state_digest=state_digest(snap),
        model_version=MODEL_VERSION,
        cells=(revenue_variance_cell, pct_cell, gross_profit_cell),
        row_ids=("a-rev", "a-cogs", "b-rev", "b-cogs"),
    )
    return revenue, pack


def claim(
    *,
    value: Decimal,
    cell: str,
    metric: str,
    account: str | None,
    unit: Unit,
    basis: ComparisonBasis = ComparisonBasis.BUDGET_VS_ACTUAL,
    direction: Direction = Direction.FAVOURABLE,
    period: str = PERIOD,
) -> FinancialClaim:
    return FinancialClaim(
        claim_id="golden-1",
        claim_type=ClaimType.FACT,
        text="The kernel-produced figure.",
        value=value,
        identity=ComparisonIdentity(
            metric_identity=metric,
            account_id=account,
            period=period,
            currency="EUR",
            unit=unit,
            comparison_basis=basis,
            direction=direction,
        ),
        evidence=Evidence(cell_ids=(cell,), row_ids=("a-rev",)),
    )


def test_revenue_variance_matches_the_hand_calculated_kernel_value() -> None:
    revenue, pack = variance_cells()
    verdict = verify_claim(
        claim(
            value=Decimal("200.00"),
            cell="variance:REV-001",
            metric=revenue.metric_identity,
            account="REV-001",
            unit=Unit(UnitKind.CURRENCY),
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.VERIFIED
    assert revenue.favourability is Favourability.FAVOURABLE


def test_revenue_percentage_matches_the_hand_calculated_value() -> None:
    revenue, pack = variance_cells()
    verdict = verify_claim(
        claim(
            value=Decimal("0.2"),
            cell="variance:REV-001:pct",
            metric=f"{revenue.metric_identity}:pct",
            account="REV-001",
            unit=Unit(UnitKind.PERCENT),
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.VERIFIED


def test_gross_profit_variance_is_verified_against_the_synthesised_kernel_line() -> None:
    _, pack = variance_cells()
    verdict = verify_claim(
        claim(
            value=Decimal("300.00"),
            cell="variance:gross_profit",
            metric="pnl:gross_profit:operating_result:2026-11",
            account=None,
            unit=Unit(UnitKind.CURRENCY),
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.VERIFIED


def test_wrong_golden_value_is_unsupported() -> None:
    revenue, pack = variance_cells()
    verdict = verify_claim(
        claim(
            value=Decimal("199.99"),
            cell="variance:REV-001",
            metric=revenue.metric_identity,
            account="REV-001",
            unit=Unit(UnitKind.CURRENCY),
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


def test_wrong_percentage_beyond_tolerance_is_unsupported() -> None:
    revenue, pack = variance_cells()
    verdict = verify_claim(
        claim(
            value=Decimal("0.25"),
            cell="variance:REV-001:pct",
            metric=f"{revenue.metric_identity}:pct",
            account="REV-001",
            unit=Unit(UnitKind.PERCENT),
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


def test_right_value_wrong_period_against_kernel_output_is_unsupported() -> None:
    revenue, pack = variance_cells()
    verdict = verify_claim(
        claim(
            value=Decimal("200.00"),
            cell="variance:REV-001",
            metric=revenue.metric_identity,
            account="REV-001",
            unit=Unit(UnitKind.CURRENCY),
            period="2026-10",
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "period_mismatch"


def test_zero_budget_percentage_is_not_verified_as_zero() -> None:
    snap = snapshot(revenue_budget_minor=0)
    revenue = next(line for line in variance_lines(snap, PERIOD) if line.account_code == "REV-001")
    assert revenue.zero_budget is True
    assert revenue.variance_pct is None
    cell = FactCell(
        snapshot_id="snap-zero-budget",
        cell_key="variance:REV-001:pct",
        metric_identity=f"{revenue.metric_identity}:pct",
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.PERCENT),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=None,
        value_reason="zero_budget",
        dataset_id="actual_vs_budget",
    )
    pack = FactPack.build(
        snapshot_id="snap-zero-budget",
        state_digest=state_digest(snap),
        model_version=MODEL_VERSION,
        cells=(cell,),
        row_ids=("a-rev",),
    )
    verdict = verify_claim(
        claim(
            value=Decimal("0"),
            cell="variance:REV-001:pct",
            metric=f"{revenue.metric_identity}:pct",
            account="REV-001",
            unit=Unit(UnitKind.PERCENT),
        ),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNVERIFIABLE
    assert verdict.reason == "not_machine_verifiable"
