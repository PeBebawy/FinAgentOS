"""Property tests for deterministic, truthful report rendering (B7.3)."""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import Dataset, DriverAssumption, KernelRow, build_snapshot
from finagentos.report import build_management_report, render_claim_ledger_csv, render_html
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
    verify_claims_authenticated,
)

PERIOD = "2026-11"
REGISTRY = "1.0.0"


def _snapshot():
    accounts = (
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

    def row(account: str, amount: int, row_id: str, dataset: str) -> KernelRow:
        return KernelRow(account, PERIOD, "EUR", amount, row_id, f"batch-{dataset}")

    return build_snapshot(
        accounts=accounts,
        currency=Currency.of("EUR"),
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    row("REV-001", 120_000, "a-rev", "actual"),
                    row("COGS-001", 50_000, "a-cogs", "actual"),
                    row("OPX-001", 20_000, "a-opex", "actual"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    row("REV-001", 100_000, "b-rev", "budget"),
                    row("COGS-001", 60_000, "b-cogs", "budget"),
                    row("OPX-001", 25_000, "b-opex", "budget"),
                ),
            ),
        ),
        drivers=(
            DriverAssumption(
                "d-a",
                "actual",
                "COGS-001",
                PERIOD,
                Decimal("1000"),
                Money.of(Decimal("0.50"), Currency.of("EUR")),
                "units",
            ),
            DriverAssumption(
                "d-b",
                "budget",
                "COGS-001",
                PERIOD,
                Decimal("1200"),
                Money.of(Decimal("0.50"), Currency.of("EUR")),
                "units",
            ),
        ),
        model_version="0.6.0",
    )


SNAPSHOT = _snapshot()
PACK = fact_pack_from_kernel(SNAPSHOT, period=PERIOD, snapshot_id="snap-property")
REVENUE_CELL = f"{PERIOD}:leaf:REV-001:variance"
REVENUE_METRIC = f"pnl:leaf:REV-001:{PERIOD}"


def _claim(*, value: Decimal, text: str = "Revenue variance.") -> FinancialClaim:
    return FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text=text,
        value=value,
        identity=ComparisonIdentity(
            metric_identity=REVENUE_METRIC,
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.CURRENCY),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=(REVENUE_CELL,), row_ids=("a-rev",)),
    )


@given(value=st.decimals(min_value=Decimal("-100000"), max_value=Decimal("100000"), places=2))
@settings(max_examples=60, deadline=None)
def test_only_verified_claims_enter_the_facts_section(value: Decimal) -> None:
    claim = _claim(value=value)
    verification = verify_claims_authenticated([claim], PACK, registry_version=REGISTRY)
    verdict = verification.verdicts[0]
    report = build_management_report(
        SNAPSHOT,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=PACK,
        claims=[claim],
        verification=verification,
    )
    in_facts = {item.claim_id for item in report.verified_facts}
    if verdict.status is ClaimStatus.VERIFIED:
        assert in_facts == {"c1"}
        assert report.summary.verified == 1
    else:
        assert in_facts == set()
        assert report.summary.verified == 0
    html = render_html(report)
    facts_section = html.split("<h2>11. Verified financial facts</h2>")[1].split("<h2>12.")[0]
    assert ("c1" in facts_section) == (verdict.status is ClaimStatus.VERIFIED)


@given(text=st.text(min_size=1, max_size=80))
@settings(max_examples=40, deadline=None)
def test_rendering_is_deterministic_for_arbitrary_claim_text(text: str) -> None:
    claim = _claim(value=Decimal("200.00"), text=text)
    verification = verify_claims_authenticated([claim], PACK, registry_version=REGISTRY)
    first = build_management_report(
        SNAPSHOT,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=PACK,
        claims=[claim],
        verification=verification,
    )
    second = build_management_report(
        SNAPSHOT,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=PACK,
        claims=[claim],
        verification=verification,
    )
    assert first == second
    assert render_html(first) == render_html(second)
    assert render_claim_ledger_csv(first.appendix) == render_claim_ledger_csv(second.appendix)
