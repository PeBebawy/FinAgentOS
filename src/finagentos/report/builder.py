"""Deterministic management-report construction (B7.1).

The builder reads authoritative kernel outputs and trusted verification
results.  It never computes a financial value, never invents a cause and
never accepts a caller-built fact pack or verification result on the
production path.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from finagentos.domain.money import Money
from finagentos.ingest.report import QualityReport
from finagentos.kernel.contributions import ContributionRanking, contributions
from finagentos.kernel.decomposition import Decomposition, decompose
from finagentos.kernel.errors import KernelError
from finagentos.kernel.margins import MarginLine, margin_lines
from finagentos.kernel.pnl import PnlStatement, pnl_lines
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import VarianceLine, variance_lines
from finagentos.report.errors import ReportError
from finagentos.report.formatting import format_money, format_percentage
from finagentos.report.model import (
    TEMPLATE_ID,
    ClaimView,
    ContributionRow,
    DataQualityRow,
    DecompositionRow,
    ManagementReport,
    MarginRow,
    PnlRow,
    ReportMetadata,
    ResidualRow,
    VarianceRow,
    VerificationSummary,
)
from finagentos.verify.claims import ClaimType, FinancialClaim
from finagentos.verify.fact_pack import FactPack
from finagentos.verify.fact_pack_builder import fact_pack_from_kernel
from finagentos.verify.ledger import LedgerEntry
from finagentos.verify.verifier import (
    ClaimStatus,
    Verdict,
    VerificationResult,
    verify_claims_authenticated,
)

__all__ = ["build_management_report"]

_HYPOTHESIS_NOTE = (
    "Hypotheses are candidate causes supplied by a person or model. They are "
    "not verified and must not be read as explanations established by the data."
)
_INTERPRETATION_NOTE = (
    "Interpretations are qualitative readings. They are not machine-verifiable "
    "and are never counted as verified financial facts."
)
_RECOMMENDATION_NOTE = (
    "Recommendations are proposed actions for human consideration. They are "
    "not financial facts and carry no verification status."
)


def _direction_label(line: VarianceLine) -> str:
    """Return the kernel favourability label of a variance line."""
    return "n/a" if line.favourability is None else line.favourability.value


def _pnl_rows(statement: PnlStatement) -> tuple[PnlRow, ...]:
    """Copy the P&L statement into report rows."""
    return tuple(
        PnlRow(
            account_code=line.account_code,
            account_name=line.account_name,
            account_type=line.account_type,
            kind=line.kind.value,
            actual=None if line.actual is None else line.actual.amount,
            budget=None if line.budget is None else line.budget.amount,
            reason=None if line.missing_reason is None else line.missing_reason.value,
        )
        for line in statement.lines
    )


def _variance_rows(lines: Sequence[VarianceLine]) -> tuple[VarianceRow, ...]:
    """Copy variance lines into report rows."""
    return tuple(
        VarianceRow(
            account_code=line.account_code,
            account_name=line.account_name,
            actual=None if line.actual is None else line.actual.amount,
            budget=None if line.budget is None else line.budget.amount,
            variance=None if line.variance is None else line.variance.amount,
            variance_pct=line.variance_pct,
            direction=_direction_label(line),
            reason=line.missing_reason or ("zero_budget" if line.zero_budget else None),
        )
        for line in lines
    )


def _margin_rows(margins: Sequence[MarginLine]) -> tuple[MarginRow, ...]:
    """Copy margin lines into report rows."""
    return tuple(
        MarginRow(
            kind=item.kind.value,
            label="Gross margin" if item.kind.value == "gross_margin" else "Operating margin",
            actual=item.margin_actual,
            budget=item.margin_budget,
            difference=item.difference,
            direction="n/a" if item.favourability is None else item.favourability.value,
            reason_actual=item.reason_actual,
            reason_budget=item.reason_budget,
        )
        for item in margins
    )


def _contribution_rows(ranking: ContributionRanking) -> tuple[ContributionRow, ...]:
    """Copy ranked contributions, preserving the kernel order."""
    return tuple(
        ContributionRow(
            rank=row.rank,
            account_id=row.account_id,
            account_name=row.account_name,
            signed_impact=row.signed_contribution.amount,
            favourability=row.favourability.value,
            evidence_rows=tuple(item.row_id for item in row.evidence),
            is_other=row.is_other,
        )
        for row in ranking.rows
    )


def _decomposition_rows(snapshot: Snapshot, period: str) -> tuple[DecompositionRow, ...]:
    """Copy one decomposition per leaf account; an unsupported line is explicit."""
    rows: list[DecompositionRow] = []
    for account in snapshot.leaf_accounts():
        try:
            item: Decomposition = decompose(snapshot, period, account.code)
        except KernelError as error:
            rows.append(
                DecompositionRow(
                    account_code=account.code,
                    account_name=account.name,
                    total=None,
                    rate=None,
                    volume=None,
                    unexplained=None,
                    residual=None,
                    residual_bound=None,
                    unit=None,
                    has_drivers=False,
                    reason=f"unavailable: {error}",
                )
            )
            continue
        rows.append(
            DecompositionRow(
                account_code=account.code,
                account_name=account.name,
                total=None if item.total_variance is None else item.total_variance.amount,
                rate=None if item.rate_variance is None else item.rate_variance.amount,
                volume=None if item.volume_variance is None else item.volume_variance.amount,
                unexplained=None if item.unexplained is None else item.unexplained.amount,
                residual=None if item.rounding_residual is None else item.rounding_residual.amount,
                residual_bound=item.residual_bound_minor_units,
                unit=item.unit,
                has_drivers=item.has_drivers,
                reason=item.missing_reason,
            )
        )
    return tuple(rows)


def _residual_rows(
    decompositions: Sequence[DecompositionRow],
    ranking: ContributionRanking | None,
    statement: PnlStatement,
) -> tuple[ResidualRow, ...]:
    """Collect every unexplained and rounding residual in a stable order."""
    rows: list[ResidualRow] = []
    for item in decompositions:
        if item.unexplained is not None and item.unexplained != 0:
            rows.append(
                ResidualRow(
                    label=f"{item.account_name}: unexplained variance",
                    value=item.unexplained,
                    bound=None,
                    note="Variance not explained by the rate and volume drivers.",
                )
            )
        if item.residual is not None:
            rows.append(
                ResidualRow(
                    label=f"{item.account_name}: rounding residual",
                    value=item.residual,
                    bound=item.residual_bound,
                    note="R(total) = R(rate) + R(volume) + R(unexplained) + residual.",
                )
            )
    if ranking is not None and scoring_ok(ranking) and ranking.rounding_residual is not None:
        rows.append(
            ResidualRow(
                label="Contribution ranking: rounding residual",
                value=ranking.rounding_residual.amount,
                bound=ranking.residual_bound_minor_units,
                note="R(total) = sum(R(contributions)) + R(other) + residual.",
            )
        )
    for side in ("actual", "budget"):
        residual = _articulation_residual(statement, side)
        if residual is not None:
            rows.append(
                ResidualRow(
                    label=f"P&L articulation ({side})",
                    value=residual,
                    bound=Decimal("0"),
                    note="Revenue - COGS - Opex - Operating result; zero means exact articulation.",
                )
            )
    return tuple(rows)


def scoring_ok(ranking: ContributionRanking) -> bool:
    """Return whether the ranking produced publishable rows."""
    return ranking.status.value == "ok"


def _articulation_residual(statement: PnlStatement, side: str) -> Decimal | None:
    """Return the P&L articulation residual without recomputing the statement."""
    from finagentos.kernel.pnl import articulation_residual

    return articulation_residual(statement, side)


def _data_quality(
    quality_reports: Mapping[str, QualityReport] | None,
    data_quality_rows: Sequence[DataQualityRow] = (),
) -> tuple[DataQualityRow, ...]:
    """Copy supplied data-quality summaries; absence is explicit.

    A storage-derived summary (``data_quality_rows``) wins over an ephemeral
    import report for the same dataset, because it is the durable evidence
    the workspace can still prove.
    """
    rows: list[DataQualityRow] = []
    labels: set[str] = set()
    for row in data_quality_rows:
        rows.append(row)
        labels.add(row.dataset_label)
    if quality_reports:
        for label in sorted(quality_reports):
            if label in labels:
                continue
            report = quality_reports[label]
            summary = report.summary()
            rows.append(
                DataQualityRow(
                    dataset_label=label,
                    rows_read=report.rows_read,
                    accepted=report.accepted,
                    warning=report.warning,
                    blocked=report.blocked,
                    status=str(summary["status"]),
                    available=True,
                )
            )
    rows.sort(key=lambda item: item.dataset_label)
    return tuple(rows)


def _kernel_value(pack: FactPack | None, claim: FinancialClaim) -> Decimal | None:
    """Return the authoritative value of the claim's first cited cell."""
    if pack is None:
        return None
    for cell_id in claim.evidence.cell_ids:
        cell = pack.cell(cell_id)
        if cell is not None:
            return cell.value
    return None


def _claim_view(
    claim: FinancialClaim,
    original: Verdict,
    effective: Verdict,
    *,
    reviewer: str | None = None,
    review_decision: str | None = None,
    review_reason: str | None = None,
    created_at: str = "",
    model_id: str | None = None,
    prompt_version: str | None = None,
    kernel_value: Decimal | None = None,
) -> ClaimView:
    """Copy one durable claim and its effective verdict into the report."""
    del created_at  # the report's determinism does not depend on wall-clock order
    return ClaimView(
        claim_id=claim.claim_id,
        claim_type=claim.claim_type.value,
        status=effective.status.value,
        original_status=original.status.value,
        text=claim.text,
        value=claim.value,
        metric_identity=claim.identity.metric_identity,
        account_id=claim.identity.account_id,
        period=claim.identity.period,
        currency=claim.identity.currency,
        unit_kind=claim.identity.unit.kind.value,
        unit_scale=claim.identity.unit.scale,
        comparison_basis=claim.identity.comparison_basis.value,
        direction=claim.identity.direction.value,
        cell_ids=claim.evidence.cell_ids,
        row_ids=claim.evidence.row_ids,
        reasons=tuple(reason.value for reason in effective.reasons),
        reviewer=reviewer,
        review_decision=review_decision,
        review_reason=review_reason,
        snapshot_id=effective.snapshot_id,
        fact_pack_digest=effective.fact_pack_digest,
        verification_version=effective.registry_version,
        model_id=model_id,
        prompt_version=prompt_version,
        kernel_value=kernel_value,
    )


def _views_from_entries(
    entries: Sequence[LedgerEntry], pack: FactPack | None
) -> tuple[ClaimView, ...]:
    """Build claim views from durable ledger entries."""
    views: list[ClaimView] = []
    for entry in entries:
        last = entry.reviews[-1] if entry.reviews else None
        views.append(
            _claim_view(
                entry.claim,
                entry.original_verdict,
                entry.effective_verdict,
                reviewer=None if last is None else last.reviewer,
                review_decision=None if last is None else last.decision.value,
                review_reason=None if last is None else last.reason,
                created_at=entry.created_at,
                model_id=entry.model_id,
                prompt_version=entry.prompt_version,
                kernel_value=_kernel_value(pack, entry.claim),
            )
        )
    return tuple(views)


def _views_from_run(
    claims: Sequence[FinancialClaim],
    verification: VerificationResult,
    pack: FactPack | None,
) -> tuple[ClaimView, ...]:
    """Build claim views from an in-memory verification run."""
    verdicts = {verdict.claim_id: verdict for verdict in verification.verdicts}
    views: list[ClaimView] = []
    for claim in claims:
        verdict = verdicts.get(claim.claim_id)
        if verdict is None:
            raise ReportError(f"verification result has no verdict for {claim.claim_id!r}")
        views.append(
            _claim_view(
                claim,
                verdict,
                verdict,
                kernel_value=_kernel_value(pack, claim),
            )
        )
    return tuple(views)


def _summary(views: Sequence[ClaimView]) -> VerificationSummary:
    """Count the closed status set and build the status banner."""
    verified = sum(1 for view in views if view.status == ClaimStatus.VERIFIED.value)
    unsupported = sum(1 for view in views if view.status == ClaimStatus.UNSUPPORTED.value)
    unverifiable = sum(1 for view in views if view.status == ClaimStatus.UNVERIFIABLE.value)
    annotated = sum(1 for view in views if view.status == ClaimStatus.HUMAN_ANNOTATED.value)
    rejected = sum(1 for view in views if view.status == ClaimStatus.REJECTED.value)
    if not views:
        banner = (
            "No numerical claims were supplied. The financial tables in this report "
            "are authoritative kernel output and are not claims."
        )
    elif unsupported:
        banner = (
            f"{unsupported} claim(s) are unsupported and unresolved. They are excluded "
            "from the verified facts section and listed in the verification appendix."
        )
    elif unverifiable:
        banner = (
            f"{unverifiable} claim(s) are not machine-verifiable. They are excluded from "
            "the verified facts section and listed in the verification appendix."
        )
    elif annotated and unverifiable == 0:
        banner = (
            f"All {verified} numerical fact claim(s) in this report were machine-verified "
            f"against the authoritative snapshot; {annotated} claim(s) are human-annotated "
            "and are not machine-verified."
        )
    else:
        banner = (
            f"All {verified} numerical fact claim(s) in this report were machine-verified "
            "against the authoritative snapshot."
        )
    return VerificationSummary(
        total=len(views),
        verified=verified,
        unsupported=unsupported,
        unverifiable=unverifiable,
        human_annotated=annotated,
        rejected=rejected,
        banner=banner,
    )


def _headline(
    statement: PnlStatement,
    gross: MarginLine,
    operating: MarginLine,
    exponent: int,
    currency: str,
) -> tuple[str, ...]:
    """Generate factual narrative from kernel values and controlled templates."""
    lines: list[str] = []

    def sentence(label: str, actual: Decimal | None, budget: Decimal | None) -> str:
        if actual is None or budget is None:
            return f"{label} was unavailable; no variance is reported."
        return (
            f"{label} was {currency} {format_money(actual, exponent)} against a budget of "
            f"{currency} {format_money(budget, exponent)}."
        )

    lines.append(
        sentence(
            "Revenue",
            None if gross.revenue_actual is None else gross.revenue_actual.amount,
            None if gross.revenue_budget is None else gross.revenue_budget.amount,
        )
    )
    gross_profit = statement.gross_profit()
    operating_result = statement.operating_result()
    lines.append(
        sentence(
            "Gross profit",
            None if gross_profit.actual is None else gross_profit.actual.amount,
            None if gross_profit.budget is None else gross_profit.budget.amount,
        )
    )
    lines.append(
        sentence(
            "Operating result",
            None if operating_result.actual is None else operating_result.actual.amount,
            None if operating_result.budget is None else operating_result.budget.amount,
        )
    )
    lines.append(
        "Gross margin was "
        f"{format_percentage(gross.margin_actual)} "
        f"(budget {format_percentage(gross.margin_budget)}); "
        "operating margin was "
        f"{format_percentage(operating.margin_actual)} "
        f"(budget {format_percentage(operating.margin_budget)})."
    )
    return tuple(lines)


def _limitations(
    variance_rows: Sequence[VarianceRow],
    decompositions: Sequence[DecompositionRow],
    data_quality: Sequence[DataQualityRow],
    views: Sequence[ClaimView],
) -> tuple[str, ...]:
    """State missing data and rounding policy explicitly, never silently."""
    notes: list[str] = []
    zero_budget = sum(1 for row in variance_rows if row.reason == "zero_budget")
    missing = sum(
        1 for row in variance_rows if row.reason is not None and row.reason not in ("zero_budget",)
    )
    if zero_budget:
        notes.append(
            f"{zero_budget} variance percentage(s) are unavailable because the budget is "
            "zero. No 0 % value is inferred."
        )
    if missing:
        notes.append(
            f"{missing} variance line(s) are unavailable because an input is missing. "
            "Missing data is never treated as zero."
        )
    no_drivers = sum(1 for row in decompositions if not row.has_drivers)
    if no_drivers:
        notes.append(
            f"{no_drivers} P&L line(s) have no driver assumptions; their variance is "
            "reported as level/unexplained, not split into rate and volume."
        )
    if not data_quality:
        notes.append(
            "Data-quality summary is unavailable in this export: no import quality "
            "report was supplied."
        )
    if not views:
        notes.append(
            "No numerical claims were supplied, so the verification appendix is empty. "
            "The financial tables remain authoritative kernel output."
        )
    notes.append(
        "Rounding is half-up at the currency minor unit at presentation only. Money "
        "comparisons are exact; percentages use a 0.1 percentage-point tolerance on "
        "the unrounded ratio (PRD §7.4)."
    )
    return tuple(notes)


def build_management_report(
    snapshot: Snapshot,
    *,
    period: str,
    registry_version: str,
    fact_pack: FactPack | None = None,
    claims: Sequence[FinancialClaim] = (),
    verification: VerificationResult | None = None,
    ledger_entries: Sequence[LedgerEntry] = (),
    accepted_fact_pack_digests: Sequence[str] = (),
    quality_reports: Mapping[str, QualityReport] | None = None,
    data_quality_rows: Sequence[DataQualityRow] = (),
    title: str = "Management Report",
    template_id: str = TEMPLATE_ID,
    snapshot_id: str | None = None,
    report_date: str | None = None,
    contribution_account: str = "operating_result",
    materiality_threshold: Money | None = None,
) -> ManagementReport:
    """Build one deterministic management report.

    Args:
        snapshot: the authoritative kernel snapshot.
        period: the ``YYYY-MM`` period.
        registry_version: the verifier version used for claims.
        fact_pack: optional trusted pack; built from the kernel when omitted.
        claims: typed claims to verify and render.
        verification: a verification result produced by this verifier.  A
            caller-manufactured result is refused.
        ledger_entries: durable entries; when supplied they are the claim
            source and carry reviewer annotations.
        quality_reports: data-quality summaries per selected dataset.
        title: report title.
        template_id: the single documented template identifier (AC-19.1).
        snapshot_id: label for a kernel-derived pack.
        report_date: optional caller-supplied date; no clock is read.
        contribution_account: selected line for the driver ranking.
        materiality_threshold: explicit materiality; defaults to the kernel's
            documented contribution threshold.

    Raises:
        ReportError: a claim/verification input is inconsistent or a
            caller-built verification artefact was supplied.
    """
    if ledger_entries and claims:
        raise ReportError("pass either ledger entries or in-memory claims, not both")
    if verification is not None and not verification.is_authenticated:
        raise ReportError(
            "a management report accepts only a verification result produced against "
            "an authenticated fact pack"
        )
    if fact_pack is not None and not fact_pack.is_authenticated:
        raise ReportError("a management report requires an authenticated fact pack")
    if verification is not None and not claims:
        raise ReportError("a verification result was supplied without its claims")
    if ledger_entries and fact_pack is None:
        raise ReportError(
            "durable ledger entries require the authenticated fact pack they were "
            "verified against; a report never places claims beside unrelated values"
        )
    if ledger_entries and fact_pack is not None:
        accepted = {fact_pack.digest, *accepted_fact_pack_digests}
        for entry in ledger_entries:
            verdict = entry.original_verdict
            if (
                verdict.fact_pack_digest not in accepted
                or verdict.snapshot_id != fact_pack.snapshot_id
            ):
                raise ReportError(
                    f"ledger claim {entry.claim.claim_id!r} was verified against a "
                    "different fact pack or snapshot than the one supplied to the report"
                )
    if (
        verification is not None
        and fact_pack is not None
        and verification.fact_pack_digest != fact_pack.digest
    ):
        raise ReportError(
            "the verification result was produced against a different fact pack "
            "than the one supplied to the report"
        )

    statement = pnl_lines(snapshot, period)
    variances = variance_lines(snapshot, period, statement)
    margins = margin_lines(snapshot, period, statement)
    gross_margin, operating_margin = margins

    if ledger_entries:
        views = _views_from_entries(ledger_entries, fact_pack)
        pack = fact_pack
    elif claims:
        pack = fact_pack
        if pack is None:
            pack = fact_pack_from_kernel(
                snapshot, period=period, snapshot_id=snapshot_id or "kernel-snapshot"
            )
        if verification is not None and verification.fact_pack_digest != pack.digest:
            raise ReportError(
                "the verification result was produced against a different fact pack "
                "than the one supplied to the report"
            )
        if verification is None:
            verification = verify_claims_authenticated(
                claims, pack, registry_version=registry_version
            )
        views = _views_from_run(claims, verification, pack)
    else:
        views = ()
        pack = fact_pack

    state_digest = pack.state_digest if pack is not None else _kernel_digest(snapshot)
    metadata = ReportMetadata(
        title=title,
        period=period,
        currency=snapshot.currency.code,
        currency_exponent=snapshot.currency.exponent,
        snapshot_id=pack.snapshot_id if pack is not None else (snapshot_id or "kernel-snapshot"),
        state_digest=state_digest,
        model_version=snapshot.model_version,
        template_id=template_id,
        verification_version=registry_version,
        report_date=report_date,
    )

    variance_rows = _variance_rows(variances)
    contribution_rows: tuple[ContributionRow, ...] = ()
    contribution_note = ""
    ranking: ContributionRanking | None = None
    try:
        ranking = contributions(
            snapshot,
            period,
            contribution_account,
            materiality_threshold=materiality_threshold,
        )
    except KernelError as error:
        contribution_note = f"Contribution ranking unavailable: {error}"
    else:
        if scoring_ok(ranking):
            contribution_rows = _contribution_rows(ranking)
            threshold = ranking.materiality_threshold
            contribution_note = (
                "Ranked by absolute signed impact, descending; ties break by account id "
                "and row id. Contributions below the materiality threshold are "
                "aggregated into the signed 'other' row."
            )
            if threshold is not None:
                formatted = format_money(threshold.amount, snapshot.currency.exponent)
                contribution_note += f" Materiality threshold: {formatted}."
        else:
            contribution_note = (
                f"Contribution ranking unavailable: {ranking.status.value} "
                f"({ranking.missing_reason or 'no reason recorded'})."
            )

    threshold_amount = None
    if ranking is not None and ranking.materiality_threshold is not None:
        threshold_amount = ranking.materiality_threshold.amount
    material_rows = tuple(
        row
        for row in variance_rows
        if row.variance is not None
        and row.variance != 0
        and (threshold_amount is None or abs(row.variance) >= threshold_amount)
    )
    material_rows = tuple(
        sorted(
            material_rows,
            key=lambda row: (-abs(row.variance or Decimal(0)), row.account_code or ""),
        )
    )

    decompositions = _decomposition_rows(snapshot, period)
    data_quality = _data_quality(quality_reports, data_quality_rows)
    summary = _summary(views)

    verified = tuple(sorted((v for v in views if v.is_verified_fact), key=lambda v: v.claim_id))
    annotations = tuple(
        sorted(
            (v for v in views if v.status == ClaimStatus.HUMAN_ANNOTATED.value),
            key=lambda v: v.claim_id,
        )
    )
    interpretations = tuple(
        sorted(
            (
                v
                for v in views
                if v.claim_type == ClaimType.INTERPRETATION.value
                and v.status != ClaimStatus.REJECTED.value
                and v.status != ClaimStatus.HUMAN_ANNOTATED.value
            ),
            key=lambda v: v.claim_id,
        )
    )
    hypotheses = tuple(
        sorted(
            (
                v
                for v in views
                if v.claim_type == ClaimType.HYPOTHESIS.value
                and v.status != ClaimStatus.REJECTED.value
                and v.status != ClaimStatus.HUMAN_ANNOTATED.value
            ),
            key=lambda v: v.claim_id,
        )
    )
    recommendations = tuple(
        sorted(
            (
                v
                for v in views
                if v.claim_type == ClaimType.RECOMMENDATION.value
                and v.status != ClaimStatus.REJECTED.value
                and v.status != ClaimStatus.HUMAN_ANNOTATED.value
            ),
            key=lambda v: v.claim_id,
        )
    )
    appendix = tuple(sorted(views, key=lambda v: v.claim_id))

    return ManagementReport(
        metadata=metadata,
        headline=_headline(
            statement,
            gross_margin,
            operating_margin,
            snapshot.currency.exponent,
            snapshot.currency.code,
        ),
        pnl_rows=_pnl_rows(statement),
        variance_rows=variance_rows,
        margin_rows=_margin_rows(margins),
        material_variances=material_rows,
        contributions=contribution_rows,
        contribution_note=contribution_note,
        decompositions=decompositions,
        residuals=_residual_rows(decompositions, ranking, statement),
        data_quality=data_quality,
        verified_facts=verified,
        annotations=annotations,
        interpretations=interpretations,
        hypotheses=hypotheses,
        recommendations=recommendations,
        appendix=appendix,
        summary=summary,
        limitations=_limitations(variance_rows, decompositions, data_quality, views),
        materiality_threshold=threshold_amount,
    )


def _kernel_digest(snapshot: Snapshot) -> str:
    """Return the deterministic kernel snapshot digest."""
    from finagentos.kernel.digest import state_digest

    return state_digest(snapshot)
