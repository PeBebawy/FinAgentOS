"""The versioned snapshot store.

A snapshot is a workspace directory ``snapshots/<id>/`` with a
``manifest.json``, a ``cells.jsonl`` sorted by ``cell_key`` and a
``lineage.jsonl``, mirrored in SQLite (ARCHITECTURE.md §6).  Because the
artefacts are sorted canonical text, month-over-month change is reviewable
with ordinary diff tooling and ``state_digest = sha256(canonical(cells))``
reproceses identically on every OS and Python version (NFR-13).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, Final

from finagentos.data.errors import SnapshotIntegrityError
from finagentos.data.records import CellLineage, ModelCellRecord
from finagentos.domain.serialization import canonical_json_bytes, sha256_hexdigest

__all__ = [
    "CELLS_FILE",
    "LINEAGE_FILE",
    "MANIFEST_FILE",
    "digest_matches_stored",
    "read_snapshot_files",
    "recorded_data_schema_version",
    "state_digest",
    "verify_snapshot_files",
    "write_snapshot_files",
]

CELLS_FILE: Final[str] = "cells.jsonl"
LINEAGE_FILE: Final[str] = "lineage.jsonl"
MANIFEST_FILE: Final[str] = "manifest.json"

_CELL_FIELDS: Final[tuple[str, ...]] = (
    "snapshot_id",
    "cell_key",
    "metric_identity",
    "account_id",
    "period_id",
    "currency",
    "unit_kind",
    "unit_scale",
    "comparison_basis",
    "direction",
    "value_text",
    "value_minor",
    "formula",
    "lineage_json",
    "ordinal",
    "value_reason",
)

#: The pre-v3 field set.  A digest computed over this view is byte-identical
#: to a snapshot recorded before ``value_reason`` existed, which is what lets
#: an old workspace still recompute to ``match`` after the migration.
_LEGACY_CELL_FIELDS: Final[tuple[str, ...]] = tuple(
    field for field in _CELL_FIELDS if field != "value_reason"
)


def _cell_dict(cell: ModelCellRecord, *, include_value_reason: bool = True) -> dict[str, Any]:
    """Return the canonical field mapping of one cell.

    ``value_reason`` is omitted when it is ``None`` so that a value that was
    available — or a legacy cell whose reason was never recorded — serialises
    exactly as it did before schema v3.  The digest of an untouched legacy
    snapshot therefore does not change.
    """
    data: dict[str, Any] = {}
    for field in _CELL_FIELDS:
        if field == "value_reason":
            if include_value_reason and cell.value_reason is not None:
                data[field] = cell.value_reason
            continue
        data[field] = getattr(cell, field)
    return data


def _cell_from_dict(raw: dict[str, Any]) -> ModelCellRecord:
    """Restore a cell from a stored JSON object, tolerating pre-v3 rows.

    Every pre-v3 field is required (a missing one is malformed evidence);
    ``value_reason`` is optional because a legacy ``cells.jsonl`` line never
    carried it.
    """
    values: dict[str, Any] = {}
    for field in _LEGACY_CELL_FIELDS:
        values[field] = raw[field]
    values["value_reason"] = raw.get("value_reason")
    return ModelCellRecord(**values)


def state_digest(
    cells: list[ModelCellRecord] | tuple[ModelCellRecord, ...],
    *,
    include_value_reasons: bool = True,
) -> str:
    """Return ``sha256(canonical(cells))`` over the cells sorted by key.

    Canonical means: cells sorted by ``cell_key``, each cell serialised by
    :func:`canonical_json_bytes` (sorted keys, LF, no floats, no locale).

    Args:
        cells: the cells to digest.
        include_value_reasons: when false, the v3 ``value_reason`` field is
            excluded, reproducing the exact payload of a pre-v3 snapshot.
            Recomputation uses this view for legacy snapshots so an upgrade
            does not report unchanged financial state as modified.
    """
    ordered = sorted(cells, key=lambda cell: cell.cell_key)
    payload = canonical_json_bytes(
        [_cell_dict(cell, include_value_reason=include_value_reasons) for cell in ordered]
    )
    return sha256_hexdigest(payload)


def recorded_data_schema_version(schema_versions_json: str) -> int:
    """Return the data schema version a snapshot recorded at write time.

    The version is trustworthy recorded metadata, not an inference from the
    cells: it is written into both the ``model_snapshot`` row and the file
    manifest when the snapshot is first persisted.  A snapshot whose version
    cannot be read is treated as current so the strict digest is required
    (fail closed); a genuine legacy snapshot has no ``value_reason`` and its
    strict digest and legacy digest are identical anyway.
    """
    try:
        parsed = json.loads(schema_versions_json)
    except (json.JSONDecodeError, TypeError):
        return 10**9
    if not isinstance(parsed, dict):
        return 10**9
    version = parsed.get("data")
    if isinstance(version, bool) or not isinstance(version, int):
        return 10**9
    return version


def digest_matches_stored(
    cells: list[ModelCellRecord] | tuple[ModelCellRecord, ...],
    stored_digest: str,
    *,
    recorded_schema_version: int,
) -> str | None:
    """Return the digest view that reproduces ``stored_digest``, or ``None``.

    Compatibility is decided by the snapshot's **recorded** data schema
    version, never by trying whichever view happens to match:

    * a snapshot recorded at schema v3 or later is checked only against the
      current view, which includes ``value_reason`` — a modified reason
      therefore cannot be hidden behind a recomputed legacy digest;
    * a snapshot recorded before v3 is additionally allowed to match the
      legacy view, so an upgrade of an untouched historical snapshot still
      recomputes to ``match``.

    The comparison is exact — no tolerance and no partial credit.

    Raises:
        ValueError: ``recorded_schema_version`` is not a positive integer.
    """
    if (
        isinstance(recorded_schema_version, bool)
        or not isinstance(recorded_schema_version, int)
        or recorded_schema_version < 1
    ):
        raise ValueError("recorded schema version must be a positive integer")
    current = state_digest(cells)
    if current == stored_digest:
        return current
    if recorded_schema_version >= 3:
        return None
    legacy = state_digest(cells, include_value_reasons=False)
    if legacy == stored_digest:
        return legacy
    return None


def write_snapshot_files(
    snapshots_dir: Path,
    cells: list[ModelCellRecord],
    manifest: dict[str, Any],
) -> None:
    """Write ``manifest.json``, ``cells.jsonl`` and ``lineage.jsonl``.

    The snapshot directory is created if missing; existing files for the same
    snapshot id are overwritten with identical content, so re-writing the same
    snapshot is idempotent.
    """
    directory = snapshots_dir / manifest["id"]
    directory.mkdir(parents=True, exist_ok=True)
    manifest_text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (directory / MANIFEST_FILE).write_text(manifest_text, encoding="utf-8")

    lines: list[str] = []
    for cell in sorted(cells, key=lambda cell: cell.cell_key):
        lines.append(canonical_json_bytes(_cell_dict(cell)).decode("utf-8"))
    (directory / CELLS_FILE).write_text("".join(line + "\n" for line in lines), encoding="utf-8")

    lineage: list[str] = []
    for cell in sorted(cells, key=lambda cell: cell.cell_key):
        parsed = json.loads(cell.lineage_json)
        lineage.append(canonical_json_bytes(parsed).decode("utf-8"))
    (directory / LINEAGE_FILE).write_text(
        "".join(line + "\n" for line in lineage), encoding="utf-8"
    )


def read_snapshot_files(snapshots_dir: Path, snapshot_id: str) -> dict[str, Any]:
    """Read a snapshot directory back.

    Returns a dict with ``manifest``, ``cells`` (raw field dicts) and
    ``lineage`` entries, in ``cell_key`` order.

    Raises:
        SnapshotIntegrityError: the directory or a file is missing.
    """
    directory = snapshots_dir / snapshot_id
    manifest_path = directory / MANIFEST_FILE
    cells_path = directory / CELLS_FILE
    lineage_path = directory / LINEAGE_FILE
    missing = [
        str(path.name) for path in (manifest_path, cells_path, lineage_path) if not path.exists()
    ]
    if missing:
        raise SnapshotIntegrityError(
            f"snapshot {snapshot_id} is incomplete: missing {', '.join(missing)}"
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SnapshotIntegrityError(
            f"snapshot {snapshot_id} manifest is not valid JSON: {error}"
        ) from error
    try:
        cells = [
            json.loads(line) for line in cells_path.read_text(encoding="utf-8").splitlines() if line
        ]
        lineage = [
            json.loads(line)
            for line in lineage_path.read_text(encoding="utf-8").splitlines()
            if line
        ]
    except json.JSONDecodeError as error:
        raise SnapshotIntegrityError(
            f"snapshot {snapshot_id} carries a malformed JSON line: {error}"
        ) from error
    return {"manifest": manifest, "cells": cells, "lineage": lineage}


def verify_snapshot_files(snapshots_dir: Path, snapshot_id: str, state_digest_value: str) -> None:
    """Verify a stored snapshot against its recorded ``state_digest``.

    Raises:
        SnapshotIntegrityError: a file is malformed, a cell lacks a required
            field, the recomputed digest differs, or the stored file order is
            not sorted by ``cell_key``.
    """
    loaded = read_snapshot_files(snapshots_dir, snapshot_id)
    try:
        keys = [cell["cell_key"] for cell in loaded["cells"]]
    except (KeyError, TypeError) as error:
        raise SnapshotIntegrityError(
            f"snapshot {snapshot_id} carries a cell without a cell_key"
        ) from error
    if keys != sorted(keys):
        raise SnapshotIntegrityError(f"snapshot {snapshot_id} cells are not sorted by cell_key")
    try:
        restored = [_cell_from_dict(cell) for cell in loaded["cells"]]
    except (KeyError, TypeError) as error:
        raise SnapshotIntegrityError(
            f"snapshot {snapshot_id} carries a malformed cell record"
        ) from error
    recomputed = state_digest(restored)
    if recomputed != state_digest_value:
        raise SnapshotIntegrityError(
            f"snapshot {snapshot_id} digest mismatch: stored {state_digest_value}, "
            f"recomputed {recomputed}"
        )


def lineage_from_json(
    lineage_json: str,
    *,
    snapshot_id: str,
    state_digest_value: str,
    model_version: str,
) -> CellLineage:
    """Parse a ``lineage_json`` column into a :class:`CellLineage`."""
    try:
        data = json.loads(lineage_json)
    except json.JSONDecodeError as error:
        raise SnapshotIntegrityError(f"cell lineage is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SnapshotIntegrityError("cell lineage is not a JSON object")
    batch_id = data.get("import_batch_id")
    batch_ids = tuple(str(item) for item in data.get("import_batch_ids", ()))
    if not batch_ids and isinstance(batch_id, str) and batch_id:
        batch_ids = (batch_id,)
    source_sha = data.get("source_sha256")
    source_shas = tuple(str(item) for item in data.get("source_sha256s", ()))
    if not source_shas and isinstance(source_sha, str) and source_sha:
        source_shas = (source_sha,)
    return CellLineage(
        import_batch_id=batch_id,
        source_sha256=source_sha,
        mapping_digest=data.get("mapping_digest"),
        row_ids=tuple(str(item) for item in data.get("row_ids", ())),
        account_id=data.get("account_id"),
        driver_assumption_ids=tuple(str(item) for item in data.get("driver_assumption_ids", ())),
        model_version=data.get("model_version", model_version),
        snapshot_id=data.get("snapshot_id", snapshot_id),
        state_digest=data.get("state_digest", state_digest_value),
        import_batch_ids=tuple(sorted(batch_ids)),
        source_sha256s=tuple(sorted(source_shas)),
    )


@dataclasses.dataclass(frozen=True)
class SnapshotFiles:
    """The artefacts of one snapshot directory, read back."""

    manifest: dict[str, Any]
    cells: list[ModelCellRecord]
