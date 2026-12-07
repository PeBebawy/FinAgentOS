"""Property tests for the claim verifier (B6.1).

The properties are stated over the documented arithmetic: money is exact,
a percentage is compared on the unrounded ratio with a 0.1 percentage-point
tolerance, and a verdict is a deterministic function of its inputs.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given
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
REGISTRY = "1.0.0"


def cell(*, value: Decimal, unit: Unit, direction: Direction = Direction.NA) -> FactCell:
    return FactCell(
        snapshot_id=SNAPSHOT,
        cell_key="cell-1",
        metric_identity=f"pnl:revenue:REV-001:{PERIOD}",
        account_id="REV-001",
        period=PERIOD,
        currency="EUR",
        unit=unit,
        comparison_basis=ComparisonBasis.NONE,
        direction=direction,
        value=value,
        dataset_id="actual",
    )


def claim(*, value: Decimal, unit: Unit, direction: Direction = Direction.NA) -> FinancialClaim:
    return FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text="The figure.",
        value=value,
        identity=ComparisonIdentity(
            metric_identity=f"pnl:revenue:REV-001:{PERIOD}",
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=unit,
            comparison_basis=ComparisonBasis.NONE,
            direction=direction,
        ),
        evidence=Evidence(cell_ids=("cell-1",), row_ids=()),
    )


def pack(fact_cell: FactCell) -> FactPack:
    return FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest="sha256:state",
        model_version="0.6.0",
        cells=(fact_cell,),
    )


MONEY = st.decimals(
    min_value=Decimal("-1000000"),
    max_value=Decimal("1000000"),
    places=2,
)
PERCENT = st.decimals(min_value=Decimal("-1"), max_value=Decimal("1"), places=6)


@given(value=MONEY)
def test_exact_money_claim_is_always_verified(value: Decimal) -> None:
    unit = Unit(UnitKind.CURRENCY)
    verdict = verify_claim(
        claim(value=value, unit=unit),
        pack(cell(value=value, unit=unit)),
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.VERIFIED


@given(
    value=MONEY,
    delta=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("100"), places=2),
    sign=st.booleans(),
)
def test_any_nonzero_money_difference_is_unsupported(
    value: Decimal, delta: Decimal, sign: bool
) -> None:
    unit = Unit(UnitKind.CURRENCY)
    asserted = value + delta if sign else value - delta
    verdict = verify_claim(
        claim(value=asserted, unit=unit),
        pack(cell(value=value, unit=unit)),
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


@given(
    base=PERCENT,
    offset=st.decimals(min_value=Decimal("-0.001"), max_value=Decimal("0.001"), places=6),
)
def test_percentage_within_tolerance_is_verified(base: Decimal, offset: Decimal) -> None:
    unit = Unit(UnitKind.PERCENT)
    verdict = verify_claim(
        claim(value=base + offset, unit=unit),
        pack(cell(value=base, unit=unit)),
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.VERIFIED


@given(
    base=PERCENT,
    offset=st.decimals(min_value=Decimal("0.001001"), max_value=Decimal("0.5"), places=6),
)
def test_percentage_beyond_tolerance_is_unsupported(base: Decimal, offset: Decimal) -> None:
    unit = Unit(UnitKind.PERCENT)
    verdict = verify_claim(
        claim(value=base + offset, unit=unit),
        pack(cell(value=base, unit=unit)),
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "value_mismatch"


@given(value=MONEY, delta=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("50"), places=2))
def test_verdict_is_deterministic(value: Decimal, delta: Decimal) -> None:
    unit = Unit(UnitKind.CURRENCY)
    fact_pack = pack(cell(value=value, unit=unit))
    typed_claim = claim(value=value + delta, unit=unit)
    first = verify_claim(typed_claim, fact_pack, registry_version=REGISTRY)
    second = verify_claim(typed_claim, fact_pack, registry_version=REGISTRY)
    assert first == second
    assert fact_pack.digest == pack(cell(value=value, unit=unit)).digest


@given(value=MONEY)
def test_changed_period_never_verifies(value: Decimal) -> None:
    unit = Unit(UnitKind.CURRENCY)
    typed_claim = FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text="The figure.",
        value=value,
        identity=ComparisonIdentity(
            metric_identity=f"pnl:revenue:REV-001:{PERIOD}",
            account_id="REV-001",
            period="2026-12",
            currency="EUR",
            unit=unit,
            comparison_basis=ComparisonBasis.NONE,
            direction=Direction.NA,
        ),
        evidence=Evidence(cell_ids=("cell-1",), row_ids=()),
    )
    verdict = verify_claim(
        typed_claim, pack(cell(value=value, unit=unit)), registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "period_mismatch"
