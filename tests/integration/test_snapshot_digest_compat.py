"""Phase 1 trust boundary: digest-format compatibility is version-gated.

Schema v3 added the ``value_reason`` column.  An untouched pre-v3 snapshot
must keep recomputing to ``match``; a v3 snapshot must never be allowed to
fall back to the legacy (reason-free) digest view, because that would let a
modified unavailable-value reason pass as genuine financial state.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from finagentos.app.compute import compute_period
from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.data.errors import SnapshotIntegrityError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.schema import CURRENT_SCHEMA_VERSION
from finagentos.data.snapshots import (
    CELLS_FILE,
    digest_matches_stored,
    recorded_data_schema_version,
    state_digest,
    verify_snapshot_files,
)
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period

NOW = "2026-12-01T00:00:00Z"
PERIOD = "2026-11"
CALENDAR = FiscalCalendar(start_month=1)
SELECTION = {"actual": "b-actual", "budget": "b-budget"}
REVENUE_PCT = "2026-11:leaf:REV-001:pct"


def _seed(writer: WorkspaceWriter) -> None:
    writer.register_period(Period(2026, 11), CALENDAR, actor="test", now=NOW)
    for account, account_id in (
        (Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10), "acc_rev"),
        (Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20), "acc_cogs"),
        (
            Account(
                "OPX-001",
                "People",
                AccountType.OPEX,
                category=AccountCategory.PEOPLE,
                ordinal=30,
            ),
            "acc_opex",
        ),
        (
            Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, derived=True, ordinal=40),
            "acc_gp",
        ),
    ):
        writer.register_account(account, account_id=account_id, actor="test", now=NOW)

    def batch(batch_id: str, kind: str, sha: str, rows: list[tuple[str, str, int]]) -> None:
        writer.create_import_batch(
            batch_id=batch_id,
            kind=kind,
            source_path=f"{batch_id}.csv",
            source_sha256=sha,
            format_name="csv",
            mapping_version="1.0.0",
            mapping_digest="b" * 64,
            row_count=len(rows),
            actor="test",
            now=NOW,
        )
        writer.append_import_rows(
            [
                (row_id, account_id, PERIOD, "EUR", amount, "{}", "{}", "accepted", [])
                for row_id, account_id, amount in rows
            ],
            batch_id=batch_id,
            source_sha256=sha,
            actor="test",
            now=NOW,
        )

    batch(
        "b-actual",
        "actual",
        "a" * 64,
        [
            ("a-rev", "acc_rev", 120_000),
            ("a-cogs", "acc_cogs", 50_000),
            ("a-opex", "acc_opex", 20_000),
        ],
    )
    batch("b-budget", "budget", "c" * 64, [("b-rev", "acc_rev", 0), ("b-cogs", "acc_cogs", 60_000)])


@pytest.fixture
def workspace(tmp_path: Path):
    ws = create_workspace(
        tmp_path / "ws",
        name="Compat Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.6.0",
        applied_at=NOW,
    )
    _seed(WorkspaceWriter(ws))
    try:
        yield ws
    finally:
        ws.close()


def _compute(workspace):
    return compute_period(
        workspace,
        period=PERIOD,
        dataset_batches=SELECTION,
        actor="test",
        now=NOW,
    )


def _legacy_digest(cells) -> str:
    return state_digest(cells, include_value_reasons=False)


def _tamper_reason(workspace, snapshot_id: str, reason: str) -> None:
    connection = sqlite3.connect(workspace.root / "workspace.db")
    try:
        connection.execute(
            "UPDATE model_cell SET value_reason = ? WHERE snapshot_id = ? AND cell_key = ?",
            (reason, snapshot_id, REVENUE_PCT),
        )
        connection.commit()
    finally:
        connection.close()


def test_recorded_version_is_read_from_recorded_metadata() -> None:
    assert recorded_data_schema_version(json.dumps({"data": 3, "model": 1})) == 3
    assert recorded_data_schema_version(json.dumps({"data": 2, "model": 1})) == 2
    # Unreadable metadata fails closed (treated as current, strict digest).
    assert recorded_data_schema_version("not json") >= 3
    assert recorded_data_schema_version(json.dumps(["data", 2])) >= 3


def test_v3_snapshot_recompute_still_matches(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    header = reader.snapshot(computed.snapshot_id)
    assert header is not None
    assert recorded_data_schema_version(header.schema_versions_json) == CURRENT_SCHEMA_VERSION

    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.MATCH
    assert result.recomputed_digest == result.stored_digest


def test_modified_v3_reason_cannot_hide_behind_a_legacy_digest(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    cells = reader.cells(computed.snapshot_id)
    tampered = [
        cell if cell.cell_key != REVENUE_PCT else _with_reason(cell, "missing_budget")
        for cell in cells
    ]
    # The attacker recomputes a legacy-format digest over the modified state.
    forged_legacy = _legacy_digest(tampered)
    assert forged_legacy != computed.storage_digest

    # A v3 snapshot is checked strictly: the legacy view is not accepted.
    assert digest_matches_stored(tampered, forged_legacy, recorded_schema_version=3) is None
    # The same bytes remain a legitimate match for a genuinely pre-v3 record.
    assert (
        digest_matches_stored(tampered, forged_legacy, recorded_schema_version=2) == forged_legacy
    )


def test_tampered_v3_reason_is_detected_end_to_end(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    _tamper_reason(workspace, computed.snapshot_id, "missing_budget")

    with pytest.raises(SnapshotIntegrityError):
        reader.verify_snapshot(computed.snapshot_id)

    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status in {
        RecomputeStatus.MODIFIED_PERSISTED_RESULTS,
        RecomputeStatus.INVALID_SNAPSHOT_ARTIFACT,
    }
    assert result.status is not RecomputeStatus.MATCH


def test_tampered_v3_snapshot_file_fails_strict_verification(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    header = reader.snapshot(computed.snapshot_id)
    assert header is not None
    cells_path = workspace.snapshots_dir / computed.snapshot_id / CELLS_FILE
    lines = cells_path.read_text(encoding="utf-8").splitlines()
    patched: list[str] = []
    for line in lines:
        payload = json.loads(line)
        if payload["cell_key"] == REVENUE_PCT:
            payload["value_reason"] = "missing_budget"
            line = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        patched.append(line)
    cells_path.write_text("\n".join(patched) + "\n", encoding="utf-8")

    with pytest.raises(SnapshotIntegrityError):
        verify_snapshot_files(workspace.snapshots_dir, computed.snapshot_id, header.state_digest)


def test_recompute_reports_a_downgraded_digest_as_not_a_match(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    header = reader.snapshot(computed.snapshot_id)
    assert header is not None
    cells = reader.cells(computed.snapshot_id)
    forged = _legacy_digest(cells)

    # Simulate a downgrade attempt: the header digest is replaced with the
    # legacy view.  Verification must not consider the snapshot genuine.
    connection = sqlite3.connect(workspace.root / "workspace.db")
    try:
        connection.execute(
            "UPDATE model_snapshot SET state_digest = ? WHERE id = ?",
            (forged, computed.snapshot_id),
        )
        connection.commit()
    finally:
        connection.close()

    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is not RecomputeStatus.MATCH


def test_legacy_snapshot_signature_is_still_accepted(workspace) -> None:
    """A genuine pre-v3 snapshot (recorded data version 2) keeps its digest."""
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    cells = reader.cells(computed.snapshot_id)
    legacy = _legacy_digest(cells)
    assert digest_matches_stored(cells, legacy, recorded_schema_version=2) == legacy


def _with_reason(cell: ModelCellRecord, reason: str | None) -> ModelCellRecord:
    return ModelCellRecord(
        snapshot_id=cell.snapshot_id,
        cell_key=cell.cell_key,
        metric_identity=cell.metric_identity,
        account_id=cell.account_id,
        period_id=cell.period_id,
        currency=cell.currency,
        unit_kind=cell.unit_kind,
        unit_scale=cell.unit_scale,
        comparison_basis=cell.comparison_basis,
        direction=cell.direction,
        value_text=cell.value_text,
        value_minor=cell.value_minor,
        formula=cell.formula,
        lineage_json=cell.lineage_json,
        ordinal=cell.ordinal,
        value_reason=reason,
    )
