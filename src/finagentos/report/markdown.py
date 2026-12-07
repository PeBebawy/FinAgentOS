"""Deterministic Markdown rendering of a management report (B7).

The Markdown exporter consumes the same immutable :class:`ManagementReport`
as the HTML exporter.  It never recalculates a financial value and it never
loads a remote asset.  All dynamic text is escaped so imported descriptions,
dimension names, reviewer annotations and claim prose cannot inject Markdown
links, images, emphasis or headings.  Control characters and line breaks are
replaced with spaces so one value cannot break the table structure.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Final

from finagentos.domain.canonical import canonical_decimal
from finagentos.report.formatting import (
    format_money,
    format_percentage,
    format_ratio,
)
from finagentos.report.model import (
    ClaimView,
    DataQualityRow,
    ManagementReport,
    MarginRow,
    ResidualRow,
    VarianceRow,
)
from finagentos.report.narrative import verified_statement

__all__ = ["escape_markdown_cell", "render_markdown"]

_CONTROL: Final[re.Pattern[str]] = re.compile(r"[\x00-\x1f\x7f]")
_MARKDOWN_SPECIAL: Final[re.Pattern[str]] = re.compile(r"([\\`*\[\]()!|<>])")


def escape_markdown_cell(value: object) -> str:
    """Escape one value for a Markdown table cell.

    The escaping targets the syntax that can create active content or break
    the table: backslash, backtick, emphasis markers, link/image brackets and
    parentheses, `!`, `<`, `>` and the cell separator `|`.  Emphasis-only or
    formatting-only characters that cannot create a link, image, code span or
    raw HTML are left readable.  Line breaks, tabs and other control
    characters are replaced by a single space; a table row therefore always
    stays one row.
    """
    text = "" if value is None else str(value)
    text = _CONTROL.sub(" ", text)
    text = text.replace("\r", " ").replace("\n", " ")
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def _num(value: Decimal | None, exponent: int) -> str:
    """Format a money value or an explicit missing marker."""
    return "n/a" if value is None else format_money(value, exponent)


def _missing(reason: str | None) -> str:
    """Render an explicit missing-data marker."""
    if reason is None:
        return "n/a"
    return f"n/a ({reason})"


def _table(
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    *,
    numeric: Sequence[int] = (),
) -> str:
    """Render a Markdown table whose cells are already escaped."""
    head = "| " + " | ".join(headers) + " |"
    rule_cells = []
    for index, _header in enumerate(headers):
        rule_cells.append("---:" if index in numeric else "---")
    rule = "| " + " | ".join(rule_cells) + " |"
    body: list[str] = []
    for row in rows:
        body.append("| " + " | ".join(row) + " |")
    if not body:
        body.append("| " + " | ".join(["No rows available."] + [""] * (len(headers) - 1)) + " |")
    return "\n".join([head, rule, *body])


def _cell(value: object) -> str:
    """Escape one dynamic value for a table cell."""
    return escape_markdown_cell(value)


def _typed_amount(value: Decimal | None, unit_kind: str, exponent: int) -> str:
    """Render one exact value with the presentation rule of its unit."""
    if value is None:
        return "n/a"
    if unit_kind == "currency":
        return format_money(value, exponent)
    if unit_kind == "percent":
        return format_percentage(value)
    return format_ratio(value)


def _claim_value(claim: ClaimView, exponent: int) -> str:
    """Render a typed claim value together with its exact canonical digits."""
    return (
        f"{_cell(_typed_amount(claim.value, claim.unit_kind, exponent))} "
        f"(`{escape_markdown_cell(canonical_decimal(claim.value))}`)"
    )


def _data_quality_section(rows: Sequence[DataQualityRow]) -> str:
    if not rows:
        return "_Data-quality summary unavailable: no import quality report was supplied._"
    body = []
    for row in rows:
        body.append(
            (
                _cell(row.dataset_label),
                "" if row.rows_read is None else str(row.rows_read),
                "" if row.accepted is None else str(row.accepted),
                "" if row.warning is None else str(row.warning),
                "" if row.blocked is None else str(row.blocked),
                _cell(row.status),
            )
        )
    parts = [
        _table(
            ("Dataset", "Rows read", "Accepted", "Warning", "Blocked", "Status"),
            body,
            numeric=(1, 2, 3, 4),
        )
    ]
    for row in rows:
        notes: list[str] = list(row.notes)
        if row.missing_dimensions is not None:
            notes.append(f"{row.missing_dimensions} stored row(s) carry no financial dimension.")
        if row.missing_periods:
            notes.append("Missing selected period(s): " + ", ".join(row.missing_periods) + ".")
        if row.finding_counts:
            notes.append(
                "Recorded validation findings: "
                + ", ".join(f"{code} x{count}" for code, count in row.finding_counts)
                + "."
            )
        for note in notes:
            parts.append(f"- {_cell(row.dataset_label)}: {_cell(note)}")
    return "\n\n".join(parts)


def _variance_section(rows: Sequence[VarianceRow], report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    body = []
    for line in rows:
        body.append(
            (
                _cell(line.account_name),
                _num(line.actual, exponent),
                _num(line.budget, exponent),
                _num(line.variance, exponent),
                "n/a" if line.variance_pct is None else format_percentage(line.variance_pct),
                _cell(line.direction),
                _cell(line.reason) if line.reason else "",
            )
        )
    return _table(
        ("Line", "Actual", "Budget", "Variance", "Variance %", "Favourability", "Reason"),
        body,
        numeric=(1, 2, 3, 4),
    )


def _pnl_section(report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    rows = []
    for line in report.pnl_rows:
        rows.append(
            (
                _cell(line.account_name),
                _cell(line.account_type),
                "derived" if line.kind != "leaf" else "dataset",
                _num(line.actual, exponent),
                _num(line.budget, exponent),
            )
        )
    return _table(
        (
            "Line",
            "Type",
            "Source",
            f"Actual ({report.metadata.currency})",
            f"Budget ({report.metadata.currency})",
        ),
        rows,
        numeric=(3, 4),
    )


def _margin_section(rows: Sequence[MarginRow]) -> str:
    body = []
    for item in rows:
        body.append(
            (
                _cell(item.label),
                format_percentage(item.actual),
                format_percentage(item.budget),
                "n/a" if item.difference is None else format_percentage(item.difference),
                _cell(item.direction),
                _cell(_missing(item.reason_actual or item.reason_budget))
                if item.actual is None or item.budget is None
                else "",
            )
        )
    return _table(
        ("Margin", "Actual", "Budget", "Difference (pp)", "Favourability", "Reason"),
        body,
        numeric=(1, 2, 3),
    )


def _contribution_section(report: ManagementReport) -> str:
    if not report.contributions:
        return _cell(report.contribution_note)
    exponent = report.metadata.currency_exponent
    body = []
    for row in report.contributions:
        body.append(
            (
                "" if row.rank is None else str(row.rank),
                _cell(row.account_name),
                _num(row.signed_impact, exponent),
                _cell(row.favourability),
                "yes" if row.is_other else "",
                f"{len(row.evidence_rows)} row(s)",
            )
        )
    return (
        _cell(report.contribution_note)
        + "\n\n"
        + _table(
            ("Rank", "Driver", "Signed impact", "Favourability", "Aggregated", "Evidence"),
            body,
            numeric=(2,),
        )
    )


def _decomposition_section(report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    body = []
    for item in report.decompositions:
        body.append(
            (
                _cell(item.account_name),
                _num(item.total, exponent),
                _num(item.rate, exponent),
                _num(item.volume, exponent),
                _num(item.unexplained, exponent),
                _num(item.residual, exponent),
                _cell(item.unit) if item.unit else "n/a",
                "yes" if item.has_drivers else "no",
                _cell(item.reason) if item.reason else "",
            )
        )
    return _table(
        (
            "Line",
            "Total variance",
            "Rate",
            "Volume",
            "Unexplained",
            "Rounding residual",
            "Driver unit",
            "Drivers",
            "Reason",
        ),
        body,
        numeric=(1, 2, 3, 4, 5),
    )


def _residual_section(rows: Sequence[ResidualRow]) -> str:
    body = []
    for item in rows:
        body.append(
            (
                _cell(item.label),
                "n/a" if item.value is None else str(item.value),
                "n/a" if item.bound is None else str(item.bound),
                _cell(item.note),
            )
        )
    return _table(("Residual", "Value", "Admissible bound", "Meaning"), body, numeric=(1, 2))


def _verified_section(rows: Sequence[ClaimView], exponent: int) -> str:
    if not rows:
        return "_No machine-verified numerical claim was supplied._"
    body = []
    for claim in rows:
        body.append(
            (
                _cell(claim.claim_id),
                _cell(verified_statement(claim, exponent)),
                _claim_value(claim, exponent),
                _cell(claim.metric_identity),
                _cell(claim.account_id or "n/a"),
                _cell(claim.period),
                _cell(claim.comparison_basis),
            )
        )
    return (
        "_Each statement is generated from the typed claim and its authoritative kernel "
        "cell. Submitted prose is not reproduced here; it is preserved, unverified, in the "
        "verification appendix._\n\n"
        + _table(
            (
                "Claim",
                "Verified statement (deterministic)",
                "Verified value",
                "Metric identity",
                "Account",
                "Period",
                "Basis",
            ),
            body,
            numeric=(2,),
        )
    )


def _annotation_section(rows: Sequence[ClaimView], exponent: int) -> str:
    if not rows:
        return "_No human annotation was recorded._"
    body = []
    for claim in rows:
        body.append(
            (
                _cell(claim.claim_id),
                _cell(claim.text),
                _claim_value(claim, exponent),
                _cell(claim.status),
                _cell(claim.reviewer or "n/a"),
                _cell(claim.review_reason or ""),
            )
        )
    return (
        "_These claims are annotated by a human reviewer. They are NOT machine-verified "
        "and are not counted among verified facts._\n\n"
        + _table(
            ("Claim", "Statement (annotated)", "Stated value", "Status", "Reviewer", "Reason"),
            body,
            numeric=(2,),
        )
    )


def _narrative_section(rows: Sequence[ClaimView], note: str) -> str:
    if not rows:
        return "_None were supplied._"
    body = [(_cell(claim.claim_id), _cell(claim.text), _cell(claim.status)) for claim in rows]
    return "_" + _cell(note) + "_\n\n" + _table(("Claim", "Statement", "Status"), body)


def _appendix_section(rows: Sequence[ClaimView], exponent: int) -> str:
    if not rows:
        return "_The verification appendix is empty._"
    body = []
    for claim in rows:
        body.append(
            (
                _cell(claim.claim_id),
                _cell(claim.claim_type),
                _cell(claim.status),
                _cell(", ".join(claim.reasons) if claim.reasons else "none"),
                _cell(claim.text),
                _claim_value(claim, exponent),
                _cell(_typed_amount(claim.kernel_value, claim.unit_kind, exponent)),
                _cell(claim.metric_identity),
                _cell(claim.account_id or "n/a"),
                _cell(claim.period),
                _cell(claim.currency),
                f"{_cell(claim.unit_kind)}/{claim.unit_scale}",
                _cell(claim.comparison_basis),
                _cell(claim.direction),
                _cell(", ".join(claim.cell_ids) if claim.cell_ids else "none"),
                _cell(", ".join(claim.row_ids) if claim.row_ids else "none"),
                _cell(claim.snapshot_id),
                _cell(claim.fact_pack_digest),
                _cell(claim.verification_version),
                _cell(claim.model_id or ""),
                _cell(claim.prompt_version or ""),
                _cell(claim.review_decision or ""),
                _cell(claim.review_reason or ""),
            )
        )
    return _table(
        (
            "Claim",
            "Type",
            "Status",
            "Reason codes",
            "Submitted text (not machine-verified)",
            "Value",
            "Kernel value",
            "Metric identity",
            "Account",
            "Period",
            "Currency",
            "Unit",
            "Basis",
            "Direction",
            "Cell ids",
            "Row ids",
            "Snapshot",
            "Fact-pack digest",
            "Verification version",
            "Model id",
            "Prompt version",
            "Reviewer decision",
            "Reviewer reason",
        ),
        body,
        numeric=(5, 6),
    )


def _revenue_table(report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    rows = [
        (
            _cell(row.account_name),
            _num(row.actual, exponent),
            _num(row.budget, exponent),
        )
        for row in report.pnl_rows
        if row.account_type == "revenue" or row.kind != "leaf"
    ]
    return _table(("Line", "Actual", "Budget"), rows, numeric=(1, 2))


def render_markdown(report: ManagementReport) -> str:
    """Render one report as a deterministic, self-contained Markdown document."""
    metadata = report.metadata
    title = _cell(metadata.title)
    status = (
        "> **Verification status.** " + _cell(report.summary.banner)
        if report.summary.unsupported == 0
        else "> **Attestation warning.** " + _cell(report.summary.banner)
    )
    meta_line = (
        f"Period: {_cell(metadata.period)} | Currency: {_cell(metadata.currency)} | "
        f"Snapshot: {_cell(metadata.snapshot_id)} | "
        f"Model version: {_cell(metadata.model_version)}"
    )
    if metadata.report_date:
        meta_line += f" | Report date: {_cell(metadata.report_date)}"
    headline = "\n\n".join(_cell(item) for item in report.headline)
    limitations = "\n".join(f"- {_cell(item)}" for item in report.limitations)
    date_line = ""
    if metadata.report_date:
        date_line = f"\nReport date: {_cell(metadata.report_date)}"
    sections = [
        f"# {title} — {_cell(metadata.period)}",
        meta_line
        + date_line
        + "\n\n"
        + status
        + "\n\n"
        + f"Claims: {report.summary.total} total | {report.summary.verified} verified | "
        f"{report.summary.unsupported} unsupported | {report.summary.unverifiable} "
        f"unverifiable | {report.summary.human_annotated} human-annotated | "
        f"{report.summary.rejected} rejected",
        "## 1. Executive financial summary\n\n" + headline,
        "## 2. Data-quality summary\n\n" + _data_quality_section(report.data_quality),
        "## 3. P&L overview\n\n" + _pnl_section(report),
        "## 4. Actual vs budget performance\n\n" + _variance_section(report.variance_rows, report),
        "## 5. Revenue, gross profit and operating result\n\n" + _revenue_table(report),
        "## 6. Margin analysis\n\n" + _margin_section(report.margin_rows),
        "## 7. Material financial variances\n\nThreshold: "
        + _cell(
            "n/a"
            if report.materiality_threshold is None
            else format_money(report.materiality_threshold, metadata.currency_exponent)
        )
        + ". A zero variance is never treated as material.\n\n"
        + _variance_section(report.material_variances, report),
        "## 8. Ranked contribution drivers\n\n" + _contribution_section(report),
        "## 9. Rate and volume decomposition\n\n" + _decomposition_section(report),
        "## 10. Unexplained variance and rounding residuals\n\n"
        + _residual_section(report.residuals)
        + "\n\n### Report limitations\n\n"
        + limitations,
        "## 11. Verified financial facts\n\n"
        + _verified_section(report.verified_facts, metadata.currency_exponent),
        "## 12. Human annotations — not machine-verified\n\n"
        + _annotation_section(report.annotations, metadata.currency_exponent),
        "## 13. Interpretations\n\n"
        + _narrative_section(
            report.interpretations,
            "Qualitative readings of verified facts. They are not machine-verifiable and "
            "are never counted as verified financial facts.",
        ),
        "## 14. Hypotheses\n\n"
        + _narrative_section(
            report.hypotheses,
            "Candidate causes supplied by a person or model. They are not established by "
            "the data and must not be read as explanations.",
        ),
        "## 15. Recommendations\n\n"
        + _narrative_section(
            report.recommendations,
            "Proposed actions for human consideration. They are not financial facts.",
        ),
        "## 16. Verification appendix\n\n"
        + _appendix_section(report.appendix, metadata.currency_exponent),
        "---\n\n"
        f"Template: {_cell(metadata.template_id)} | Verification version: "
        f"{_cell(metadata.verification_version)} | Snapshot digest: "
        f"`{_cell(metadata.state_digest)}`\n\n"
        "All values are exact kernel output. Rounding is half-up to the currency minor unit "
        "at presentation only. Money comparisons are exact; percentage comparisons use a "
        "0.1 percentage-point tolerance on the unrounded ratio. This report contains no "
        "live AI narration and no external assets.",
    ]
    return "\n\n".join(sections) + "\n"
