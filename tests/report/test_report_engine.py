"""B7 reporting verification: reconciliation, determinism and claim separation."""

from __future__ import annotations

from decimal import Decimal

import pytest
from support import PERIOD, REGISTRY, make_snapshot  # type: ignore[import-not-found]

from finagentos.kernel import (
    contributions,
    decomposition_lines,
    margin_lines,
    pnl_lines,
    variance_lines,
)
from finagentos.report import (
    build_management_report,
    render_claim_ledger_csv,
    render_data_quality_csv,
    render_html,
    render_variance_csv,
)
from finagentos.verify import (
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    LedgerEntry,
    ReviewAction,
    ReviewDecision,
    Unit,
    UnitKind,
    apply_review,
    fact_pack_from_kernel,
    verify_claims_authenticated,
)

REVENUE_METRIC = f"pnl:leaf:REV-001:{PERIOD}"
REVENUE_CELL = f"{PERIOD}:leaf:REV-001:variance"


def _claim(
    *,
    claim_id: str,
    value: Decimal,
    cell_key: str = REVENUE_CELL,
    metric: str = REVENUE_METRIC,
    account: str | None = "REV-001",
    unit: Unit | None = None,
    basis: ComparisonBasis = ComparisonBasis.BUDGET_VS_ACTUAL,
    direction: Direction = Direction.FAVOURABLE,
    text: str = "Revenue variance was EUR 200.00.",
    claim_type: ClaimType = ClaimType.FACT,
    row_ids: tuple[str, ...] = ("a-rev",),
) -> FinancialClaim:
    return FinancialClaim(
        claim_id=claim_id,
        claim_type=claim_type,
        text=text,
        value=value,
        identity=ComparisonIdentity(
            metric_identity=metric,
            account_id=account,
            period=PERIOD,
            currency="EUR",
            unit=unit or Unit(UnitKind.CURRENCY),
            comparison_basis=basis,
            direction=direction,
        ),
        evidence=Evidence(cell_ids=(cell_key,), row_ids=row_ids),
    )


def _verified(snapshot, claims):
    pack = fact_pack_from_kernel(snapshot, period=PERIOD, snapshot_id="snap-report")
    return pack, verify_claims_authenticated(claims, pack, registry_version=REGISTRY)


def test_report_reconciles_exactly_to_kernel_outputs(snapshot) -> None:
    report = build_management_report(
        snapshot, period=PERIOD, registry_version=REGISTRY, snapshot_id="snap-report"
    )
    statement = pnl_lines(snapshot, PERIOD)
    variances = variance_lines(snapshot, PERIOD, statement)
    gross, operating = margin_lines(snapshot, PERIOD, statement)
    ranking = contributions(snapshot, PERIOD, "operating_result")
    decompositions = {item.account_id: item for item in decomposition_lines(snapshot, PERIOD)}

    assert len(report.pnl_rows) == len(statement.lines)
    for row, line in zip(report.pnl_rows, statement.lines, strict=True):
        assert row.actual == (None if line.actual is None else line.actual.amount)
        assert row.budget == (None if line.budget is None else line.budget.amount)
        assert row.kind == line.kind.value

    assert len(report.variance_rows) == len(variances)
    for variance_row, variance_line in zip(report.variance_rows, variances, strict=True):
        assert variance_row.variance == (
            None if variance_line.variance is None else variance_line.variance.amount
        )
        assert variance_row.variance_pct == variance_line.variance_pct

    assert [row.actual for row in report.margin_rows] == [
        gross.margin_actual,
        operating.margin_actual,
    ]
    assert [row.difference for row in report.margin_rows] == [
        gross.difference,
        operating.difference,
    ]
    assert [row.signed_impact for row in report.contributions] == [
        row.signed_contribution.amount for row in ranking.rows
    ]
    for item in report.decompositions:
        source = decompositions[item.account_code]
        assert item.total == (
            None if source.total_variance is None else source.total_variance.amount
        )
        assert item.rate == (None if source.rate_variance is None else source.rate_variance.amount)
        assert item.volume == (
            None if source.volume_variance is None else source.volume_variance.amount
        )


def test_report_and_exports_are_deterministic(snapshot) -> None:
    first = build_management_report(
        snapshot, period=PERIOD, registry_version=REGISTRY, snapshot_id="snap-report"
    )
    second = build_management_report(
        snapshot, period=PERIOD, registry_version=REGISTRY, snapshot_id="snap-report"
    )
    assert first == second
    assert render_html(first) == render_html(second)
    assert render_html(first) == render_html(first)
    assert render_claim_ledger_csv(first.appendix) == render_claim_ledger_csv(second.appendix)
    assert render_variance_csv(first) == render_variance_csv(second)
    assert render_data_quality_csv(first) == render_data_quality_csv(second)


def test_verified_unsupported_and_typed_claims_are_separated(snapshot) -> None:
    verified = _claim(claim_id="a-verified", value=Decimal("200.00"))
    unsupported = _claim(claim_id="b-unsupported", value=Decimal("999.99"))
    interpretation = _claim(
        claim_id="c-interpretation",
        value=Decimal("0"),
        text="Revenue quality looks strong.",
        claim_type=ClaimType.INTERPRETATION,
        row_ids=(),
    )
    pack, verification = _verified(snapshot, [verified, unsupported, interpretation])
    report = build_management_report(
        snapshot,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=pack,
        claims=[verified, unsupported, interpretation],
        verification=verification,
    )
    assert [claim.claim_id for claim in report.verified_facts] == ["a-verified"]
    assert [claim.claim_id for claim in report.interpretations] == ["c-interpretation"]
    assert [claim.claim_id for claim in report.appendix] == [
        "a-verified",
        "b-unsupported",
        "c-interpretation",
    ]
    assert report.summary.verified == 1
    assert report.summary.unsupported == 1
    assert report.summary.unverifiable == 1
    assert report.summary.human_annotated == 0

    html = render_html(report)
    facts_section = html.split("<h2>11. Verified financial facts</h2>")[1].split("<h2>12.")[0]
    assert "a-verified" in facts_section
    assert "b-unsupported" not in facts_section
    assert "c-interpretation" not in facts_section
    appendix = html.split("<h2>16. Verification appendix</h2>")[1]
    assert "b-unsupported" in appendix
    assert "value_mismatch" in appendix


def test_human_annotation_is_never_counted_as_verified(snapshot) -> None:
    claim = _claim(claim_id="annotated", value=Decimal("999.99"), text="Costs were EUR 999.99.")
    pack, verification = _verified(snapshot, [claim])
    original = verification.verdicts[0]
    assert original.status is ClaimStatus.UNSUPPORTED
    annotated = apply_review(original, ReviewDecision.ANNOTATE, "Accepted for commentary only")
    entry = LedgerEntry(
        claim=claim,
        original_verdict=original,
        reviews=(
            ReviewAction(
                review_id="r1",
                reviewer="controller",
                decision=ReviewDecision.ANNOTATE,
                reason="Accepted for commentary only",
                created_at="2026-12-01T09:00:00Z",
            ),
        ),
        effective_verdict=annotated.verdict,
        created_at="2026-11-30T12:00:00Z",
    )
    report = build_management_report(
        snapshot,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=pack,
        ledger_entries=[entry],
    )
    assert report.summary.verified == 0
    assert report.summary.human_annotated == 1
    assert report.verified_facts == ()
    assert [claim.claim_id for claim in report.annotations] == ["annotated"]
    html = render_html(report)
    assert "NOT machine-verified" in html
    assert "Accepted for commentary only" in html
    facts_section = html.split("<h2>11. Verified financial facts</h2>")[1].split("<h2>12.")[0]
    assert "annotated" not in facts_section


def test_zero_budget_percentage_is_not_rendered_as_zero() -> None:
    snapshot = make_snapshot(revenue_budget_minor=0)
    report = build_management_report(
        snapshot, period=PERIOD, registry_version=REGISTRY, snapshot_id="snap-zero"
    )
    revenue = next(row for row in report.variance_rows if row.account_code == "REV-001")
    assert revenue.reason == "zero_budget"
    assert revenue.variance_pct is None
    assert any("budget is zero" in note for note in report.limitations)
    html = render_html(report)
    assert "zero_budget" in html
    # A zero-budget percentage claim is unverifiable, never a verified 0 %.
    claim = _claim(
        claim_id="zero-pct",
        value=Decimal("0"),
        cell_key=f"{PERIOD}:leaf:REV-001:pct",
        metric=f"{REVENUE_METRIC}:pct",
        unit=Unit(UnitKind.PERCENT),
        text="Revenue variance was 0 percent.",
        row_ids=("a-rev",),
    )
    _, verification = _verified(snapshot, [claim])
    assert verification.verdicts[0].status is ClaimStatus.UNVERIFIABLE


def test_conflicting_claims_keep_only_the_verified_one_in_facts(snapshot) -> None:
    good = _claim(claim_id="a-good", value=Decimal("200.00"))
    bad = _claim(claim_id="b-bad", value=Decimal("200.01"))
    pack, verification = _verified(snapshot, [good, bad])
    report = build_management_report(
        snapshot,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=pack,
        claims=[good, bad],
        verification=verification,
    )
    assert [claim.claim_id for claim in report.verified_facts] == ["a-good"]
    assert [claim.claim_id for claim in report.appendix] == ["a-good", "b-bad"]
    assert report.summary.unsupported == 1


def test_malicious_text_is_escaped_and_csv_is_formula_safe(snapshot) -> None:
    malicious = _claim(
        claim_id="xss",
        value=Decimal("999.99"),
        text='<script>alert("x")</script> variance was EUR 999.99.',
    )
    formula = _claim(
        claim_id="formula",
        value=Decimal("0"),
        text='=HYPERLINK("http://evil.example","click")',
        claim_type=ClaimType.RECOMMENDATION,
        row_ids=(),
    )
    pack, verification = _verified(snapshot, [malicious, formula])
    original = verification.by_claim("xss")
    assert original is not None
    annotated = apply_review(original, ReviewDecision.ANNOTATE, '<img src=x onerror="alert(1)">')
    entry = LedgerEntry(
        claim=malicious,
        original_verdict=original,
        reviews=(
            ReviewAction(
                review_id="r1",
                reviewer="<b>reviewer</b>",
                decision=ReviewDecision.ANNOTATE,
                reason='<img src=x onerror="alert(1)">',
                created_at="2026-12-01T09:00:00Z",
            ),
        ),
        effective_verdict=annotated.verdict,
    )
    formula_verdict = verification.by_claim("formula")
    assert formula_verdict is not None
    formula_entry = LedgerEntry(
        claim=formula,
        original_verdict=formula_verdict,
        reviews=(),
        effective_verdict=formula_verdict,
    )
    report = build_management_report(
        snapshot,
        period=PERIOD,
        registry_version=REGISTRY,
        fact_pack=pack,
        ledger_entries=[entry, formula_entry],
    )
    html = render_html(report)
    assert "<script>" not in html
    assert "<img src=x" not in html
    assert "&lt;script&gt;" in html
    assert "<b>reviewer</b>" not in html
    # A URL in claim text is inert escaped text, never an asset reference.
    assert 'href="http://evil.example"' not in html
    assert 'src="http://evil.example"' not in html

    csv_text = render_claim_ledger_csv(report.appendix)
    assert "'=HYPERLINK" in csv_text
    assert "=HYPERLINK" not in csv_text.replace("'=HYPERLINK", "")
    assert "<script>" in csv_text  # CSV is data, not HTML: value preserved


def test_html_has_no_external_assets_or_scripts(snapshot) -> None:
    html = render_html(
        build_management_report(
            snapshot, period=PERIOD, registry_version=REGISTRY, snapshot_id="snap-report"
        )
    )
    assert "http://" not in html
    assert "https://" not in html
    assert "<script" not in html.lower()
    assert "@import" not in html
    assert "src=" not in html


def test_report_refuses_a_caller_manufactured_verification(snapshot) -> None:
    from finagentos.report import ReportError
    from finagentos.verify import VerificationResult

    pack, _ = _verified(snapshot, [])
    forged = VerificationResult(
        verdicts=(),
        snapshot_id=pack.snapshot_id,
        fact_pack_digest=pack.digest,
        registry_version=REGISTRY,
    )
    with pytest.raises(ReportError):
        build_management_report(
            snapshot,
            period=PERIOD,
            registry_version=REGISTRY,
            fact_pack=pack,
            claims=[],
            verification=forged,
        )
