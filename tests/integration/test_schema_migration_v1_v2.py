"""Genuine schema-v1 migration integration test.

The fixture is a real version-1 SQLite database, not a fresh workspace.  It
contains a stored snapshot, its file artefacts and a claim row written with
the v1 schema.  Opening it must apply every later migration, preserve every
v1 value, make the ledger usable and be safe to replay.
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.schema import (
    CURRENT_SCHEMA_VERSION,
    MIGRATIONS,
    apply_migrations,
    migration_checksum,
    read_schema_version,
)
from finagentos.data.snapshots import state_digest, write_snapshot_files
from finagentos.data.workspace import configure_connection, open_workspace
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.serialization import canonical_json
from finagentos.verify import (
    ClaimLedger,
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    ReviewDecision,
    Unit,
    UnitKind,
    fact_pack_from_snapshot,
)

NOW = "2026-11-30T12:00:00Z"
PERIOD = "2026-11"
SNAPSHOT = "snap-v1"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
CELL = "2026-11:leaf:REV-001:variance"
METRIC = f"pnl:leaf:REV-001:{PERIOD}"


def _lineage() -> str:
    return canonical_json(
        {
            "snapshot_id": SNAPSHOT,
            "model_version": MODEL_VERSION,
            "import_batch_id": "batch-1",
            "source_sha256": "a" * 64,
            "row_ids": ["a-rev", "b-rev"],
        }
    )


def _v1_cell() -> ModelCellRecord:
    return ModelCellRecord(
        snapshot_id=SNAPSHOT,
        cell_key=CELL,
        metric_identity=METRIC,
        account_id="REV-001",
        period_id=PERIOD,
        currency="EUR",
        unit_kind="currency",
        unit_scale=0,
        comparison_basis="actual_vs_budget",
        direction="favourable",
        value_text=canonical_decimal(Decimal("200.00")),
        value_minor=20_000,
        formula=None,
        lineage_json=_lineage(),
        ordinal=0,
    )


def _typed_claim(*, claim_id: str, value: str) -> dict[str, object]:
    return {
        "claim_id": claim_id,
        "claim_type": "fact",
        "text": f"Revenue variance was EUR {value}.",
        "value": value,
        "metric_identity": METRIC,
        "account": "REV-001",
        "period": PERIOD,
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": [CELL], "row_ids": ["a-rev"]},
    }


def _write_v1_workspace(root: Path) -> None:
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
        connection.execute(
            "INSERT INTO workspace (name, currency, currency_exponent, "
            "fiscal_year_start_month, model_version, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("V1 Co", "EUR", 2, 1, MODEL_VERSION, NOW),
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
        cells = [_v1_cell()]
        digest = state_digest(cells)
        manifest = {
            "id": SNAPSHOT,
            "workspace_id": "local",
            "model_version": MODEL_VERSION,
            "schema_versions": {"data": 1},
            "input_digest": "c" * 64,
            "mapping_digest": "b" * 64,
            "state_digest": digest,
            "created_at": NOW,
            "cell_count": 1,
        }
        write_snapshot_files(root / "snapshots", cells, manifest)
        connection.execute(
            "INSERT INTO model_snapshot (id, workspace_id, model_version, "
            "schema_versions_json, input_digest, mapping_digest, state_digest, "
            "created_at, manifest_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                SNAPSHOT,
                "local",
                MODEL_VERSION,
                canonical_json({"data": 1}),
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
        connection.execute(
            "INSERT INTO claim (id, snapshot_id, claim_type, text, typed_json, "
            "evidence_json, status, reason_code, model_id, prompt_version, "
            "fact_pack_digest, tool_registry_version, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "c1",
                SNAPSHOT,
                "fact",
                "Revenue variance was EUR 999.99.",
                canonical_json(_typed_claim(claim_id="c1", value="999.99")),
                canonical_json({"cell_ids": [CELL], "row_ids": ["a-rev"]}),
                "unsupported",
                "value_mismatch",
                None,
                None,
                "d" * 64,
                REGISTRY,
                NOW,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def test_v1_to_v2_preserves_data_and_makes_the_ledger_usable(tmp_path: Path) -> None:
    root = tmp_path / "v1"
    _write_v1_workspace(root)

    workspace = open_workspace(root)
    try:
        assert read_schema_version(workspace.connection) == CURRENT_SCHEMA_VERSION
        columns = {
            row[1] for row in workspace.connection.execute("PRAGMA table_info(claim)").fetchall()
        }
        assert {"reasons_json", "verification_version"} <= columns
        record = WorkspaceReader(workspace).claim("c1")
        assert record is not None
        assert record.status == "unsupported"
        assert record.reason_code == "value_mismatch"
        assert record.reasons_json == "[]"
        assert record.verification_version is None
        assert record.tool_registry_version == REGISTRY
        assert record.typed_json == canonical_json(_typed_claim(claim_id="c1", value="999.99"))

        ledger = ClaimLedger(workspace)
        entry = ledger.entry("c1")
        assert entry.original_verdict.status is ClaimStatus.UNSUPPORTED
        assert entry.original_verdict.reason == "value_mismatch"
        reviewed = ledger.record_review(
            "c1",
            ReviewDecision.ANNOTATE,
            "Preserved from v1",
            review_id="r1",
            reviewer="controller",
            actor="controller",
            now="2026-12-01T09:00:00Z",
        )
        assert reviewed.effective_status is ClaimStatus.HUMAN_ANNOTATED

        pack = fact_pack_from_snapshot(WorkspaceReader(workspace), SNAPSHOT)
        assert pack.is_authenticated
        assert pack.cell(CELL) is not None
        assert pack.rows_for_cell(CELL) == frozenset({"a-rev", "b-rev"})

        new_claim = FinancialClaim(
            claim_id="c2",
            claim_type=ClaimType.FACT,
            text="Revenue variance was EUR 200.00.",
            value=Decimal("200.00"),
            identity=ComparisonIdentity(
                metric_identity=METRIC,
                account_id="REV-001",
                period=PERIOD,
                currency="EUR",
                unit=Unit(UnitKind.CURRENCY),
                comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
                direction=Direction.FAVOURABLE,
            ),
            evidence=Evidence(cell_ids=(CELL,), row_ids=("a-rev",)),
        )
        stored = ledger.record_verified_run(
            [new_claim], pack, registry_version=REGISTRY, actor="verifier", now=NOW
        )
        assert stored[0].original_verdict.status is ClaimStatus.VERIFIED
    finally:
        workspace.close()


def test_migration_replay_is_safe_and_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "replay"
    _write_v1_workspace(root)

    first = open_workspace(root)
    try:
        assert read_schema_version(first.connection) == CURRENT_SCHEMA_VERSION
        count = first.connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
        assert count == (len(MIGRATIONS),)
    finally:
        first.close()

    second = open_workspace(root)
    try:
        assert read_schema_version(second.connection) == CURRENT_SCHEMA_VERSION
        count = second.connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
        assert count == (len(MIGRATIONS),)
        # Applying the shipped migrations again must verify checksums and do
        # nothing else.
        apply_migrations(second.connection, applied_at="ignored")
        assert read_schema_version(second.connection) == CURRENT_SCHEMA_VERSION
        assert WorkspaceReader(second).claim("c1") is not None
        assert second.connection.execute("SELECT COUNT(*) FROM claim").fetchone() == (1,)
    finally:
        second.close()


def test_migrated_ledger_still_refuses_updates(tmp_path: Path) -> None:
    root = tmp_path / "append"
    _write_v1_workspace(root)
    workspace = open_workspace(root)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            workspace.connection.execute("UPDATE claim SET status = 'verified' WHERE id = 'c1'")
        workspace.connection.rollback()
    finally:
        workspace.close()
