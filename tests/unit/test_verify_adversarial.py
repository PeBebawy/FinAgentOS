"""Adversarial tests of the verification trust boundary (B6.3).

The positive controls prove that a trusted kernel pack still verifies a
correct claim.  The negative cases prove that a caller-built pack, a legacy
shared-row-set pack, a misleading free-text figure and an over-precise value
cannot enter the production verification path.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.kernel import Dataset, KernelRow, build_snapshot, variance_lines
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
    VerificationError,
    fact_pack_from_kernel,
    parse_claim,
    verify_claim,
    verify_claim_authenticated,
    verify_claims_authenticated,
)

PERIOD = "2026-11"
SNAPSHOT = "snap-adversarial"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
EUR = Currency.of("EUR")
ACCOUNTS = (
    Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account(
        "OPX-001",
        "People",
        AccountType.OPEX,
        category=AccountCategory.PEOPLE,
        ordinal=30,
    ),
)


def _row(account: str, amount_minor: int, row_id: str, dataset: str) -> KernelRow:
    return KernelRow(account, PERIOD, "EUR", amount_minor, row_id, f"batch-{dataset}")


def _snapshot():
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    _row("REV-001", 120_000, "a-rev", "actual"),
                    _row("COGS-001", 50_000, "a-cogs", "actual"),
                    _row("OPX-001", 20_000, "a-opex", "actual"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    _row("REV-001", 100_000, "b-rev", "budget"),
                    _row("COGS-001", 60_000, "b-cogs", "budget"),
                    _row("OPX-001", 25_000, "b-opex", "budget"),
                ),
            ),
        ),
        model_version=MODEL_VERSION,
    )


def _trusted_pack() -> FactPack:
    return fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)


def _revenue_cell_key() -> str:
    line = next(
        item for item in variance_lines(_snapshot(), PERIOD) if item.account_code == "REV-001"
    )
    return f"{line.cell_key}:variance"


def _claim(
    *,
    value: Decimal = Decimal("200.00"),
    identity: ComparisonIdentity | None = None,
    cell_ids: tuple[str, ...] | None = None,
    row_ids: tuple[str, ...] = ("a-rev",),
    text: str = "Revenue variance was EUR 200.00.",
) -> FinancialClaim:
    return FinancialClaim(
        claim_id="adversarial",
        claim_type=ClaimType.FACT,
        text=text,
        value=value,
        identity=identity or _identity(),
        evidence=Evidence(
            cell_ids=cell_ids if cell_ids is not None else (_revenue_cell_key(),),
            row_ids=row_ids,
        ),
    )


def _identity(**overrides: object) -> ComparisonIdentity:
    values: dict[str, object] = {
        "metric_identity": f"pnl:leaf:REV-001:{PERIOD}",
        "account_id": "REV-001",
        "period": PERIOD,
        "currency": "EUR",
        "unit": Unit(UnitKind.CURRENCY, 0),
        "comparison_basis": ComparisonBasis.BUDGET_VS_ACTUAL,
        "direction": Direction.FAVOURABLE,
    }
    values.update(overrides)
    return ComparisonIdentity(**values)  # type: ignore[arg-type]


def test_positive_control_trusted_pack_verifies_a_correct_claim() -> None:
    verdict = verify_claim_authenticated(_claim(), _trusted_pack(), registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.VERIFIED


@pytest.mark.parametrize(
    ("field", "wrong", "reason"),
    [
        ("metric_identity", f"pnl:leaf:COGS-001:{PERIOD}", "metric_mismatch"),
        ("account_id", "COGS-001", "account_mismatch"),
        ("period", "2026-10", "period_mismatch"),
        ("currency", "USD", "currency_mismatch"),
        ("unit", Unit(UnitKind.CURRENCY, 3), "unit_mismatch"),
        ("comparison_basis", ComparisonBasis.PRIOR_VS_ACTUAL, "basis_mismatch"),
        ("direction", Direction.UNFAVOURABLE, "direction_mismatch"),
    ],
)
def test_correct_value_with_wrong_identity_is_unsupported(
    field: str, wrong: object, reason: str
) -> None:
    claim = _claim(identity=_identity(**{field: wrong}))
    verdict = verify_claim_authenticated(claim, _trusted_pack(), registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == reason


def test_fabricated_source_row_is_refused_by_a_trusted_pack() -> None:
    verdict = verify_claim_authenticated(
        _claim(row_ids=("fabricated-row",)), _trusted_pack(), registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_unrelated_row_from_another_fact_is_refused() -> None:
    verdict = verify_claim_authenticated(
        _claim(row_ids=("a-cogs",)), _trusted_pack(), registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_caller_built_pack_with_fabricated_value_is_not_a_production_route() -> None:
    fabricated = FactCell(
        snapshot_id=SNAPSHOT,
        cell_key=_revenue_cell_key(),
        metric_identity=f"pnl:leaf:REV-001:{PERIOD}",
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=Decimal("999999.00"),
        dataset_id="actual_vs_budget",
    )
    caller_pack = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest="caller-supplied-digest",
        model_version=MODEL_VERSION,
        cells=(fabricated,),
    )
    claim = _claim(value=Decimal("999999.00"), row_ids=(), text="Costs were EUR 999999.00.")
    # The legacy pure function still answers, but it is not the production
    # route and its result can never be persisted.
    assert (
        verify_claim(claim, caller_pack, registry_version=REGISTRY).status is ClaimStatus.VERIFIED
    )
    with pytest.raises(VerificationError, match="authenticity"):
        verify_claim_authenticated(claim, caller_pack, registry_version=REGISTRY)


def test_legacy_shared_row_set_pack_is_refused_on_the_production_path() -> None:
    legacy_cell = FactCell(
        snapshot_id=SNAPSHOT,
        cell_key=_revenue_cell_key(),
        metric_identity=f"pnl:leaf:REV-001:{PERIOD}",
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.CURRENCY),
        comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
        direction=Direction.FAVOURABLE,
        value=Decimal("200.00"),
        dataset_id="actual_vs_budget",
    )
    legacy = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest="legacy",
        model_version=MODEL_VERSION,
        cells=(legacy_cell,),
        row_ids=("a-rev",),
    )
    with pytest.raises(VerificationError):
        verify_claims_authenticated([_claim(row_ids=("a-rev",))], legacy, registry_version=REGISTRY)


def test_correct_typed_value_with_an_extra_misleading_figure_is_unsupported() -> None:
    claim = _claim(
        text="Revenue variance was EUR 200.00, and costs fell by EUR 99,999.99.",
    )
    verdict = verify_claim_authenticated(claim, _trusted_pack(), registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "uncited_number"


def test_extra_percentage_figure_is_unsupported() -> None:
    pack = _trusted_pack()
    metric = f"margin:gross_margin:{PERIOD}:actual"
    cell = pack.cell(f"{PERIOD}:gross_margin:actual")
    assert cell is not None and cell.value is not None
    claim = FinancialClaim(
        claim_id="margin-extra",
        claim_type=ClaimType.FACT,
        text="Gross margin was 0.583333, an improvement of 9.9 percent.",
        value=cell.value,
        identity=ComparisonIdentity(
            metric_identity=metric,
            account_id=None,
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.RATIO),
            comparison_basis=ComparisonBasis.NONE,
            direction=Direction.NA,
        ),
        evidence=Evidence(cell_ids=(f"{PERIOD}:gross_margin:actual",)),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "uncited_number"


def test_over_precise_claim_value_is_not_machine_verifiable() -> None:
    payload = {
        "claim_id": "precise",
        "claim_type": "fact",
        "text": "Revenue variance was EUR 200.00.",
        "value": "200.0000000000000000000000000000001",
        "metric_identity": f"pnl:leaf:REV-001:{PERIOD}",
        "account": "REV-001",
        "period": PERIOD,
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": [_revenue_cell_key()], "row_ids": []},
    }
    result = verify_claims_authenticated([_claim()], _trusted_pack(), registry_version=REGISTRY)
    assert result.verified_count == 1
    with pytest.raises(Exception) as caught:
        parse_claim(payload)
    assert "significant digits" in str(caught.value)


def test_non_finite_decimal_string_is_not_machine_verifiable() -> None:
    with pytest.raises(Exception) as caught:
        parse_claim(
            {
                "claim_id": "nan",
                "claim_type": "fact",
                "text": "Revenue variance was EUR 200.00.",
                "value": "NaN",
                "metric_identity": f"pnl:leaf:REV-001:{PERIOD}",
                "account": "REV-001",
                "period": PERIOD,
                "currency": "EUR",
                "unit": {"kind": "currency", "scale": 0},
                "comparison_basis": "budget_vs_actual",
                "direction": "favourable",
                "evidence": {"cell_ids": [_revenue_cell_key()], "row_ids": []},
            }
        )
    assert "finite" in str(caught.value)


def test_non_finite_cell_value_is_refused() -> None:
    with pytest.raises(ValueError, match="finite"):
        FactCell(
            snapshot_id=SNAPSHOT,
            cell_key="cell",
            metric_identity="metric",
            account_id=None,
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.RATIO),
            comparison_basis=ComparisonBasis.NONE,
            direction=Direction.NA,
            value=Decimal("Infinity"),
            dataset_id="none",
        )


def test_cell_from_another_snapshot_is_refused() -> None:
    foreign = FactCell(
        snapshot_id="other-snapshot",
        cell_key="cell",
        metric_identity="metric",
        account_id=None,
        period=PERIOD,
        currency="EUR",
        unit=Unit(UnitKind.RATIO),
        comparison_basis=ComparisonBasis.NONE,
        direction=Direction.NA,
        value=Decimal("1"),
        dataset_id="none",
    )
    with pytest.raises(ValueError, match="belongs to snapshot"):
        FactPack.build(
            snapshot_id=SNAPSHOT,
            state_digest="digest",
            model_version=MODEL_VERSION,
            cells=(foreign,),
        )


def test_prose_percentage_in_points_matches_the_unrounded_ratio() -> None:
    pack = _trusted_pack()
    cell_key = f"{PERIOD}:leaf:REV-001:pct"
    claim = FinancialClaim(
        claim_id="pct-prose",
        claim_type=ClaimType.FACT,
        text="Revenue variance was 20.00 %.",
        value=Decimal("0.2"),
        identity=_identity(
            metric_identity=f"pnl:leaf:REV-001:{PERIOD}:pct", unit=Unit(UnitKind.PERCENT)
        ),
        evidence=Evidence(cell_ids=(cell_key,), row_ids=("a-rev",)),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.VERIFIED


def test_reviewer_cannot_promote_an_unsupported_claim() -> None:
    from finagentos.verify import ReviewDecision, ReviewError, apply_review

    verdict = verify_claim_authenticated(
        _claim(value=Decimal("200.01")), _trusted_pack(), registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    annotated = apply_review(verdict, ReviewDecision.ANNOTATE, "Accepted for commentary")
    assert annotated.status is ClaimStatus.HUMAN_ANNOTATED
    assert annotated.verdict.review_reason == "Accepted for commentary"
    with pytest.raises(ReviewError):
        apply_review(verdict, ReviewDecision.ANNOTATE, " ")
