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
    "CellLineage",
    "ChangeEntry",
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


@dataclasses.dataclass(frozen=True)
class CellLineage:
    """The evidence chain of a cell, as recorded in ``lineage_json``."""

    import_batch_id: str | None
    source_sha256: str | None
    mapping_digest: str | None
    row_ids: tuple[str, ...]
    account_id: str | None
    driver_assumption_ids: tuple[str, ...]
    model_version: str
    snapshot_id: str
    state_digest: str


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
