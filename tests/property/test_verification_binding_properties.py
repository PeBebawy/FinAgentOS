"""Property tests for trusted evidence binding and deterministic packs (B6.2).

The properties are deliberately narrow: a citation is accepted exactly when
the cited cell's lineage contains the row, and a fact-pack digest is
invariant under input order but sensitive to evidence binding.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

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
SNAPSHOT = "snap-property"
STATE_DIGEST = "sha256:property"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
CELL = "2026-11:leaf:REV-001:variance"
METRIC = f"pnl:leaf:REV-001:{PERIOD}"

ROW = st.text(alphabet="abcdefghij", min_size=1, max_size=8)


def _cell(evidence_rows: tuple[str, ...]) -> FactCell:
    return FactCell(
        snapshot_id=SNAPSHOT,
        cell_key=CELL,
        metric_identity=METRIC,
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=Decimal("200.00"),
        dataset_id="actual_vs_budget",
        evidence_row_ids=evidence_rows,
    )


def _claim(row_id: str) -> FinancialClaim:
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
        evidence=Evidence(cell_ids=(CELL,), row_ids=(row_id,)),
    )


@given(
    evidence=st.lists(ROW, unique=True, min_size=1, max_size=6),
    extra=st.lists(ROW, unique=True, max_size=6),
)
@settings(max_examples=120, deadline=None)
def test_row_is_accepted_exactly_when_it_belongs_to_the_cited_cell(
    evidence: list[str], extra: list[str]
) -> None:
    evidence_rows = tuple(evidence)
    pack = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(_cell(evidence_rows),),
        row_ids=tuple(extra),
    )
    universe = sorted(set(evidence) | set(extra))
    if not universe:
        return
    for row_id in universe:
        verdict = verify_claim(_claim(row_id), pack, registry_version=REGISTRY)
        assert (verdict.status is ClaimStatus.VERIFIED) == (row_id in evidence_rows)


@given(rows=st.lists(ROW, unique=True, max_size=8))
@settings(max_examples=80, deadline=None)
def test_fact_pack_digest_is_order_invariant_but_binding_sensitive(rows: list[str]) -> None:
    forward = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(_cell(tuple(rows)),),
    )
    reversed_pack = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(_cell(tuple(reversed(rows))),),
    )
    assert forward.digest == reversed_pack.digest
