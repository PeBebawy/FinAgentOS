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
    "read_snapshot_files",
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
)


def _cell_dict(cell: ModelCellRecord) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for field in _CELL_FIELDS:
        data[field] = getattr(cell, field)
    return data


def state_digest(cells: list[ModelCellRecord] | tuple[ModelCellRecord, ...]) -> str:
    """Return ``sha256(canonical(cells))`` over the cells sorted by key.

    Canonical means: cells sorted by ``cell_key``, each cell serialised by
    :func:`canonical_json_bytes` (sorted keys, LF, no floats, no locale).
    """
    ordered = sorted(cells, key=lambda cell: cell.cell_key)
    payload = canonical_json_bytes([_cell_dict(cell) for cell in ordered])
    return sha256_hexdigest(payload)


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
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cells = [
        json.loads(line) for line in cells_path.read_text(encoding="utf-8").splitlines() if line
    ]
    lineage = [
        json.loads(line) for line in lineage_path.read_text(encoding="utf-8").splitlines() if line
    ]
    return {"manifest": manifest, "cells": cells, "lineage": lineage}


def verify_snapshot_files(snapshots_dir: Path, snapshot_id: str, state_digest_value: str) -> None:
    """Verify a stored snapshot against its recorded ``state_digest``.

    Raises:
        SnapshotIntegrityError: the recomputed digest differs, or the stored
            file order is not sorted by ``cell_key``.
    """
    loaded = read_snapshot_files(snapshots_dir, snapshot_id)
    keys = [cell["cell_key"] for cell in loaded["cells"]]
    if keys != sorted(keys):
        raise SnapshotIntegrityError(f"snapshot {snapshot_id} cells are not sorted by cell_key")
    restored = [
        ModelCellRecord(**{field: cell[field] for field in _CELL_FIELDS})
        for cell in loaded["cells"]
    ]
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
    return CellLineage(
        import_batch_id=data.get("import_batch_id"),
        source_sha256=data.get("source_sha256"),
        mapping_digest=data.get("mapping_digest"),
        row_ids=tuple(data.get("row_ids", ())),
        account_id=data.get("account_id"),
        driver_assumption_ids=tuple(data.get("driver_assumption_ids", ())),
        model_version=data.get("model_version", model_version),
        snapshot_id=data.get("snapshot_id", snapshot_id),
        state_digest=data.get("state_digest", state_digest_value),
    )


@dataclasses.dataclass(frozen=True)
class SnapshotFiles:
    """The artefacts of one snapshot directory, read back."""

    manifest: dict[str, Any]
    cells: list[ModelCellRecord]
