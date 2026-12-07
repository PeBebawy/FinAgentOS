"""B9 independent recomputation and tampering-detection tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_compute_persist import NOW, _compute, _seed  # type: ignore[import-not-found]

from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.currency import Currency


@pytest.fixture
def workspace(tmp_path: Path):
    ws = create_workspace(
        tmp_path / "ws",
        name="Recompute Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.6.0",
        applied_at=NOW,
    )
    _seed(WorkspaceWriter(ws))
    yield ws
    ws.close()


def test_recomputation_matches_a_fresh_snapshot(workspace) -> None:
    computed = _compute(workspace)
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.MATCH
    assert result.matches is True
    assert result.stored_digest == result.recomputed_digest == computed.storage_digest
    assert result.differences == ()


def test_unknown_snapshot_is_missing_source_evidence(workspace) -> None:
    result = recompute_snapshot(workspace, "does-not-exist")
    assert result.status is RecomputeStatus.MISSING_SOURCE_EVIDENCE


def test_modified_source_row_is_changed_input_data(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute(
        "UPDATE import_row SET amount_minor = 999999 WHERE row_id = 'a-cogs'"
    )
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.CHANGED_INPUT_DATA
    assert result.differences
    assert any(difference.cell_key for difference in result.differences)


def test_modified_chart_of_accounts_is_changed_input_data(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute(
        "UPDATE account SET name = 'Renamed revenue' WHERE code = 'REV-001'"
    )
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.CHANGED_INPUT_DATA


def test_modified_driver_assumption_is_changed_input_data(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute(
        "UPDATE driver_assumption SET quantity_text = '777' WHERE id = 'd-actual'"
    )
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.CHANGED_INPUT_DATA


def test_modified_dataset_selection_is_changed_input_data(workspace) -> None:
    computed = _compute(workspace)
    header = workspace.connection.execute(
        "SELECT manifest_json FROM model_snapshot WHERE id = ?", (computed.snapshot_id,)
    ).fetchone()
    manifest = json.loads(header[0])
    manifest["input"]["datasets"]["budget"] = "b-budget-alt"
    workspace.connection.execute(
        "UPDATE model_snapshot SET manifest_json = ? WHERE id = ?",
        (json.dumps(manifest, sort_keys=True), computed.snapshot_id),
    )
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.CHANGED_INPUT_DATA


def test_modified_persisted_cell_is_modified_results(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute(
        "UPDATE model_cell SET value_text = '123456.78' WHERE snapshot_id = ? AND cell_key = ?",
        (computed.snapshot_id, computed.cells[0].cell_key),
    )
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.MODIFIED_PERSISTED_RESULTS
    assert "database rows do not match" in (result.detail or "")


def test_modified_snapshot_artifact_is_invalid_artifact(workspace) -> None:
    computed = _compute(workspace)
    path = workspace.snapshots_dir / computed.snapshot_id / "cells.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.INVALID_SNAPSHOT_ARTIFACT


def test_model_version_difference_is_explicit_incompatibility(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute("UPDATE workspace SET model_version = '0.7.0'")
    workspace.connection.commit()
    workspace.close()
    from finagentos.data.workspace import open_workspace

    reopened = open_workspace(workspace.root)
    try:
        result = recompute_snapshot(reopened, computed.snapshot_id)
    finally:
        reopened.close()
    assert result.status is RecomputeStatus.INCOMPATIBLE_MODEL_VERSION
    assert "no valid comparison" in (result.detail or "")


def test_snapshot_without_recorded_inputs_is_unsupported(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute(
        "UPDATE model_snapshot SET manifest_json = '{}' WHERE id = ?", (computed.snapshot_id,)
    )
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.UNSUPPORTED_RECOMPUTATION


def test_missing_batch_is_missing_source_evidence(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute("DELETE FROM import_row WHERE batch_id = 'b-budget'")
    workspace.connection.execute("DELETE FROM import_batch WHERE id = 'b-budget'")
    workspace.connection.commit()
    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status in (
        RecomputeStatus.MISSING_SOURCE_EVIDENCE,
        RecomputeStatus.CHANGED_INPUT_DATA,
    )
