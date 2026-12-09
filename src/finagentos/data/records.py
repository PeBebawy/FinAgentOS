"""Value objects crossing the repository boundary.

These dataclasses are the storage layer's records.  They mirror the SQLite
columns one to one; money arrives as integer minor units and unrounded
computed values as canonical decimal strings (ARCHITECTURE.md §6).  Domain
value objects (``Account``, ``Period``, ``Money``) are converted here so the
database never sees anything but the canonical wire forms.
"""

from __future__ import annotations

import dataclasses

__all__ = [
    "AdvancedWindowRecord",
    "AuditFindingRecord",
    "AuditReviewRecord",
    "AuditRunRecord",
    "CellLineage",
    "ChangeEntry",
    "ClaimRecord",
    "ClaimReviewRecord",
    "ImportBatchRecord",
    "ImportRowRecord",
    "ModelCellRecord",
    "SnapshotHeader",
]


@dataclasses.dataclass(frozen=True)
class ImportBatchRecord:
    """A committed import: source, mapping and quality status."""

    id: str
    workspace_id: str
    kind: str
    source_path: str
    source_sha256: str
    format: str
    mapping_version: str
    mapping_digest: str
    row_count: int
    imported_at: str
    status: str


@dataclasses.dataclass(frozen=True)
class ImportRowRecord:
    """One imported row, stored in exact minor units."""

    id: str
    batch_id: str
    row_id: str
    account_id: str
    period_id: str
    amount_minor: int
    currency: str
    dimension_json: str
    raw_json: str
    row_status: str
    reason_codes_json: str


@dataclasses.dataclass(frozen=True)
class SnapshotHeader:
    """The metadata of a versioned model snapshot."""

    id: str
    workspace_id: str
    model_version: str
    schema_versions_json: str
    input_digest: str
    mapping_digest: str
    state_digest: str
    created_at: str
    manifest_json: str


@dataclasses.dataclass(frozen=True)
class ModelCellRecord:
    """One model cell: the unit of evidence behind a verified number."""

    snapshot_id: str
    cell_key: str
    metric_identity: str
    account_id: str | None
    period_id: str | None
    currency: str
    unit_kind: str
    unit_scale: int
    comparison_basis: str
    direction: str
    value_text: str
    value_minor: int | None
    formula: str | None
    lineage_json: str
    ordinal: int
    #: Why ``value_text`` is empty, copied verbatim from the kernel fact cell
    #: (``zero_budget``, ``missing_actual``, ...).  ``None`` means either an
    #: available value or a legacy pre-v3 row whose reason was never stored.
    value_reason: str | None = None


@dataclasses.dataclass(frozen=True)
class CellLineage:
    """The evidence chain of a cell, as recorded in ``lineage_json``.

    A cell may merge rows from more than one import batch (actual + budget).
    The single-valued fields keep the documented shape; the plural fields
    carry the full set when the producer recorded it.
    """

    import_batch_id: str | None
    source_sha256: str | None
    mapping_digest: str | None
    row_ids: tuple[str, ...]
    account_id: str | None
    driver_assumption_ids: tuple[str, ...]
    model_version: str
    snapshot_id: str
    state_digest: str
    import_batch_ids: tuple[str, ...] = ()
    source_sha256s: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class ChangeEntry:
    """One append-only change-log entry."""

    seq: int
    actor: str
    ts: str
    operation: str
    entity: str
    entity_ids_json: str
    payload_digest: str


@dataclasses.dataclass(frozen=True)
class ClaimRecord:
    """One durable claim and its original verification result.

    Reviewer actions live in :class:`ClaimReviewRecord`; they never rewrite
    the fields here, so the machine verification result remains auditable.
    """

    id: str
    snapshot_id: str
    claim_type: str
    text: str
    typed_json: str
    evidence_json: str
    status: str
    reason_code: str | None
    reasons_json: str
    model_id: str | None
    prompt_version: str | None
    fact_pack_digest: str | None
    verification_version: str | None
    tool_registry_version: str | None
    created_at: str


@dataclasses.dataclass(frozen=True)
class ClaimReviewRecord:
    """One append-only reviewer action against a claim."""

    id: str
    claim_id: str
    reviewer: str
    decision: str
    reason: str
    created_at: str


@dataclasses.dataclass(frozen=True)
class AdvancedWindowRecord:
    """One persisted derived window result, bound to a verified snapshot.

    ``result_digest`` is the canonical digest of the economic content; it is
    recomputable from the snapshot inputs and is never trusted on its own.
    """

    snapshot_id: str
    result_id: str
    window_type: str
    window_token: str
    metric_identity: str
    metric: str
    kind: str
    status: str
    currency: str
    actual_label: str
    comparison_label: str
    source_digest: str
    result_digest: str
    value_text: str
    comparison_text: str
    variation_text: str
    ratio_text: str
    created_at: str


@dataclasses.dataclass(frozen=True)
class AuditRunRecord:
    """One persisted deterministic control run."""

    id: str
    workspace_id: str
    snapshot_id: str
    input_digest: str
    model_version: str
    periods_json: str
    dimension: str | None
    control_set_version: str
    counts_json: str
    created_at: str


@dataclasses.dataclass(frozen=True)
class AuditFindingRecord:
    """One immutable deterministic finding."""

    finding_id: str
    run_id: str
    snapshot_id: str
    input_digest: str
    control_id: str
    control_version: str
    period_id: str
    account_code: str | None
    classification: str
    status: str
    observed: str | None
    expected: str | None
    reason: str
    currency: str
    evidence_json: str
    dimensions_json: str


@dataclasses.dataclass(frozen=True)
class AuditReviewRecord:
    """One append-only human review action on an audit finding."""

    id: str
    finding_id: str
    reviewer: str
    decision: str
    reason: str
    previous_state: str
    created_at: str
