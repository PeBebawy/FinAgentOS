"""Independent recomputation of a persisted snapshot (B9).

Recomputation rebuilds the financial model from the stored inputs the snapshot
manifest names — the selected import batches, their current rows, the chart of
accounts, the driver assumptions and the model version — and compares the
result with the persisted cells.  It does not relabel stored output as a
recomputation: the kernel runs again and its digest is compared.

Classifications (documented in ``docs/CLI.md``):

``match``
    Recomputed canonical state equals the persisted digest.
``incompatible_model_version``
    The snapshot was produced by a different model version; no valid
    comparison is attempted, and this is not treated as tampering.
``missing_source_evidence``
    A selected batch or its rows no longer exist.
``changed_input_data``
    The stored source rows, chart, drivers or selection differ from the ones
    the snapshot was built on.
``modified_persisted_results``
    Inputs are unchanged but the persisted database cells differ from the
    recomputation.
``invalid_snapshot_artifact``
    The snapshot's files are missing or do not match its recorded digest.
``unsupported_recomputation``
    The snapshot does not record enough input identity to recompute.

A hash is evidence of consistency under a trust model, never proof that the
source data is externally true.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from finagentos.app.compute import _chart_digest, _input_digest, _source_rows_digest
from finagentos.app.materialize import materialize_cells
from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.snapshots import (
    digest_matches_stored,
    recorded_data_schema_version,
    verify_snapshot_files,
)
from finagentos.data.snapshots import (
    state_digest as storage_digest,
)
from finagentos.data.workspace import Workspace
from finagentos.kernel.snapshot import snapshot_from_reader

__all__ = ["RecomputeResult", "RecomputeStatus", "recompute_snapshot"]


class RecomputeStatus(StrEnum):
    """The documented independent-recomputation classifications."""

    MATCH = "match"
    INCOMPATIBLE_MODEL_VERSION = "incompatible_model_version"
    MISSING_SOURCE_EVIDENCE = "missing_source_evidence"
    CHANGED_INPUT_DATA = "changed_input_data"
    MODIFIED_PERSISTED_RESULTS = "modified_persisted_results"
    INVALID_SNAPSHOT_ARTIFACT = "invalid_snapshot_artifact"
    UNSUPPORTED_RECOMPUTATION = "unsupported_recomputation"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class CellDifference:
    """One stored cell whose value or presence differs from the recomputation."""

    cell_key: str
    stored: str | None
    recomputed: str | None


@dataclass(frozen=True, slots=True)
class RecomputeResult:
    """The outcome of one independent recomputation."""

    snapshot_id: str
    status: RecomputeStatus
    stored_digest: str
    recomputed_digest: str | None
    model_version: str
    input_digest: str
    differences: tuple[CellDifference, ...] = ()
    detail: str | None = None

    @property
    def matches(self) -> bool:
        """Return whether the financial state matched exactly."""
        return self.status is RecomputeStatus.MATCH


_EMPTY: Final[str] = ""


def _manifest_input(header_manifest: str) -> dict[str, object] | None:
    """Return the recorded input definition, or ``None``."""
    try:
        manifest = json.loads(header_manifest)
    except json.JSONDecodeError:
        return None
    if not isinstance(manifest, dict):
        return None
    recorded = manifest.get("input")
    if not isinstance(recorded, dict):
        return None
    if not isinstance(recorded.get("period"), str):
        return None
    datasets = recorded.get("datasets")
    if not isinstance(datasets, dict) or not datasets:
        return None
    if any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in datasets.items()
    ):
        return None
    return recorded


def _authentication_failure(
    workspace: Workspace, snapshot_id: str, expected: str
) -> RecomputeStatus:
    """Distinguish a bad artifact from a modified database cell."""
    try:
        verify_snapshot_files(workspace.snapshots_dir, snapshot_id, expected)
    except DataError:
        return RecomputeStatus.INVALID_SNAPSHOT_ARTIFACT
    return RecomputeStatus.MODIFIED_PERSISTED_RESULTS


def _differences(
    reader: WorkspaceReader, snapshot_id: str, fresh_cells: Sequence[ModelCellRecord]
) -> tuple[CellDifference, ...]:
    """Return cell-key level differences between stored and recomputed cells."""
    stored = {cell.cell_key: cell.value_text for cell in reader.cells(snapshot_id)}
    fresh = {cell.cell_key: cell.value_text for cell in fresh_cells}
    keys = sorted(set(stored) | set(fresh))
    return tuple(
        CellDifference(cell_key=key, stored=stored.get(key), recomputed=fresh.get(key))
        for key in keys
        if stored.get(key) != fresh.get(key)
    )


def recompute_snapshot(workspace: Workspace, snapshot_id: str) -> RecomputeResult:
    """Recompute one persisted snapshot from its recorded inputs.

    Args:
        workspace: the open workspace.
        snapshot_id: the snapshot to recompute.

    Raises:
        Nothing: every failure becomes a documented classification.
    """
    reader = WorkspaceReader(workspace)
    header = reader.snapshot(snapshot_id)
    if header is None:
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=RecomputeStatus.MISSING_SOURCE_EVIDENCE,
            stored_digest=_EMPTY,
            recomputed_digest=None,
            model_version=_EMPTY,
            input_digest=_EMPTY,
            detail=f"snapshot {snapshot_id!r} does not exist",
        )
    if header.model_version != reader.workspace_config().model_version:
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=RecomputeStatus.INCOMPATIBLE_MODEL_VERSION,
            stored_digest=header.state_digest,
            recomputed_digest=None,
            model_version=header.model_version,
            input_digest=header.input_digest,
            detail=(
                f"snapshot model version {header.model_version!r} differs from the "
                f"workspace model version {reader.workspace_config().model_version!r}; "
                "no valid comparison is attempted"
            ),
        )
    recorded = _manifest_input(header.manifest_json)
    if recorded is None:
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=RecomputeStatus.UNSUPPORTED_RECOMPUTATION,
            stored_digest=header.state_digest,
            recomputed_digest=None,
            model_version=header.model_version,
            input_digest=header.input_digest,
            detail="the snapshot manifest does not record its selected inputs",
        )
    period = str(recorded["period"])
    raw_datasets = recorded["datasets"]
    if not isinstance(raw_datasets, dict):  # pragma: no cover - validated above
        raise AssertionError("manifest datasets must be an object")
    datasets = {str(key): str(value) for key, value in raw_datasets.items()}

    try:
        reader.verify_snapshot(snapshot_id)
    except DataError as error:
        status = _authentication_failure(workspace, snapshot_id, header.state_digest)
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=status,
            stored_digest=header.state_digest,
            recomputed_digest=None,
            model_version=header.model_version,
            input_digest=header.input_digest,
            detail=str(error),
        )

    for batch_id in datasets.values():
        if reader.batch(batch_id) is None:
            return RecomputeResult(
                snapshot_id=snapshot_id,
                status=RecomputeStatus.MISSING_SOURCE_EVIDENCE,
                stored_digest=header.state_digest,
                recomputed_digest=None,
                model_version=header.model_version,
                input_digest=header.input_digest,
                detail=f"selected import batch {batch_id!r} no longer exists",
            )
    try:
        snapshot = snapshot_from_reader(reader, dataset_batches=datasets)
    except Exception as error:
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=RecomputeStatus.MISSING_SOURCE_EVIDENCE,
            stored_digest=header.state_digest,
            recomputed_digest=None,
            model_version=header.model_version,
            input_digest=header.input_digest,
            detail=str(error),
        )

    current_input = _input_digest(reader, snapshot, period=period, dataset_batches=datasets)
    input_changed = current_input != header.input_digest
    input_detail: str | None = None
    if input_changed:
        input_detail = (
            "the selected rows, chart, drivers or model version differ from the "
            "snapshot input digest"
        )
    elif _source_rows_digest(reader, datasets) != recorded.get("source_rows_digest"):
        input_changed = True
        input_detail = "the stored import rows differ from the rows the snapshot recorded"
    elif _chart_digest(reader) != recorded.get("chart_digest"):
        input_changed = True
        input_detail = "the chart of accounts differs from the chart the snapshot recorded"

    batch_metadata = {}
    for batch_id in datasets.values():
        record = reader.batch(batch_id)
        if record is not None:
            batch_metadata[batch_id] = record
    fresh_cells = materialize_cells(
        snapshot,
        period=period,
        snapshot_id=snapshot_id,
        batch_metadata=batch_metadata,
        account_ids={code: account_id for account_id, code in reader.account_id_codes().items()},
    )
    matched_digest = digest_matches_stored(
        fresh_cells,
        header.state_digest,
        recorded_schema_version=recorded_data_schema_version(header.schema_versions_json),
    )
    fresh_digest = matched_digest or storage_digest(fresh_cells)
    if matched_digest is not None and not input_changed:
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=RecomputeStatus.MATCH,
            stored_digest=header.state_digest,
            recomputed_digest=fresh_digest,
            model_version=header.model_version,
            input_digest=header.input_digest,
        )
    if matched_digest is not None:
        # The stored cells still reproduce, but the inputs behind them have
        # changed: that is a changed-input finding, not a match.
        return RecomputeResult(
            snapshot_id=snapshot_id,
            status=RecomputeStatus.CHANGED_INPUT_DATA,
            stored_digest=header.state_digest,
            recomputed_digest=fresh_digest,
            model_version=header.model_version,
            input_digest=header.input_digest,
            detail=input_detail,
        )
    differences = _differences(reader, snapshot_id, fresh_cells)
    return RecomputeResult(
        snapshot_id=snapshot_id,
        status=(
            RecomputeStatus.CHANGED_INPUT_DATA
            if input_changed
            else RecomputeStatus.MODIFIED_PERSISTED_RESULTS
        ),
        stored_digest=header.state_digest,
        recomputed_digest=fresh_digest,
        model_version=header.model_version,
        input_digest=header.input_digest,
        differences=differences,
        detail=input_detail
        or "inputs are unchanged but the persisted cells differ from the recomputation",
    )
