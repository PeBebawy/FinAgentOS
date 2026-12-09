"""Audit-evidence pack generation (B15; FR-26).

The pack is a bounded, deterministic document over the control results and the
source rows they cite.  It is not a statutory audit file, an assurance opinion
or a certification: it is the evidence trail a reviewer can reproduce.
"""

from __future__ import annotations

from typing import Any

from finagentos.audit.controls import CONTROL_DEFINITIONS, AuditFinding, AuditReport
from finagentos.kernel.snapshot import KernelRow, Snapshot

__all__ = ["evidence_pack", "evidence_pack_markdown"]

_BANNER = (
    "Deterministic financial review evidence only. This pack is not an audit "
    "opinion, assurance certification or legal conclusion."
)


def _row_payload(row: KernelRow) -> dict[str, Any]:
    """Return one evidence row in canonical wire form."""
    return {
        "row_id": row.row_id,
        "account_id": row.account_id,
        "period": row.period_id,
        "currency": row.currency,
        "amount_minor": row.amount_minor,
        "batch_id": row.batch_id,
        "source_sha256": row.source_sha256 or "",
        "dimensions": dict(row.dimensions),
    }


def _rows_by_id(snapshot: Snapshot) -> dict[str, KernelRow]:
    """Index every source row of the snapshot by id."""
    return {row.row_id: row for dataset in snapshot.datasets for row in dataset.rows}


def _finding_payload(
    finding: AuditFinding,
    rows: dict[str, KernelRow],
    reviews: dict[str, list[dict[str, str]]],
) -> dict[str, Any]:
    """Return one finding with its bound evidence rows and review history."""
    history = reviews.get(finding.finding_id, [])
    return {
        "finding_id": finding.finding_id,
        "control_id": finding.control_id,
        "control_version": finding.control_version,
        "snapshot_id": finding.snapshot_id,
        "input_digest": finding.input_digest,
        "period": finding.period_id,
        "account_code": finding.account_code or "",
        "classification": finding.classification.value,
        "status": finding.status.value,
        "observed": finding.observed or "",
        "expected": finding.expected or "",
        "reason": finding.reason,
        "currency": finding.currency,
        "dimensions": dict(finding.dimensions),
        "evidence": [
            _row_payload(rows[row_id]) for row_id in finding.evidence_row_ids if row_id in rows
        ],
        "evidence_missing": [row_id for row_id in finding.evidence_row_ids if row_id not in rows],
        "review_state": history[-1]["decision"] if history else "unreviewed",
        "human_review": history,
        "review_attribution": (
            "reviewer labels are local and unauthenticated; the local application "
            "token authorises the operation"
        ),
    }


def evidence_pack(
    report: AuditReport,
    snapshot: Snapshot,
    *,
    reviews: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, Any]:
    """Build the machine-readable audit-evidence pack.

    ``reviews`` carries the append-only human review history keyed by finding
    id.  The pack records the review state separately from the deterministic
    control classification; it never merges the two.
    """
    if report.input_digest != _digest(snapshot):
        raise ValueError("the report does not belong to this snapshot digest")
    rows = _rows_by_id(snapshot)
    history = reviews or {}
    return {
        "kind": "finagentos.audit_evidence_pack",
        "version": "1.1.0",
        "banner": _BANNER,
        "attestation": (
            "Content digests provide integrity, not authenticity. This pack is not "
            "signed, not externally timestamped and not a statutory audit file."
        ),
        "snapshot_id": report.snapshot_id,
        "input_digest": report.input_digest,
        "model_version": report.model_version,
        "currency": report.currency,
        "periods": list(report.periods),
        "limitations": report.limitations,
        "control_definitions": [
            {
                "control_id": definition.control_id,
                "version": definition.version,
                "title": definition.title,
                "objective": definition.objective,
                "rule": definition.rule,
                "classification": definition.classification.value,
                "threshold": definition.threshold,
                "missing_data_behavior": definition.missing_data_behavior,
                "limitations": definition.limitations,
            }
            for definition in CONTROL_DEFINITIONS
            if any(control.definition is definition for control in report.controls)
        ],
        "controls": [
            {
                "control_id": control.definition.control_id,
                "version": control.definition.version,
                "status": control.status.value,
                "evaluated": control.evaluated,
                "unavailable_reason": control.unavailable_reason or "",
                "findings": [
                    _finding_payload(finding, rows, history) for finding in control.findings
                ],
            }
            for control in report.controls
        ],
        "findings": [_finding_payload(finding, rows, history) for finding in report.findings],
        "counts": report.counts,
    }


def _digest(snapshot: Snapshot) -> str:
    """Return the kernel state digest of a snapshot."""
    from finagentos.kernel.digest import state_digest

    return state_digest(snapshot)


def evidence_pack_markdown(report: AuditReport, snapshot: Snapshot) -> str:
    """Render the pack as a plain Markdown review document."""
    pack = evidence_pack(report, snapshot)
    lines = [
        "# Audit evidence pack",
        "",
        f"Snapshot: `{report.snapshot_id}`  ",
        f"Input digest: `{report.input_digest}`  ",
        f"Model version: `{report.model_version}`  ",
        f"Currency: `{report.currency}`  ",
        f"Periods: {', '.join(report.periods)}  ",
        f"Pack kind: `{pack['kind']}`  ",
        "",
        f"> {_BANNER}",
        "",
        "## Controls",
        "",
        "| Control | Version | Status | Evaluated | Unavailable reason |",
        "|---|---|---|---|---|",
    ]
    for control in report.controls:
        lines.append(
            f"| {control.definition.control_id} {control.definition.title} "
            f"| {control.definition.version} | {control.status.value} "
            f"| {control.evaluated} | {control.unavailable_reason or ''} |"
        )
    lines.extend(["", "## Findings", ""])
    if not report.findings:
        lines.append("No findings.")
    for finding in report.findings:
        payload = next(
            item for item in pack["findings"] if item["finding_id"] == finding.finding_id
        )
        lines.extend(
            [
                f"### {finding.control_id} — {finding.classification.value}",
                "",
                f"- Finding: `{finding.finding_id}`",
                f"- Period: {finding.period_id}",
                f"- Account: {finding.account_code or 'n/a'}",
                f"- Observed: {finding.observed or 'n/a'}",
                f"- Expected: {finding.expected or 'n/a'}",
                f"- Reason: {finding.reason}",
                f"- Evidence rows: {', '.join(finding.evidence_row_ids) or 'none'}",
                f"- Human review state: {payload['review_state']}",
            ]
        )
        for review in payload["human_review"]:
            lines.append(
                f"  - {review['created_at']} {review['reviewer']}: "
                f"{review['decision']} — {review['reason']}"
            )
        lines.append("")
    lines.extend(["## Limitations", "", report.limitations, ""])
    return "\n".join(lines)
