"""Persisted advanced window results are derived, digest-bound and recomputable."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from finagentos.api.services import load_snapshot_view
from finagentos.app.advanced_results import (
    persist_window_results,
    verify_stored_window,
    window_records,
)
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_workspace
from finagentos.data.writer import WorkspaceWriter

NOW = "2026-12-01T00:00:00Z"


def test_window_results_persist_and_recompute(api: dict[str, object]) -> None:
    root = Path(api["root"])  # type: ignore[arg-type]
    snapshot_id = str(api["snapshot_id"])
    workspace = open_workspace(root / "demo")
    try:
        reader = WorkspaceReader(workspace)
        writer = WorkspaceWriter(workspace)
        view = load_snapshot_view(reader, snapshot_id)
        period = sorted(
            {row.period_id for dataset in view.snapshot.datasets for row in dataset.rows}
        )[-1]
        records = window_records(
            view.snapshot,
            snapshot_id=snapshot_id,
            period=period,
            created_at=NOW,
        )
        assert records
        written = persist_window_results(writer, records, actor="test", now=NOW)
        assert written == len(records)
        # Re-persisting identical content is idempotent.
        assert persist_window_results(writer, records, actor="test", now=NOW) == 0

        stored = reader.window_results(snapshot_id)
        assert len(stored) == len(records)
        for record in stored:
            assert verify_stored_window(view.snapshot, record) == ()

        # A tampered stored value is detected by recomputation, never trusted.
        tampered = replace(stored[0], value_text="999999.99")
        mismatches = verify_stored_window(view.snapshot, tampered)
        assert any(item.field == "value_text" for item in mismatches)
        assert any(item.field == "result_digest_integrity" for item in mismatches)
    finally:
        workspace.close()
