"""Regression tests for the deterministic claim-text boundaries (Phase 1.2).

The verifier never claims to understand prose.  These tests pin the three
boundaries the lexical scan does enforce — currency attribution, percentage
points versus percentage levels, and uncited extra figures — and the positive
controls that a legitimate claim still verifies.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.kernel import Dataset, KernelRow, build_snapshot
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
    verify_claim_authenticated,
)

PERIOD = "2026-11"
SNAPSHOT = "snap-text-boundaries"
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


@pytest.fixture(scope="module")
def pack():
    return fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)


def _revenue_variance_cell_key() -> str:
    return f"{PERIOD}:leaf:REV-001:variance"


def _money_identity(**overrides: object) -> ComparisonIdentity:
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


def _money_claim(text: str, *, value: Decimal = Decimal("200.00"), row_ids=("a-rev",)):
    return FinancialClaim(
        claim_id="money",
        claim_type=ClaimType.FACT,
        text=text,
        value=value,
        identity=_money_identity(),
        evidence=Evidence(cell_ids=(_revenue_variance_cell_key(),), row_ids=tuple(row_ids)),
    )


def test_positive_control_correct_money_claim_verifies(pack) -> None:
    verdict = verify_claim_authenticated(
        _money_claim("Revenue variance was EUR 200.00."), pack, registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.VERIFIED


def test_prose_figure_in_another_currency_is_refused(pack) -> None:
    """A correct number attributed to USD must not verify against a EUR cell."""
    verdict = verify_claim_authenticated(
        _money_claim("Revenue variance was USD 200.00."), pack, registry_version=REGISTRY
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "currency_mismatch"


def test_second_currency_marked_amount_is_refused(pack) -> None:
    verdict = verify_claim_authenticated(
        _money_claim("Revenue variance was EUR 200.00, and spend was EUR 99,999.99."),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "uncited_number"


def test_percentage_points_cannot_stand_for_a_percentage_level(pack) -> None:
    """A level cell (variance %) is not evidence for a percentage-point figure."""
    cell = pack.cell(f"{PERIOD}:leaf:REV-001:pct")
    assert cell is not None and cell.value is not None
    claim = FinancialClaim(
        claim_id="pp-level",
        claim_type=ClaimType.FACT,
        text="Revenue variance was 20 percentage points.",
        value=cell.value,
        identity=ComparisonIdentity(
            metric_identity=f"pnl:leaf:REV-001:{PERIOD}:pct",
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.PERCENT),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=(f"{PERIOD}:leaf:REV-001:pct",), row_ids=("a-rev",)),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unit_mismatch"


def test_percentage_points_match_a_difference_cell(pack) -> None:
    """A margin difference is a percentage-point cell and a pp figure verifies."""
    cell = pack.cell(f"{PERIOD}:gross_margin:difference")
    assert cell is not None and cell.value is not None
    claim = FinancialClaim(
        claim_id="pp-difference",
        claim_type=ClaimType.FACT,
        text="Gross margin was 18.33 percentage points above budget.",
        value=cell.value,
        identity=ComparisonIdentity(
            metric_identity=f"margin:gross_margin:{PERIOD}:difference",
            account_id=None,
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.RATIO),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=cell.direction,
        ),
        evidence=Evidence(cell_ids=(f"{PERIOD}:gross_margin:difference",)),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.VERIFIED


def test_extra_percentage_level_on_a_money_claim_is_refused(pack) -> None:
    verdict = verify_claim_authenticated(
        _money_claim("Revenue variance was EUR 200.00, a 15.5 % improvement."),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "uncited_number"


def test_bare_number_without_a_unit_marker_is_outside_the_text_scan(pack) -> None:
    """Documents the boundary honestly: a bare number is not a money figure.

    The typed value and identity are still verified, and the report renders
    the verified statement from the typed claim, never from this prose.  The
    scan does not pretend to read an unmarked number as a monetary amount.
    """
    verdict = verify_claim_authenticated(
        _money_claim("Revenue variance was EUR 200.00 and headcount was 42."),
        pack,
        registry_version=REGISTRY,
    )
    assert verdict.status is ClaimStatus.VERIFIED
