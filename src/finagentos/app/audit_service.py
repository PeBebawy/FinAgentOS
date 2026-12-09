"""Trusted application path for persistent audit findings and reviews.

The deterministic control module computes findings.  This service turns one
control run into immutable storage records, reads the append-only review
history, and authorises a human state transition.  It never recomputes a
control result and never rewrites a finding.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from finagentos.audit.controls import CONTROL_DEFINITIONS, AuditFinding, AuditReport
from finagentos.audit.review import (
    ReviewState,
    ReviewTransitionError,
    validate_transition,
)
from finagentos.data.records import AuditFindingRecord, AuditReviewRecord, AuditRunRecord
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.serialization import canonical_json, sha256_hexdigest

__all__ = [
    "FindingReview",
    "control_set_version",
    "finding_reviews",
    "persist_report",
    "record_review",
    "review_payloads",
    "run_id",
]

#: The declared control-set version, derived from every control definition.
CONTROL_SET_VERSION: str = ",".join(
    f"{definition.control_id}:{definition.version}"
    for definition in sorted(CONTROL_DEFINITIONS, key=lambda item: item.control_id)
)


def control_set_version() -> str:
    """Return the versioned identity of the control set that produced a run."""
    return CONTROL_SET_VERSION


def run_id(
    *,
    workspace_id: str,
    snapshot_id: str,
    input_digest: str,
    periods: tuple[str, ...],
    dimension: str | None,
) -> str:
    """Return the stable identity of one control run over one scope."""
    return sha256_hexdigest(
        canonical_json(
            {
                "workspace_id": workspace_id,
                "snapshot_id": snapshot_id,
                "input_digest": input_digest,
                "periods": list(periods),
                "dimension": dimension or "",
                "control_set_version": CONTROL_SET_VERSION,
            }
        ).encode("utf-8")
    )


def _finding_record(finding: AuditFinding, run: str) -> AuditFindingRecord:
    """Convert one computed finding into its immutable storage record."""
    return AuditFindingRecord(
        finding_id=finding.finding_id,
        run_id=run,
        snapshot_id=finding.snapshot_id,
        input_digest=finding.input_digest,
        control_id=finding.control_id,
        control_version=finding.control_version,
        period_id=finding.period_id,
        account_code=finding.account_code,
        classification=finding.classification.value,
        status=finding.status.value,
        observed=finding.observed,
        expected=finding.expected,
        reason=finding.reason,
        currency=finding.currency,
        evidence_json=canonical_json(list(finding.evidence_row_ids)),
        dimensions_json=canonical_json(dict(finding.dimensions)),
    )


def persist_report(
    writer: WorkspaceWriter,
    report: AuditReport,
    *,
    workspace_id: str,
    dimension: str | None,
    now: str,
) -> str:
    """Persist one control run and every finding; returns the run id."""
    identifier = run_id(
        workspace_id=workspace_id,
        snapshot_id=report.snapshot_id,
        input_digest=report.input_digest,
        periods=report.periods,
        dimension=dimension,
    )
    run = AuditRunRecord(
        id=identifier,
        workspace_id=workspace_id,
        snapshot_id=report.snapshot_id,
        input_digest=report.input_digest,
        model_version=report.model_version,
        periods_json=canonical_json(list(report.periods)),
        dimension=dimension,
        control_set_version=CONTROL_SET_VERSION,
        counts_json=canonical_json(dict(report.counts)),
        created_at=now,
    )
    findings = [_finding_record(finding, identifier) for finding in report.findings]
    writer.record_audit_run(run, findings, actor="audit", now=now)
    return identifier


@dataclass(frozen=True, slots=True)
class FindingReview:
    """One stored review action, rendered for a reader."""

    id: str
    finding_id: str
    reviewer: str
    decision: str
    reason: str
    previous_state: str
    created_at: str

    def to_json(self) -> dict[str, str]:
        """Return the bounded wire form."""
        return {
            "id": self.id,
            "finding_id": self.finding_id,
            "reviewer": self.reviewer,
            "decision": self.decision,
            "reason": self.reason,
            "previous_state": self.previous_state,
            "created_at": self.created_at,
        }


def finding_reviews(records: Sequence[AuditReviewRecord]) -> tuple[FindingReview, ...]:
    """Convert stored review rows into wire objects, preserving order."""
    return tuple(
        FindingReview(
            id=record.id,
            finding_id=record.finding_id,
            reviewer=record.reviewer,
            decision=record.decision,
            reason=record.reason,
            previous_state=record.previous_state,
            created_at=record.created_at,
        )
        for record in records
    )


def current_state(records: Sequence[AuditReviewRecord]) -> ReviewState:
    """Return the latest human review state, or ``unreviewed``."""
    if not records:
        return ReviewState.UNREVIEWED
    return ReviewState.from_wire(records[-1].decision)


def record_review(
    writer: WorkspaceWriter,
    *,
    finding_id: str,
    finding_snapshot_id: str,
    allowed_snapshot_ids: Sequence[str],
    existing: Sequence[AuditReviewRecord],
    decision: ReviewState | str,
    reason: str,
    reviewer: str,
    now: str,
) -> str:
    """Append one authorised review action.

    Raises:
        LookupError: the finding belongs to another workspace.
        ReviewTransitionError: the transition is invalid or the input is empty.
    """
    if finding_snapshot_id not in set(allowed_snapshot_ids):
        raise LookupError(
            f"finding {finding_id!r} belongs to another workspace; cross-workspace "
            "review is refused"
        )
    state = ReviewState.from_wire(decision)
    if not isinstance(reason, str) or not reason.strip():
        raise ReviewTransitionError("a review requires a documented reason")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ReviewTransitionError("a review requires a reviewer label")
    current = current_state(existing)
    validate_transition(current, state)
    index = len(existing) + 1
    review_id = sha256_hexdigest(
        canonical_json(
            {
                "finding_id": finding_id,
                "previous_state": current.value,
                "decision": state.value,
                "reviewer": reviewer,
                "reason": reason,
                "created_at": now,
                "sequence": index,
            }
        ).encode("utf-8")
    )
    writer.append_audit_review(
        review_id=review_id,
        finding_id=finding_id,
        reviewer=reviewer,
        decision=state.value,
        reason=reason,
        previous_state=current.value,
        actor=reviewer,
        now=now,
    )
    return review_id


def review_payloads(
    records: Mapping[str, Sequence[AuditReviewRecord]],
) -> dict[str, list[dict[str, str]]]:
    """Return review history keyed by finding id for an evidence pack."""
    return {
        finding_id: [item.to_json() for item in finding_reviews(rows)]
        for finding_id, rows in sorted(records.items())
    }
