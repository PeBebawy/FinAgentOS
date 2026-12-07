"""Unit tests of the deterministic claim verification engine (B6.1).

Every expected verdict is derived by hand from PRD AC-6.1-6.11, AC-18.1-
18.7 and ARCHITECTURE.md §9.3.  The tests cover correct claims, wrong
values, every identity field, missing/unavailable evidence, zero budgets,
rounding boundaries and reviewer status closure.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal

import pytest

from finagentos.verify import (
    ClaimSchemaError,
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FactCell,
    FactPack,
    FinancialClaim,
    ReviewDecision,
    ReviewError,
    Unit,
    UnitKind,
    apply_review,
    parse_claim,
    verify_claim,
    verify_claim_payloads,
    verify_claims,
)

PERIOD = "2026-11"
SNAPSHOT = "snap-2026-11"
STATE_DIGEST = "sha256:state"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
CELL = "2026-11:variance:REV-001"
METRIC = f"pnl:revenue:REV-001:{PERIOD}"


def make_cell(
    *,
    value: Decimal | None = Decimal("100.00"),
    value_reason: str | None = None,
    cell_key: str = CELL,
    metric: str = METRIC,
    account: str | None = "REV-001",
    period: str = PERIOD,
    currency: str = "EUR",
    unit: Unit | None = None,
    basis: ComparisonBasis = ComparisonBasis.BUDGET_VS_ACTUAL,
    direction: Direction = Direction.FAVOURABLE,
    dataset: str = "actual_vs_budget",
) -> FactCell:
    return FactCell(
        snapshot_id=SNAPSHOT,
        cell_key=cell_key,
        metric_identity=metric,
        account_id=account,
        period=period,
        currency=currency,
        unit=unit or Unit(UnitKind.CURRENCY, 0),
        comparison_basis=basis,
        direction=direction,
        value=value,
        value_reason=value_reason,
        dataset_id=dataset,
    )


def make_identity(
    *,
    metric: str = METRIC,
    account: str | None = "REV-001",
    period: str = PERIOD,
    currency: str = "EUR",
    unit: Unit | None = None,
    basis: ComparisonBasis = ComparisonBasis.BUDGET_VS_ACTUAL,
    direction: Direction = Direction.FAVOURABLE,
) -> ComparisonIdentity:
    return ComparisonIdentity(
        metric_identity=metric,
        account_id=account,
        period=period,
        currency=currency,
        unit=unit or Unit(UnitKind.CURRENCY, 0),
        comparison_basis=basis,
        direction=direction,
    )


def make_claim(
    *,
    claim_id: str = "c1",
    claim_type: ClaimType = ClaimType.FACT,
    text: str = "Revenue variance was EUR 100.00.",
    value: Decimal = Decimal("100.00"),
    identity: ComparisonIdentity | None = None,
    evidence: Evidence | None = None,
) -> FinancialClaim:
    return FinancialClaim(
        claim_id=claim_id,
        claim_type=claim_type,
        text=text,
        value=value,
        identity=identity or make_identity(),
        evidence=evidence or Evidence(cell_ids=(CELL,), row_ids=()),
    )


def make_pack(*cells: FactCell, rows: tuple[str, ...] = ()) -> FactPack:
    return FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=cells or (make_cell(),),
        row_ids=rows,
    )


def check(claim: FinancialClaim, pack: FactPack | None = None):
    return verify_claim(claim, pack or make_pack(), registry_version=REGISTRY)


def test_correct_money_claim_is_verified() -> None:
    verdict = check(make_claim())
    assert verdict.status is ClaimStatus.VERIFIED
    assert verdict.reason is None
    assert verdict.snapshot_id == SNAPSHOT
    assert verdict.registry_version == REGISTRY
    assert verdict.fact_pack_digest


def test_wrong_money_value_is_unsupported() -> None:
    verdict = check(make_claim(value=Decimal("100.01")))
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("metric_identity", "metric_mismatch"),
        ("account_id", "account_mismatch"),
        ("period", "period_mismatch"),
        ("currency", "currency_mismatch"),
        ("unit", "unit_mismatch"),
        ("comparison_basis", "basis_mismatch"),
        ("direction", "direction_mismatch"),
    ],
)
def test_each_identity_field_mismatch_has_its_reason(field: str, reason: str) -> None:
    identity = make_identity()
    override = {
        "metric_identity": "pnl:cogs:COGS-001:2026-11",
        "account_id": "COGS-001",
        "period": "2026-12",
        "currency": "USD",
        "unit": Unit(UnitKind.CURRENCY, 3),
        "comparison_basis": ComparisonBasis.PRIOR_VS_ACTUAL,
        "direction": Direction.UNFAVOURABLE,
    }[field]
    claim = make_claim(identity=dataclasses.replace(identity, **{field: override}))  # type: ignore[arg-type]
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == reason


def test_right_value_wrong_period_is_still_unsupported() -> None:
    """AC-6.9: citation plus matching value never overrides identity."""
    claim = make_claim(identity=make_identity(period="2026-10"))
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "period_mismatch"


def test_right_value_wrong_comparison_basis_is_still_unsupported() -> None:
    claim = make_claim(identity=make_identity(basis=ComparisonBasis.PRIOR_VS_ACTUAL))
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "basis_mismatch"


def test_claim_in_thousands_against_a_unit_cell_is_unsupported() -> None:
    """AC-18.4: a display-scale difference is an identity mismatch."""
    claim = make_claim(
        value=Decimal("0.1"), identity=make_identity(unit=Unit(UnitKind.CURRENCY, 3))
    )
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unit_mismatch"


def test_claim_in_another_currency_is_unsupported() -> None:
    verdict = check(make_claim(identity=make_identity(currency="USD")))
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "currency_mismatch"


def test_unknown_cell_id_is_unsupported() -> None:
    claim = make_claim(evidence=Evidence(cell_ids=("does-not-exist",)))
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_cell_id"


def test_unknown_row_id_is_unsupported() -> None:
    claim = make_claim(evidence=Evidence(cell_ids=(CELL,), row_ids=("missing-row",)))
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_resolved_row_id_does_not_change_a_verified_claim() -> None:
    claim = make_claim(evidence=Evidence(cell_ids=(CELL,), row_ids=("row-1",)))
    verdict = check(claim, make_pack(rows=("row-1",)))
    assert verdict.status is ClaimStatus.VERIFIED


def test_row_evidence_without_a_cell_is_unverifiable() -> None:
    claim = make_claim(evidence=Evidence(cell_ids=(), row_ids=("row-1",)))
    verdict = check(claim, make_pack(rows=("row-1",)))
    assert verdict.status is ClaimStatus.UNVERIFIABLE
    assert verdict.reason == "not_machine_verifiable"


def test_uncited_money_number_is_unsupported() -> None:
    """AC-6.3: a monetary figure with no citation at all."""
    claim = make_claim(
        text="Revenue was EUR 100.00.",
        evidence=Evidence(cell_ids=(), row_ids=()),
    )
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "uncited_number"


def test_uncited_percentage_number_is_unsupported() -> None:
    claim = make_claim(
        text="Margin improved by 2.5 percent.",
        evidence=Evidence(cell_ids=(), row_ids=()),
    )
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "uncited_number"


def test_fact_without_evidence_and_without_a_number_is_unverifiable() -> None:
    claim = make_claim(text="Revenue was strong.", evidence=Evidence())
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNVERIFIABLE
    assert verdict.reason == "not_machine_verifiable"


def test_zero_budget_percentage_claim_is_unverifiable_not_zero() -> None:
    """A zero-budget cell has no percentage; a claim of 0 % is not verified."""
    cell = make_cell(
        value=None,
        value_reason="zero_budget",
        unit=Unit(UnitKind.PERCENT, 0),
        metric="variance:REV-001:2026-11:pct",
        dataset="actual_vs_budget",
    )
    claim = make_claim(
        value=Decimal("0"),
        identity=make_identity(metric="variance:REV-001:2026-11:pct", unit=Unit(UnitKind.PERCENT)),
    )
    verdict = check(claim, make_pack(cell))
    assert verdict.status is ClaimStatus.UNVERIFIABLE
    assert verdict.reason == "not_machine_verifiable"


def test_percentage_tolerance_accepts_exactly_zero_point_one_points() -> None:
    cell = make_cell(
        value=Decimal("0.1000"),
        unit=Unit(UnitKind.PERCENT, 0),
        metric="margin:gross_margin:2026-11",
        account=None,
        direction=Direction.NA,
        basis=ComparisonBasis.NONE,
    )
    claim = make_claim(
        text="Gross margin difference was 0.101.",
        value=Decimal("0.101"),
        identity=make_identity(
            metric="margin:gross_margin:2026-11",
            account=None,
            unit=Unit(UnitKind.PERCENT),
            basis=ComparisonBasis.NONE,
            direction=Direction.NA,
        ),
    )
    verdict = check(claim, make_pack(cell))
    assert verdict.status is ClaimStatus.VERIFIED


def test_percentage_tolerance_rejects_more_than_zero_point_one_points() -> None:
    cell = make_cell(
        value=Decimal("0.1000"),
        unit=Unit(UnitKind.PERCENT, 0),
        metric="margin:gross_margin:2026-11",
        account=None,
        direction=Direction.NA,
        basis=ComparisonBasis.NONE,
    )
    claim = make_claim(
        value=Decimal("0.1011"),
        identity=make_identity(
            metric="margin:gross_margin:2026-11",
            account=None,
            unit=Unit(UnitKind.PERCENT),
            basis=ComparisonBasis.NONE,
            direction=Direction.NA,
        ),
    )
    verdict = check(claim, make_pack(cell))
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


def test_ratio_and_count_are_exact() -> None:
    for kind, cell_value, claim_value in (
        (UnitKind.RATIO, Decimal("0.123456"), Decimal("0.123457")),
        (UnitKind.COUNT, Decimal("42"), Decimal("43")),
    ):
        cell = make_cell(
            value=cell_value,
            unit=Unit(kind, 0),
            direction=Direction.NA,
            basis=ComparisonBasis.NONE,
        )
        claim = make_claim(
            value=claim_value,
            identity=make_identity(
                unit=Unit(kind), direction=Direction.NA, basis=ComparisonBasis.NONE
            ),
        )
        verdict = check(claim, make_pack(cell))
        assert verdict.status is ClaimStatus.UNSUPPORTED
        assert verdict.reason == "value_mismatch"


def test_non_fact_claims_are_never_verified() -> None:
    claim = make_claim(claim_type=ClaimType.INTERPRETATION)
    verdict = check(claim)
    assert verdict.status is ClaimStatus.UNVERIFIABLE
    assert verdict.reason == "not_machine_verifiable"


def test_multiple_cited_cells_must_all_match() -> None:
    other = make_cell(cell_key="cell-2", value=Decimal("50.00"))
    claim = make_claim(evidence=Evidence(cell_ids=(CELL, "cell-2")))
    verdict = check(claim, make_pack(make_cell(), other))
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


def test_repeated_cell_citation_is_deterministic() -> None:
    claim = make_claim(evidence=Evidence(cell_ids=(CELL, CELL)))
    verdict = check(claim)
    assert verdict.status is ClaimStatus.VERIFIED


def test_schema_missing_field_is_unsupported_incomplete_claim() -> None:
    payload = {
        "claim_id": "c1",
        "claim_type": "fact",
        "text": "Revenue variance was EUR 100.00.",
        "value": "100.00",
        # period deliberately missing
        "metric_identity": METRIC,
        "account": "REV-001",
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": [CELL], "row_ids": []},
    }
    result = verify_claim_payloads([payload], make_pack(), registry_version=REGISTRY)
    verdict = result.verdicts[0]
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "incomplete_claim"
    assert verdict.claim_type is None


def test_schema_unknown_claim_type_is_unsupported() -> None:
    payload = {
        "claim_id": "c1",
        "claim_type": "opinion",
        "text": "Revenue was strong.",
        "value": "100.00",
        "metric_identity": METRIC,
        "account": "REV-001",
        "period": PERIOD,
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": [CELL], "row_ids": []},
    }
    verdict = verify_claim_payloads([payload], make_pack(), registry_version=REGISTRY).verdicts[0]
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_claim_type"


def test_schema_binary_float_value_is_not_machine_verifiable() -> None:
    payload = {
        "claim_id": "c1",
        "claim_type": "fact",
        "text": "Revenue variance was EUR 100.00.",
        "value": 100.0,
        "metric_identity": METRIC,
        "account": "REV-001",
        "period": PERIOD,
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": [CELL], "row_ids": []},
    }
    verdict = verify_claim_payloads([payload], make_pack(), registry_version=REGISTRY).verdicts[0]
    assert verdict.status is ClaimStatus.UNVERIFIABLE
    assert verdict.reason == "not_machine_verifiable"


def test_parse_claim_round_trips_exact_decimal() -> None:
    payload = {
        "claim_id": "c1",
        "claim_type": "fact",
        "text": "Revenue variance was EUR 100.00.",
        "value": "100.00",
        "metric_identity": METRIC,
        "account": "REV-001",
        "period": PERIOD,
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": [CELL], "row_ids": ["row-1"]},
    }
    claim = parse_claim(payload)
    assert claim.value == Decimal("100")
    assert claim.canonical_value == "100"
    assert claim.evidence.cell_ids == (CELL,)


def test_parse_claim_incomplete_raises_schema_error() -> None:
    with pytest.raises(ClaimSchemaError) as caught:
        parse_claim({"claim_id": "c1"})
    assert caught.value.reason == "incomplete_claim"


def test_verification_is_deterministic_and_order_preserving() -> None:
    first = make_claim(claim_id="a")
    second = make_claim(claim_id="b", value=Decimal("99.99"))
    pack = make_pack()
    one = verify_claims([first, second], pack, registry_version=REGISTRY)
    two = verify_claims([first, second], pack, registry_version=REGISTRY)
    assert one == two
    assert [verdict.claim_id for verdict in one.verdicts] == ["a", "b"]
    assert one.verified_count == 1


def test_fact_pack_digest_is_order_invariant() -> None:
    left = make_cell(cell_key="a")
    right = make_cell(cell_key="b", value=Decimal("7.00"))
    one = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(left, right),
    )
    two = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(right, left),
    )
    assert one.digest == two.digest


def test_fact_pack_digest_preserves_dataset_identity() -> None:
    baseline = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(make_cell(dataset="actual_vs_budget"),),
    )
    other_dataset = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest=STATE_DIGEST,
        model_version=MODEL_VERSION,
        cells=(make_cell(dataset="actual_vs_prior"),),
    )
    assert baseline.digest != other_dataset.digest


def test_fact_pack_rejects_a_cell_from_another_snapshot() -> None:
    foreign = FactCell(
        snapshot_id="other-snapshot",
        cell_key=CELL,
        metric_identity=METRIC,
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=Decimal("100.00"),
        dataset_id="actual_vs_budget",
    )
    with pytest.raises(ValueError, match="belongs to snapshot"):
        make_pack(foreign)


def test_review_annotates_unsupported_but_never_verifies_it() -> None:
    verdict = check(make_claim(value=Decimal("999.99")))
    assert verdict.status is ClaimStatus.UNSUPPORTED
    outcome = apply_review(verdict, ReviewDecision.ANNOTATE, "Accepted for commentary only")
    assert outcome.status is ClaimStatus.HUMAN_ANNOTATED
    assert outcome.verdict.review_reason == "Accepted for commentary only"


def test_review_rejects_a_claim() -> None:
    verdict = check(make_claim(value=Decimal("999.99")))
    outcome = apply_review(verdict, ReviewDecision.REJECT, "Wrong figure")
    assert outcome.status is ClaimStatus.REJECTED


def test_review_cannot_annotate_a_verified_claim() -> None:
    verdict = check(make_claim())
    assert verdict.status is ClaimStatus.VERIFIED
    with pytest.raises(ReviewError):
        apply_review(verdict, ReviewDecision.ANNOTATE, "Looks good")


def test_review_cannot_annotate_a_rejected_claim() -> None:
    verdict = check(make_claim(value=Decimal("999.99")))
    rejected = apply_review(verdict, ReviewDecision.REJECT, "Wrong figure")
    with pytest.raises(ReviewError):
        apply_review(rejected.verdict, ReviewDecision.ANNOTATE, "Changed my mind")


def test_review_requires_a_reason() -> None:
    verdict = check(make_claim(value=Decimal("999.99")))
    with pytest.raises(ReviewError):
        apply_review(verdict, ReviewDecision.ANNOTATE, "   ")


def test_review_never_increases_the_verified_count() -> None:
    claims = [
        make_claim(claim_id="ok"),
        make_claim(claim_id="bad", value=Decimal("0.01")),
    ]
    result = verify_claims(claims, make_pack(), registry_version=REGISTRY)
    before = result.verified_count
    assert before == 1
    unsupported = result.by_claim("bad")
    assert unsupported is not None
    annotated = apply_review(unsupported, ReviewDecision.ANNOTATE, "Annotated")
    assert result.verified_count == before
    assert annotated.status is not ClaimStatus.VERIFIED
