"""Compute a financial period and persist it as a versioned snapshot.

The service is the only path from stored import rows to a durable snapshot.
It builds the kernel snapshot from explicitly selected batches, asks the
kernel/verifier fact-pack builder for the supported facts, materialises them
as stored cells and writes the snapshot in one storage transaction.

Identity is deterministic: the input digest covers the selected batches, the
period, the drivers and the model version, and the default snapshot id is
derived from it.  Re-running the same selection returns the same snapshot
instead of creating a second, competing one.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

from finagentos.app.errors import SnapshotConflictError, ValidationFailure
from finagentos.app.materialize import materialize_cells
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord, SnapshotHeader
from finagentos.data.schema import CURRENT_SCHEMA_VERSION
from finagentos.data.snapshots import digest_matches_stored, recorded_data_schema_version
from finagentos.data.workspace import Workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.serialization import canonical_json_bytes, sha256_hexdigest
from finagentos.kernel.digest import state_digest as kernel_digest
from finagentos.kernel.snapshot import Snapshot, snapshot_from_reader

__all__ = ["ComputedSnapshot", "compute_period", "input_digest_for", "suggest_snapshot_id"]


@dataclass(frozen=True, slots=True)
class ComputedSnapshot:
    """The result of one deterministic computation and its persisted identity."""

    snapshot: Snapshot
    snapshot_id: str
    kernel_digest: str
    storage_digest: str
    input_digest: str
    cells: tuple[ModelCellRecord, ...]
    header: SnapshotHeader
    created: bool


def _driver_payload(snapshot: Snapshot) -> list[dict[str, object]]:
    """Return the canonical driver inputs of a snapshot."""
    return [
        {
            "assumption_id": driver.assumption_id,
            "dataset_label": driver.dataset_label,
            "account_id": driver.account_id,
            "period_id": driver.period_id,
            "quantity": canonical_decimal(driver.quantity),
            "rate": canonical_decimal(driver.rate.amount),
            "unit": driver.unit,
        }
        for driver in sorted(
            snapshot.drivers,
            key=lambda item: (item.dataset_label, item.account_id, item.period_id),
        )
    ]


def _source_rows_digest(reader: WorkspaceReader, dataset_batches: dict[str, str]) -> str:
    """Return a digest of the stored rows the selected batches contribute.

    The source-file SHA-256 proves the file; this digest proves the rows the
    database currently holds, so a modified import row is detected as
    changed input rather than as a modified result.
    """
    rows: list[dict[str, object]] = []
    for label in sorted(dataset_batches):
        batch_id = dataset_batches[label]
        for row in reader.import_rows(batch_id):
            rows.append(
                {
                    "dataset": label,
                    "batch_id": batch_id,
                    "row_id": row.row_id,
                    "account_id": row.account_id,
                    "period_id": row.period_id,
                    "amount_minor": row.amount_minor,
                    "currency": row.currency,
                    "dimensions": row.dimension_json,
                    "status": row.row_status,
                }
            )
    rows.sort(key=lambda item: (str(item["dataset"]), str(item["row_id"])))
    return sha256_hexdigest(canonical_json_bytes(rows))


def _chart_digest(reader: WorkspaceReader) -> str:
    """Return a digest of the chart of accounts the model was computed on."""
    payload = [
        {
            "id": account_id,
            "code": account.code,
            "name": account.name,
            "type": account.account_type.value,
            "category": None if account.category is None else account.category.value,
            "sign_rule": account.effective_sign_rule.value,
            "ordinal": account.ordinal,
            "derived": account.derived,
            "parent": account.parent_account_id,
        }
        for account_id, code in sorted(reader.account_id_codes().items())
        for account in reader.accounts()
        if account.code == code
    ]
    return sha256_hexdigest(canonical_json_bytes(payload))


def _selection_payload(
    reader: WorkspaceReader, dataset_batches: dict[str, str]
) -> dict[str, object]:
    """Return the canonical selected-input payload for the digest."""
    datasets: dict[str, object] = {}
    for label in sorted(dataset_batches):
        batch = reader.batch(dataset_batches[label])
        if batch is None:
            raise ValidationFailure(f"import batch {dataset_batches[label]!r} does not exist")
        datasets[label] = {
            "batch_id": batch.id,
            "kind": batch.kind,
            "source_sha256": batch.source_sha256,
            "mapping_digest": batch.mapping_digest,
            "row_count": batch.row_count,
        }
    return {
        "currency": reader.workspace_config().currency.code,
        "datasets": datasets,
        "model_version": reader.workspace_config().model_version,
    }


def input_digest_for(
    reader: WorkspaceReader,
    *,
    period: str,
    dataset_batches: dict[str, str],
) -> str:
    """Return the deterministic digest of the selected financial inputs."""
    snapshot = snapshot_from_reader(reader, dataset_batches=dataset_batches)
    return _input_digest(reader, snapshot, period=period, dataset_batches=dataset_batches)


def _input_digest(
    reader: WorkspaceReader,
    snapshot: Snapshot,
    *,
    period: str,
    dataset_batches: dict[str, str],
) -> str:
    """Return the digest from an already-built kernel snapshot."""
    payload = _selection_payload(reader, dataset_batches)
    payload["period"] = period
    payload["drivers"] = _driver_payload(snapshot)
    payload["source_rows_digest"] = _source_rows_digest(reader, dataset_batches)
    payload["chart_digest"] = _chart_digest(reader)
    return sha256_hexdigest(canonical_json_bytes(payload))


def suggest_snapshot_id(period: str, input_digest: str) -> str:
    """Return the deterministic default snapshot id for a selection."""
    return f"snap-{period}-{input_digest[:12]}"


def _validate_period(snapshot: Snapshot, period: str) -> None:
    """Refuse a period the selected data does not describe at all."""
    if not any(period == row.period_id for dataset in snapshot.datasets for row in dataset.rows):
        raise ValidationFailure(
            f"period {period!r} has no selected rows; nothing was computed or persisted"
        )


def compute_period(
    workspace: Workspace,
    *,
    period: str,
    dataset_batches: dict[str, str],
    actor: str,
    now: str,
    snapshot_id: str | None = None,
    actual_label: str | None = None,
    comparison_basis: str | None = None,
    contribution_account: str = "operating_result",
) -> ComputedSnapshot:
    """Compute one period and persist its snapshot.

    Args:
        workspace: the open workspace.
        period: the selected ``YYYY-MM`` period.
        dataset_batches: explicit dataset label -> import batch id.
        actor: the change-log actor.
        now: the caller-supplied timestamp (the service reads no clock).
        snapshot_id: optional explicit id; defaults to a digest-derived id.
        actual_label: explicit actual dataset label for ambiguous selections.
        comparison_basis: explicit comparison dataset label.
        contribution_account: the line whose ranked contributions are stored.

    Raises:
        ValidationFailure: the input selection is invalid or the period has
            no selected rows.
        SnapshotConflictError: the id already exists with different content.
    """
    reader = WorkspaceReader(workspace)
    snapshot = snapshot_from_reader(
        reader,
        dataset_batches=dataset_batches,
        actual_label=actual_label,
        comparison_basis=comparison_basis,
    )
    _validate_period(snapshot, period)
    input_digest = _input_digest(reader, snapshot, period=period, dataset_batches=dataset_batches)
    input_definition = {
        "period": period,
        "datasets": {label: dataset_batches[label] for label in sorted(dataset_batches)},
        "source_rows_digest": _source_rows_digest(reader, dataset_batches),
        "chart_digest": _chart_digest(reader),
    }
    resolved_id = snapshot_id or suggest_snapshot_id(period, input_digest)
    batch_metadata = {}
    for batch_id in dataset_batches.values():
        record = reader.batch(batch_id)
        if record is not None:
            batch_metadata[batch_id] = record
    cells = materialize_cells(
        snapshot,
        period=period,
        snapshot_id=resolved_id,
        batch_metadata=batch_metadata,
        account_ids={code: account_id for account_id, code in reader.account_id_codes().items()},
        contribution_account=contribution_account,
    )
    mapping_digest = sha256_hexdigest(
        canonical_json_bytes(
            sorted({batch.mapping_digest for batch in batch_metadata.values() if batch is not None})
        )
    )
    writer = WorkspaceWriter(workspace)
    existing = reader.snapshot(resolved_id)
    created = existing is None
    if existing is not None:
        matched_digest = digest_matches_stored(
            cells,
            existing.state_digest,
            recorded_schema_version=recorded_data_schema_version(existing.schema_versions_json),
        )
        if matched_digest is None:
            raise SnapshotConflictError(
                f"snapshot {resolved_id!r} already exists with different financial content"
            )
        with contextlib.suppress(Exception):
            reader.verify_snapshot(resolved_id)
            return ComputedSnapshot(
                snapshot=snapshot,
                snapshot_id=resolved_id,
                kernel_digest=kernel_digest(snapshot),
                storage_digest=matched_digest,
                input_digest=existing.input_digest,
                cells=cells,
                header=existing,
                created=False,
            )
        raise SnapshotConflictError(
            f"snapshot {resolved_id!r} exists but its stored artefacts failed verification"
        )
    stored_digest = writer.record_snapshot(
        resolved_id,
        list(cells),
        workspace_id="local",
        model_version=snapshot.model_version,
        schema_versions={"data": CURRENT_SCHEMA_VERSION, "model": 1},
        input_digest=input_digest,
        mapping_digest=mapping_digest,
        created_at=now,
        actor=actor,
        manifest_extra={"input": input_definition},
    )
    header = reader.snapshot(resolved_id)
    if header is None:  # pragma: no cover - the writer just committed it
        raise ValidationFailure(f"snapshot {resolved_id!r} was not persisted")
    reader.verify_snapshot(resolved_id)
    return ComputedSnapshot(
        snapshot=snapshot,
        snapshot_id=resolved_id,
        kernel_digest=kernel_digest(snapshot),
        storage_digest=stored_digest,
        input_digest=input_digest,
        cells=cells,
        header=header,
        created=created,
    )
