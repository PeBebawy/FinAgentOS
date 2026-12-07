"""B7 trust-boundary tests: verified narrative and ledger/pack binding."""

from __future__ import annotations

from decimal import Decimal

import pytest
from support import PERIOD, REGISTRY, make_snapshot  # type: ignore[import-not-found]

from finagentos.report import ReportError, build_management_report, render_html
from finagentos.verify import (
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    LedgerEntry,
    Unit,
    UnitKind,
    fact_pack_from_kernel,
    verify_claims_authenticated,
)

REVENUE_CELL = f"{PERIOD}:leaf:REV-001:variance"
REVENUE_METRIC = f"pnl:leaf:REV-001:{PERIOD}"


def _claim(text: str) -> FinancialClaim:
    return FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text=text,
        value=Decimal("200.00"),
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


def test_verified_facts_do_not_reproduce_arbitrary_submitted_prose() -> None:
    snapshot = make_snapshot()
    claim = _claim(
        "Revenue variance was EUR 200.00 because marketing overspent on a failed campaign."
    )
    pack = fact_pack_from_kernel(snapshot, period=PERIOD, snapshot_id="snap-report")
    verification = verify_claims_authenticated([claim], pack, registry_version=REGISTRY)
    assert verification.verified_count == 1
    report = build_management_report(
        snapshot,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=pack,
        claims=[claim],
        verification=verification,
    )
    html = render_html(report)
    facts = html.split("11. Verified financial facts")[1].split("12.")[0]
    appendix = html[html.find("16. Verification appendix") :]
    assert "because marketing overspent" not in facts
    assert "pnl:leaf:REV-001" in facts
    # The submitted prose is preserved for audit, clearly labelled.
    assert "because marketing overspent" in appendix
    assert "Submitted text (not machine-verified)" in appendix


def test_ledger_entry_requires_the_pack_it_was_verified_against() -> None:
    snapshot = make_snapshot()
    claim = _claim("Revenue variance was EUR 200.00.")
    pack = fact_pack_from_kernel(snapshot, period=PERIOD, snapshot_id="snap-report")
    verification = verify_claims_authenticated([claim], pack, registry_version=REGISTRY)
    verdict = verification.verdicts[0]
    entry = LedgerEntry(
        claim=claim,
        original_verdict=verdict,
        reviews=(),
        effective_verdict=verdict,
    )
    other_pack = fact_pack_from_kernel(snapshot, period=PERIOD, snapshot_id="another-snapshot")
    with pytest.raises(ReportError, match="different fact pack or snapshot"):
        build_management_report(
            snapshot,
            period=PERIOD,
            registry_version=REGISTRY,
            fact_pack=other_pack,
            ledger_entries=[entry],
        )


def test_ledger_entry_without_a_pack_is_refused() -> None:
    snapshot = make_snapshot()
    claim = _claim("Revenue variance was EUR 200.00.")
    pack = fact_pack_from_kernel(snapshot, period=PERIOD, snapshot_id="snap-report")
    verdict = verify_claims_authenticated([claim], pack, registry_version=REGISTRY).verdicts[0]
    entry = LedgerEntry(
        claim=claim,
        original_verdict=verdict,
        reviews=(),
        effective_verdict=verdict,
    )
    with pytest.raises(ReportError, match="authenticated fact pack"):
        build_management_report(
            snapshot, period=PERIOD, registry_version=REGISTRY, ledger_entries=[entry]
        )
