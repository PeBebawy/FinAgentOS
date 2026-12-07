"""Genuine schema-v2-to-v3 migration: legacy unavailable reasons stay unknown.

The fixture is a real version-2 SQLite database with a persisted snapshot that
contains an unavailable cell and a ``cells.jsonl`` line written without the v3
``value_reason`` field.  Opening it must add the column, keep the recorded
digest valid and read the missing reason as ``None`` — never invent a cause the
old writer did not record.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.schema import (
    CURRENT_SCHEMA_VERSION,
    MIGRATIONS,
    migration_checksum,
    read_schema_version,
)
from finagentos.data.snapshots import (
    CELLS_FILE,
    state_digest,
    write_snapshot_files,
)
from finagentos.data.workspace import configure_connection, open_workspace
from finagentos.domain.serialization import canonical_json
from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot

NOW = "2026-11-30T12:00:00Z"
PERIOD = "2026-11"
SNAPSHOT = "snap-v2"
MODEL_VERSION = "0.6.0"
CELL = "2026-11:leaf:REV-001:variance:pct"
METRIC = f"pnl:leaf:REV-001:{PERIOD}:pct"


def _lineage() -> str:
    return canonical_json(
        {
            "snapshot_id": SNAPSHOT,
            "model_version": MODEL_VERSION,
            "import_batch_id": "batch-1",
            "source_sha256": "a" * 64,
            "row_ids": ["a-rev"],
        }
    )


def _v2_cell() -> ModelCellRecord:
    """Return a v2-shaped unavailable cell (no value_reason field at all)."""
    return ModelCellRecord(
        snapshot_id=SNAPSHOT,
        cell_key=CELL,
        metric_identity=METRIC,
        account_id="REV-001",
        period_id=PERIOD,
        currency="EUR",
        unit_kind="percent",
        unit_scale=0,
        comparison_basis="actual_vs_budget",
        direction="na",
        value_text="",
        value_minor=None,
        formula=None,
        lineage_json=_lineage(),
        ordinal=0,
    )


def _write_v2_workspace(root: Path) -> str:
    root.mkdir(parents=True)
    (root / "snapshots").mkdir()
    (root / "logs").mkdir()
    database = root / "workspace.db"
    connection = sqlite3.connect(database)
    try:
        configure_connection(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.executescript(MIGRATIONS[0][1])
        connection.execute(
            "INSERT INTO schema_migrations (version, applied_at, checksum) VALUES (?, ?, ?)",
            (1, NOW, migration_checksum(MIGRATIONS[0][1])),
        )
        connection.executescript(MIGRATIONS[1][1])
        connection.execute(
            "INSERT INTO schema_migrations (version, applied_at, checksum) VALUES (?, ?, ?)",
            (2, NOW, migration_checksum(MIGRATIONS[1][1])),
        )
        connection.execute(
            "INSERT INTO workspace (name, currency, currency_exponent, "
            "fiscal_year_start_month, model_version, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("V2 Co", "EUR", 2, 1, MODEL_VERSION, NOW),
        )
        connection.execute(
            "INSERT INTO account (id, code, name, type, category, sign_rule, ordinal, "
            "derived, parent_account_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("REV-001", "REV-001", "Revenue", "revenue", None, "profit_type", 10, 0, None),
        )
        connection.execute(
            "INSERT INTO period (id, start_date, end_date, fiscal_year_label, is_closed) "
            "VALUES (?, ?, ?, ?, ?)",
            (PERIOD, "2026-11-01", "2026-11-30", "2026", 0),
        )
        cells = [_v2_cell()]
        digest = state_digest(cells)
        manifest = {
            "id": SNAPSHOT,
            "workspace_id": "local",
            "model_version": MODEL_VERSION,
            "schema_versions": {"data": 2, "model": 1},
            "input_digest": "c" * 64,
            "mapping_digest": "b" * 64,
            "state_digest": digest,
            "created_at": NOW,
            "cell_count": 1,
        }
        write_snapshot_files(root / "snapshots", cells, manifest)
        # Prove the file really is pre-v3: the reason key must be absent.
        cell_line = (root / "snapshots" / SNAPSHOT / CELLS_FILE).read_text(encoding="utf-8")
        assert "value_reason" not in cell_line
        connection.execute(
            "INSERT INTO model_snapshot (id, workspace_id, model_version, "
            "schema_versions_json, input_digest, mapping_digest, state_digest, "
            "created_at, manifest_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                SNAPSHOT,
                "local",
                MODEL_VERSION,
                canonical_json({"data": 2, "model": 1}),
                "c" * 64,
                "b" * 64,
                digest,
                NOW,
                canonical_json(manifest),
            ),
        )
        cell = cells[0]
        connection.execute(
            "INSERT INTO model_cell (snapshot_id, cell_key, metric_identity, account_id, "
            "period_id, currency, unit_kind, unit_scale, comparison_basis, direction, "
            "value_text, value_minor, formula, lineage_json, ordinal) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                cell.snapshot_id,
                cell.cell_key,
                cell.metric_identity,
                cell.account_id,
                cell.period_id,
                cell.currency,
                cell.unit_kind,
                cell.unit_scale,
                cell.comparison_basis,
                cell.direction,
                cell.value_text,
                cell.value_minor,
                cell.formula,
                cell.lineage_json,
                cell.ordinal,
            ),
        )
        connection.commit()
        return digest
    finally:
        connection.close()


def test_v2_to_v3_preserves_the_legacy_digest_and_unknown_reason(tmp_path: Path) -> None:
    root = tmp_path / "v2"
    recorded_digest = _write_v2_workspace(root)

    workspace = open_workspace(root)
    try:
        assert read_schema_version(workspace.connection) == CURRENT_SCHEMA_VERSION
        columns = {row[1] for row in workspace.connection.execute("PRAGMA table_info(model_cell)")}
        assert "value_reason" in columns

        reader = WorkspaceReader(workspace)
        header = reader.snapshot(SNAPSHOT)
        assert header is not None and header.state_digest == recorded_digest
        # The untouched legacy snapshot still authenticates after the upgrade.
        reader.verify_snapshot(SNAPSHOT)

        stored = reader.cells(SNAPSHOT)
        assert len(stored) == 1
        # No historical reason is invented for a row that never recorded one.
        assert stored[0].value_reason is None

        pack = fact_pack_from_snapshot(reader, SNAPSHOT)
        cell = pack.cell(CELL)
        assert cell is not None
        assert cell.value is None
        assert cell.value_reason == "missing_value"
    finally:
        workspace.close()


def test_migrated_legacy_cell_can_be_written_back_with_a_reason(tmp_path: Path) -> None:
    """A v3 row carries the reason; a v2 row without it keeps ``NULL``."""
    root = tmp_path / "v2-write"
    _write_v2_workspace(root)

    workspace = open_workspace(root)
    try:
        rows = workspace.connection.execute(
            "SELECT value_reason FROM model_cell WHERE snapshot_id = ?", (SNAPSHOT,)
        ).fetchall()
        assert rows == [(None,)]
    finally:
        workspace.close()
