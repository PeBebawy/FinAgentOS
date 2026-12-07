"""Golden tests of trusted kernel-to-FactPack binding (B6.2).

Hand calculation (EUR, minor unit 0.01, period 2026-11):

| Account  | Type    | Actual | Budget |
|----------|---------|--------|--------|
| REV-001  | revenue | 1200.00 | 1000.00 |
| COGS-001 | cogs    |  500.00 |  600.00 |

Revenue variance = 200.00 (favourable), percentage = 0.2.
The variance fact depends only on revenue rows ``a-rev`` and ``b-rev``; a
COGS row is not evidence for that fact even though it belongs to the same
snapshot.
"""

from __future__ import annotations

from decimal import Decimal

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.kernel import (
    Dataset,
    KernelRow,
    Snapshot,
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
    FinancialClaim,
    Unit,
    UnitKind,
    fact_pack_from_kernel,
    verify_claim,
)

PERIOD = "2026-11"
EUR = Currency.of("EUR")
REGISTRY = "1.0.0"
MODEL_VERSION = "0.6.0"
SNAPSHOT_ID = "snap-kernel-golden"
ACCOUNTS = (
    Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
)


def row(account_id: str, amount_minor: int, row_id: str, dataset: str) -> KernelRow:
    return KernelRow(account_id, PERIOD, "EUR", amount_minor, row_id, f"batch-{dataset}")


def snapshot() -> Snapshot:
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
                    row("REV-001", 100_000, "b-rev", "budget"),
                    row("COGS-001", 60_000, "b-cogs", "budget"),
                ),
            ),
        ),
        model_version=MODEL_VERSION,
    )


def revenue_line():
    return next(
        line for line in variance_lines(snapshot(), PERIOD) if line.account_code == "REV-001"
    )


def revenue_claim(
    *, row_ids: tuple[str, ...], value: Decimal = Decimal("200.00")
) -> FinancialClaim:
    line = revenue_line()
    return FinancialClaim(
        claim_id="golden-kernel",
        claim_type=ClaimType.FACT,
        text="Revenue variance was EUR 200.00.",
        value=value,
        identity=ComparisonIdentity(
            metric_identity=line.metric_identity,
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.CURRENCY),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=(f"{line.cell_key}:variance",), row_ids=row_ids),
    )


def test_kernel_fact_pack_preserves_snapshot_identity_and_units() -> None:
    snap = snapshot()
    built = fact_pack_from_kernel(snap, period=PERIOD, snapshot_id=SNAPSHOT_ID)
    assert built.snapshot_id == SNAPSHOT_ID
    assert built.state_digest == state_digest(snap)
    assert built.model_version == MODEL_VERSION
    line = revenue_line()
    variance_cell = built.cell(f"{line.cell_key}:variance")
    assert variance_cell is not None
    assert variance_cell.value == Decimal("200.00")
    assert variance_cell.unit == Unit(UnitKind.CURRENCY)
    assert variance_cell.comparison_basis is ComparisonBasis.BUDGET_VS_ACTUAL
    assert variance_cell.dataset_id == "actual_vs_budget"
    assert variance_cell.evidence_row_ids == ("a-rev", "b-rev")
    assert variance_cell.lineage_batch_ids == ("batch-actual", "batch-budget")
    pct_cell = built.cell(f"{line.cell_key}:pct")
    assert pct_cell is not None
    assert pct_cell.value == Decimal("0.2")
    assert pct_cell.unit == Unit(UnitKind.PERCENT)


def test_correct_kernel_value_with_lineage_is_verified() -> None:
    pack = fact_pack_from_kernel(snapshot(), period=PERIOD, snapshot_id=SNAPSHOT_ID)
    verdict = verify_claim(
        revenue_claim(row_ids=("a-rev", "b-rev")), pack, registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.VERIFIED


def test_row_from_another_fact_is_refused() -> None:
    pack = fact_pack_from_kernel(snapshot(), period=PERIOD, snapshot_id=SNAPSHOT_ID)
    verdict = verify_claim(revenue_claim(row_ids=("a-cogs",)), pack, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_fabricated_row_is_refused() -> None:
    pack = fact_pack_from_kernel(snapshot(), period=PERIOD, snapshot_id=SNAPSHOT_ID)
    verdict = verify_claim(
        revenue_claim(row_ids=("invented-row",)), pack, registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_wrong_kernel_value_is_still_unsupported() -> None:
    pack = fact_pack_from_kernel(snapshot(), period=PERIOD, snapshot_id=SNAPSHOT_ID)
    verdict = verify_claim(
        revenue_claim(row_ids=("a-rev",), value=Decimal("200.01")),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


def test_kernel_pack_digest_is_deterministic() -> None:
    first = fact_pack_from_kernel(snapshot(), period=PERIOD, snapshot_id=SNAPSHOT_ID)
    second = fact_pack_from_kernel(snapshot(), period=PERIOD, snapshot_id=SNAPSHOT_ID)
    assert first.digest == second.digest
    assert first.cell_row_ids == second.cell_row_ids
