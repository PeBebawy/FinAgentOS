"""Unit tests for trusted evidence binding (B6.2).

A row citation is accepted only when the cited authoritative cell's lineage
contains that row.  The tests cover fabricated rows, rows belonging to a
different fact, duplicate binding and packs without per-cell lineage.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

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
SNAPSHOT = "snap-evidence"
STATE_DIGEST = "sha256:evidence"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
CELL = "2026-11:leaf:REV-001:variance"
METRIC = f"pnl:leaf:REV-001:{PERIOD}"


def cell(
    *,
    value: Decimal = Decimal("200.00"),
    key: str = CELL,
    evidence_rows: tuple[str, ...] = ("actual-rev", "budget-rev"),
) -> FactCell:
    return FactCell(
        snapshot_id=SNAPSHOT,
        cell_key=key,
        metric_identity=METRIC,
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=value,
        dataset_id="actual_vs_budget",
        evidence_row_ids=evidence_rows,
    )


def claim(*, row_ids: tuple[str, ...]) -> FinancialClaim:
    return FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text="Revenue variance was EUR 200.00.",
        value=Decimal("200.00"),
        identity=ComparisonIdentity(
            metric_identity=METRIC,
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.CURRENCY),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=(CELL,), row_ids=row_ids),
    )


def pack(*cells: FactCell) -> FactPack:
    return FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=cells or (cell(),),
    )


def test_row_in_cited_cell_lineage_is_accepted() -> None:
    verdict = verify_claim(claim(row_ids=("actual-rev",)), pack(), registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.VERIFIED


def test_row_bound_to_another_cell_is_unrelated_evidence() -> None:
    other = cell(key="2026-11:leaf:COGS-001:variance", evidence_rows=("actual-cogs",))
    verdict = verify_claim(
        claim(row_ids=("actual-cogs",)),
        pack(cell(), other),
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_fabricated_row_is_refused_even_when_the_pack_has_other_rows() -> None:
    verdict = verify_claim(
        claim(row_ids=("fabricated-row",)),
        pack(),
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_row_may_belong_to_any_one_of_the_cited_cells() -> None:
    first = cell()
    second = cell(key="cell-2", value=Decimal("200.00"), evidence_rows=("actual-cogs",))
    financial_claim = FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text="Two figures.",
        value=Decimal("200.00"),
        identity=claim(row_ids=()).identity,
        evidence=Evidence(cell_ids=(CELL, "cell-2"), row_ids=("actual-cogs",)),
    )
    verdict = verify_claim(financial_claim, pack(first, second), registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.VERIFIED


def test_cell_row_binding_must_name_a_known_cell() -> None:
    with pytest.raises(ValueError, match="unknown cell"):
        FactPack.build(
            snapshot_id=SNAPSHOT,
            state_digest=STATE_DIGEST,
            model_version=MODEL_VERSION,
            cells=(cell(),),
            cell_row_ids={"missing-cell": ("actual-rev",)},
        )


def test_explicit_binding_and_cell_lineage_are_merged() -> None:
    pack_value = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(cell(evidence_rows=("actual-rev",)),),
        cell_row_ids={CELL: ("budget-rev",)},
    )
    assert pack_value.rows_for_cell(CELL) == frozenset({"actual-rev", "budget-rev"})
    assert pack_value.row_ids == ("actual-rev", "budget-rev")


def test_unbound_legacy_pack_still_uses_the_global_row_set() -> None:
    """B6.1 packs built without lineage keep their documented behaviour."""
    legacy_cell = cell(evidence_rows=())
    legacy = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(legacy_cell,),
        row_ids=("row-1",),
    )
    verdict = verify_claim(claim(row_ids=("row-1",)), legacy, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.VERIFIED
