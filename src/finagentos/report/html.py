"""Self-contained, print-ready HTML rendering of a management report (B7.2).

All dynamic text is escaped.  No external asset, font, script or network
reference is emitted.  Status and claim-type distinctions are carried by
headings and text labels, never by colour alone (AC-19.4).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal

from finagentos.domain.canonical import canonical_decimal
from finagentos.report.formatting import (
    escape_html,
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

__all__ = ["render_html"]

_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; padding: 32px; font-family: "Segoe UI", Arial, Helvetica, sans-serif;
       color: #1b1f24; background: #ffffff; line-height: 1.45; font-size: 14px; }
main { max-width: 1180px; margin: 0 auto; }
header { border-bottom: 3px solid #1f3a5f; padding-bottom: 12px; margin-bottom: 20px; }
h1 { font-size: 26px; margin: 0 0 4px; letter-spacing: -0.2px; }
h2 { font-size: 18px; margin: 30px 0 8px; padding-bottom: 4px; border-bottom: 1px solid #d5dbe3; }
h3 { font-size: 15px; margin: 20px 0 6px; }
p { margin: 6px 0; }
.meta { color: #4a5563; font-size: 12px; }
.banner { margin: 15px 0; padding: 12px 14px; border: 1px solid #b45309;
          border-left: 6px solid #b45309;
          background: #fff7ed; font-weight: 600; }
.banner-ok { border-color: #1f6f43; border-left-color: #1f6f43; background: #f0fdf4; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 16px; font-size: 12.5px; }
caption { text-align: left; font-weight: 600; padding: 4px 0; color: #334155; }
th, td { border-bottom: 1px solid #e2e8f0; padding: 6px 8px; vertical-align: top; }
th { background: #f1f5f9; text-align: left; font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
tr.total td { font-weight: 700; border-top: 2px solid #94a3b8; }
.tag { display: inline-block; border: 1px solid #64748b; border-radius: 3px; padding: 0 5px;
       font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .03em; }
.tag-verified { border-color: #1f6f43; color: #14532d; }
.tag-unsupported { border-color: #b91c1c; color: #7f1d1d; }
.tag-annotated { border-color: #92400e; color: #78350f; }
.tag-rejected { border-color: #475569; color: #334155; }
.note { color: #475569; font-size: 12px; }
.missing { color: #7f1d1d; font-style: italic; }
ul { margin: 6px 0 10px 22px; padding: 0; }
li { margin: 3px 0; }
code { font-family: Consolas, "Courier New", monospace; font-size: 11.5px; }
footer { margin-top: 36px; padding-top: 12px; border-top: 1px solid #cbd5e1;
         color: #475569; font-size: 11.5px; }
.section-note { margin: 4px 0 10px; }
@media print {
  body { padding: 0; font-size: 11px; }
  h2 { break-after: avoid; }
  table { break-inside: auto; }
  tr { break-inside: avoid; }
  .banner { break-inside: avoid; }
}
"""


def _num(value: Decimal | None, exponent: int) -> str:
    """Format a money value or an explicit missing marker."""
    return "n/a" if value is None else format_money(value, exponent)


def _missing(reason: str | None) -> str:
    """Render an explicit missing-data marker."""
    if reason is None:
        return "n/a"
    return f"n/a ({escape_html(reason)})"


def _table(
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    *,
    caption: str,
    numeric: Sequence[int] = (),
    classes: Sequence[str] | None = None,
) -> str:
    """Render a table with escaped cells and accessible headers."""
    head = "".join(
        f'<th scope="col" class="{"num" if index in numeric else ""}">{escape_html(header)}</th>'
        for index, header in enumerate(headers)
    )
    body: list[str] = []
    for row in rows:
        class_name = ""
        if classes:
            class_name = classes[len(body)] if len(body) < len(classes) else ""
        cells = "".join(
            f'<td class="{"num" if index in numeric else ""}">{cell}</td>'
            for index, cell in enumerate(row)
        )
        body.append(f'<tr class="{class_name}">{cells}</tr>')
    if not body:
        body.append(f'<tr><td colspan="{len(headers)}" class="note">No rows available.</td></tr>')
    return (
        f"<table><caption>{escape_html(caption)}</caption>"
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )


def _status_tag(status: str) -> str:
    """Return a text status tag; the word carries the meaning, not the colour."""
    css = {
        "verified": "tag-verified",
        "unsupported": "tag-unsupported",
        "unverifiable": "tag-annotated",
        "human_annotated": "tag-annotated",
        "rejected": "tag-rejected",
    }.get(status, "")
    return f'<span class="tag {css}">{escape_html(status)}</span>'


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
    """Render a typed claim value with its unit, preserving exact digits."""
    display = _typed_amount(claim.value, claim.unit_kind, exponent)
    return (
        f'{escape_html(display)} <code title="exact canonical value">'
        f"{escape_html(canonical_decimal(claim.value))}</code>"
    )


def _pnl_section(report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    rows = []
    for line in report.pnl_rows:
        rows.append(
            (
                escape_html(line.account_name),
                escape_html(line.account_type),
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
        caption="P&L overview",
        numeric=(3, 4),
    )


def _variance_section(rows: Sequence[VarianceRow], report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    body = []
    for line in rows:
        body.append(
            (
                escape_html(line.account_name),
                _num(line.actual, exponent),
                _num(line.budget, exponent),
                _num(line.variance, exponent),
                "n/a" if line.variance_pct is None else format_percentage(line.variance_pct),
                escape_html(line.direction),
                escape_html(line.reason) if line.reason else "",
            )
        )
    return _table(
        ("Line", "Actual", "Budget", "Variance", "Variance %", "Favourability", "Reason"),
        body,
        caption="Actual vs budget performance",
        numeric=(1, 2, 3, 4),
    )


def _margin_section(rows: Sequence[MarginRow]) -> str:
    body = []
    for item in rows:
        body.append(
            (
                escape_html(item.label),
                format_percentage(item.actual),
                format_percentage(item.budget),
                "n/a" if item.difference is None else format_percentage(item.difference),
                escape_html(item.direction),
                _missing(item.reason_actual or item.reason_budget)
                if item.actual is None or item.budget is None
                else "",
            )
        )
    return _table(
        ("Margin", "Actual", "Budget", "Difference (pp)", "Favourability", "Reason"),
        body,
        caption="Margin analysis",
        numeric=(1, 2, 3),
    )


def _contribution_section(report: ManagementReport) -> str:
    if not report.contributions:
        return f'<p class="note">{escape_html(report.contribution_note)}</p>'
    exponent = report.metadata.currency_exponent
    body = []
    for row in report.contributions:
        body.append(
            (
                "" if row.rank is None else str(row.rank),
                escape_html(row.account_name),
                _num(row.signed_impact, exponent),
                escape_html(row.favourability),
                "yes" if row.is_other else "",
                f"{len(row.evidence_rows)} row(s)",
            )
        )
    table = _table(
        ("Rank", "Driver", "Signed impact", "Favourability", "Aggregated", "Evidence"),
        body,
        caption="Ranked contribution drivers",
        numeric=(2,),
    )
    return f'<p class="note section-note">{escape_html(report.contribution_note)}</p>{table}'


def _decomposition_section(report: ManagementReport) -> str:
    exponent = report.metadata.currency_exponent
    body = []
    for item in report.decompositions:
        body.append(
            (
                escape_html(item.account_name),
                _num(item.total, exponent),
                _num(item.rate, exponent),
                _num(item.volume, exponent),
                _num(item.unexplained, exponent),
                _num(item.residual, exponent),
                escape_html(item.unit) if item.unit else "n/a",
                "yes" if item.has_drivers else "no",
                escape_html(item.reason) if item.reason else "",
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
        caption="Rate and volume decomposition",
        numeric=(1, 2, 3, 4, 5),
    )


def _residual_section(rows: Sequence[ResidualRow]) -> str:
    body = []
    for item in rows:
        body.append(
            (
                escape_html(item.label),
                "n/a" if item.value is None else str(item.value),
                "n/a" if item.bound is None else str(item.bound),
                escape_html(item.note),
            )
        )
    return _table(
        ("Residual", "Value", "Admissible bound", "Meaning"),
        body,
        caption="Unexplained variance and rounding residuals",
        numeric=(1, 2),
    )


def _quality_section(rows: Sequence[DataQualityRow]) -> str:
    if not rows:
        return (
            '<p class="missing">Data-quality summary unavailable: no import quality '
            "report was supplied.</p>"
        )
    body = []
    for row in rows:
        body.append(
            (
                escape_html(row.dataset_label),
                "" if row.rows_read is None else str(row.rows_read),
                "" if row.accepted is None else str(row.accepted),
                "" if row.warning is None else str(row.warning),
                "" if row.blocked is None else str(row.blocked),
                escape_html(row.status),
            )
        )
    parts = [
        _table(
            ("Dataset", "Rows read", "Accepted", "Warning", "Blocked", "Status"),
            body,
            caption="Data-quality summary",
            numeric=(1, 2, 3, 4),
        )
    ]
    details: list[str] = []
    for row in rows:
        for note in row.notes:
            details.append(f"<li>{escape_html(row.dataset_label)}: {escape_html(note)}</li>")
        if row.finding_counts:
            rendered = ", ".join(
                f"{escape_html(code)} &times; {count}" for code, count in row.finding_counts
            )
            details.append(
                f"<li>{escape_html(row.dataset_label)}: recorded validation findings: "
                f"{rendered}</li>"
            )
    if details:
        parts.append('<ul class="note">' + "".join(details) + "</ul>")
    return "".join(parts)


def _verified_facts_section(rows: Sequence[ClaimView], exponent: int) -> str:
    if not rows:
        return '<p class="note">No machine-verified numerical claim was supplied.</p>'
    body = []
    for claim in rows:
        body.append(
            (
                escape_html(claim.claim_id),
                escape_html(verified_statement(claim, exponent)),
                _claim_value(claim, exponent),
                escape_html(claim.metric_identity),
                escape_html(claim.account_id or "n/a"),
                escape_html(claim.period),
                escape_html(claim.comparison_basis),
            )
        )
    return (
        '<p class="section-note note">Each statement is generated from the typed claim and '
        "its authoritative kernel cell. Submitted prose is not reproduced here; it is "
        "preserved, unverified, in the verification appendix.</p>"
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
            caption="Verified financial facts (machine-verified)",
            numeric=(2,),
        )
    )


def _annotation_section(rows: Sequence[ClaimView], exponent: int) -> str:
    if not rows:
        return '<p class="note">No human annotation was recorded.</p>'
    body = []
    for claim in rows:
        body.append(
            (
                escape_html(claim.claim_id),
                escape_html(claim.text),
                _claim_value(claim, exponent),
                _status_tag(claim.status),
                escape_html(claim.reviewer or "n/a"),
                escape_html(claim.review_reason or ""),
            )
        )
    return (
        '<p class="missing">These claims are annotated by a human reviewer. They are '
        "NOT machine-verified and are not counted among verified facts.</p>"
        + _table(
            ("Claim", "Statement (annotated)", "Stated value", "Status", "Reviewer", "Reason"),
            body,
            caption="Human annotations — not machine-verified",
            numeric=(2,),
        )
    )


def _narrative_section(rows: Sequence[ClaimView], caption: str, note: str) -> str:
    if not rows:
        return f'<p class="note">No {escape_html(caption.lower())} were supplied.</p>'
    body = []
    for claim in rows:
        body.append(
            (
                escape_html(claim.claim_id),
                escape_html(claim.text),
                _status_tag(claim.status),
            )
        )
    return f'<p class="section-note note">{escape_html(note)}</p>' + _table(
        ("Claim", "Statement", "Status"), body, caption=caption
    )


def _appendix_section(rows: Sequence[ClaimView], exponent: int) -> str:
    if not rows:
        return '<p class="note">The verification appendix is empty.</p>'
    body = []
    for claim in rows:
        body.append(
            (
                escape_html(claim.claim_id),
                escape_html(claim.claim_type),
                _status_tag(claim.status),
                escape_html(", ".join(claim.reasons) if claim.reasons else "none"),
                escape_html(claim.text),
                _claim_value(claim, exponent),
                escape_html(_typed_amount(claim.kernel_value, claim.unit_kind, exponent)),
                escape_html(claim.metric_identity),
                escape_html(claim.account_id or "n/a"),
                escape_html(claim.period),
                escape_html(claim.currency),
                f"{escape_html(claim.unit_kind)}/{claim.unit_scale}",
                escape_html(claim.comparison_basis),
                escape_html(claim.direction),
                escape_html(", ".join(claim.cell_ids) if claim.cell_ids else "none"),
                escape_html(", ".join(claim.row_ids) if claim.row_ids else "none"),
                escape_html(claim.snapshot_id),
                escape_html(claim.fact_pack_digest),
                escape_html(claim.verification_version),
                escape_html(claim.model_id or ""),
                escape_html(claim.prompt_version or ""),
                escape_html(claim.review_decision or ""),
                escape_html(claim.review_reason or ""),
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
        caption="Verification appendix",
        numeric=(5, 6),
    )


def render_html(report: ManagementReport) -> str:
    """Render one report as a self-contained HTML document."""
    metadata = report.metadata
    title = escape_html(metadata.title)
    status_class = "banner-ok" if report.summary.unsupported == 0 else "banner"
    revenue_rows = tuple(
        row for row in report.pnl_rows if row.account_type == "revenue" or row.kind != "leaf"
    )
    revenue_body = [
        (
            escape_html(row.account_name),
            _num(row.actual, metadata.currency_exponent),
            _num(row.budget, metadata.currency_exponent),
        )
        for row in revenue_rows
    ]
    revenue_table = _table(
        ("Line", "Actual", "Budget"),
        revenue_body,
        caption="Revenue, gross profit and operating result",
        numeric=(1, 2),
    )
    limitations = "".join(f"<li>{escape_html(item)}</li>" for item in report.limitations)
    headline = "".join(f"<p>{escape_html(item)}</p>" for item in report.headline)
    date_line = (
        f"<span>Report date: {escape_html(metadata.report_date)}</span>"
        if metadata.report_date
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="FinAgentOS {escape_html(metadata.template_id)}">
<title>{title} — {escape_html(metadata.period)}</title>
<style>{_CSS}</style>
</head>
<body>
<main>
<header>
<h1>{title}</h1>
<div class="meta">
<span>Period: {escape_html(metadata.period)}</span> ·
<span>Currency: {escape_html(metadata.currency)}</span> ·
<span>Snapshot: {escape_html(metadata.snapshot_id)}</span> ·
<span>Model version: {escape_html(metadata.model_version)}</span>
{(" · " + date_line) if date_line else ""}
</div>
</header>

<div class="{status_class}" role="status">{escape_html(report.summary.banner)}</div>
<p class="meta">Claims: {report.summary.total} total · {report.summary.verified} verified ·
{report.summary.unsupported} unsupported · {report.summary.unverifiable} unverifiable ·
{report.summary.human_annotated} human-annotated · {report.summary.rejected} rejected</p>

<h2>1. Executive financial summary</h2>
{headline}

<h2>2. Data-quality summary</h2>
{_quality_section(report.data_quality)}

<h2>3. P&amp;L overview</h2>
{_pnl_section(report)}

<h2>4. Actual vs budget performance</h2>
{_variance_section(report.variance_rows, report)}

<h2>5. Revenue, gross profit and operating result</h2>
{revenue_table}

<h2>6. Margin analysis</h2>
{_margin_section(report.margin_rows)}

<h2>7. Material financial variances</h2>
<p class="note section-note">Threshold: {
        escape_html(
            "n/a"
            if report.materiality_threshold is None
            else format_money(report.materiality_threshold, metadata.currency_exponent)
        )
    }. A zero variance is never treated as material.</p>
{_variance_section(report.material_variances, report)}

<h2>8. Ranked contribution drivers</h2>
{_contribution_section(report)}

<h2>9. Rate and volume decomposition</h2>
{_decomposition_section(report)}

<h2>10. Unexplained variance and rounding residuals</h2>
{_residual_section(report.residuals)}
<h3>Report limitations</h3>
<ul>{limitations}</ul>

<h2>11. Verified financial facts</h2>
<p class="section-note note">Only claims with claim type <strong>fact</strong> and status
<strong>verified</strong> appear here. Every value is rendered from the typed claim and its
authoritative kernel cell.</p>
{_verified_facts_section(report.verified_facts, metadata.currency_exponent)}

<h2>12. Human annotations — not machine-verified</h2>
{_annotation_section(report.annotations, metadata.currency_exponent)}

<h2>13. Interpretations</h2>
{_narrative_section(report.interpretations, "Interpretations", _INTERPRETATION_NOTE)}

<h2>14. Hypotheses</h2>
{_narrative_section(report.hypotheses, "Hypotheses", _HYPOTHESIS_NOTE)}

<h2>15. Recommendations</h2>
{_narrative_section(report.recommendations, "Recommendations", _RECOMMENDATION_NOTE)}

<h2>16. Verification appendix</h2>
{_appendix_section(report.appendix, metadata.currency_exponent)}

<footer>
<p>Template: {escape_html(metadata.template_id)} · Verification version:
{escape_html(metadata.verification_version)} · Snapshot digest:
<code>{escape_html(metadata.state_digest)}</code></p>
<p>All values are exact kernel output. Rounding is half-up to the currency minor unit at
presentation only. Money comparisons are exact; percentage comparisons use a 0.1
percentage-point tolerance on the unrounded ratio. This report contains no live AI
narration and no external assets.</p>
</footer>
</main>
</body>
</html>
"""


_INTERPRETATION_NOTE = (
    "Qualitative readings of verified facts. They are not machine-verifiable and are "
    "never counted as verified financial facts."
)
_HYPOTHESIS_NOTE = (
    "Candidate causes supplied by a person or model. They are not established by the "
    "data and must not be read as explanations."
)
_RECOMMENDATION_NOTE = "Proposed actions for human consideration. They are not financial facts."
