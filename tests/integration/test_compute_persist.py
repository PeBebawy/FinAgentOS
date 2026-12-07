"""B8/Phase 3: compute → persist → trusted fact-pack integration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from finagentos.app.compute import compute_period, input_digest_for, suggest_snapshot_id
from finagentos.app.errors import SnapshotConflictError
from finagentos.data.errors import ConstraintViolationError, SnapshotIntegrityError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.snapshots import CELLS_FILE, LINEAGE_FILE
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.verify.fact_pack_builder import fact_pack_from_kernel, fact_pack_from_snapshot

NOW = "2026-12-01T00:00:00Z"
PERIOD = "2026-11"
CALENDAR = FiscalCalendar(start_month=1)
SELECTION = {"actual": "b-actual", "budget": "b-budget"}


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
            Account(
                "GP-001",
                "Gross profit",
                AccountType.GROSS_PROFIT,
                derived=True,
                ordinal=40,
            ),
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
    batch(
        "b-budget",
        "budget",
        "c" * 64,
        [
            ("b-rev", "acc_rev", 100_000),
            ("b-cogs", "acc_cogs", 60_000),
            ("b-opex", "acc_opex", 25_000),
        ],
    )
    batch(
        "b-budget-alt",
        "budget",
        "d" * 64,
        [
            ("c-rev", "acc_rev", 90_000),
            ("c-cogs", "acc_cogs", 55_000),
            ("c-opex", "acc_opex", 24_000),
        ],
    )
    writer.add_driver_assumption(
        assumption_id="d-actual",
        account_id="acc_cogs",
        period_scope=PERIOD,
        driver_key="actual",
        quantity_text="1000",
        rate_minor=50,
        unit="units",
        effective_from="2026-11-01",
        actor="test",
        now=NOW,
    )
    writer.add_driver_assumption(
        assumption_id="d-budget",
        account_id="acc_cogs",
        period_scope=PERIOD,
        driver_key="budget",
        quantity_text="1200",
        rate_minor=50,
        unit="units",
        effective_from="2026-11-01",
        actor="test",
        now=NOW,
    )


@pytest.fixture
def workspace(tmp_path: Path):
    ws = create_workspace(
        tmp_path / "ws",
        name="Compute Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.6.0",
        applied_at=NOW,
    )
    _seed(WorkspaceWriter(ws))
    yield ws
    ws.close()


def _compute(
    workspace,
    *,
    snapshot_id: str | None = None,
    dataset_batches: dict[str, str] | None = None,
):
    return compute_period(
        workspace,
        period=PERIOD,
        dataset_batches=dataset_batches or SELECTION,
        actor="test",
        now=NOW,
        snapshot_id=snapshot_id,
    )


def test_snapshot_is_deterministic_and_idempotent(workspace) -> None:
    first = _compute(workspace)
    second = _compute(workspace)
    reader = WorkspaceReader(workspace)
    assert first.created is True
    assert second.created is False
    assert first.snapshot_id == second.snapshot_id
    assert first.storage_digest == second.storage_digest
    assert first.kernel_digest == second.kernel_digest
    assert first.input_digest == input_digest_for(reader, period=PERIOD, dataset_batches=SELECTION)
    assert first.snapshot_id == suggest_snapshot_id(PERIOD, first.input_digest)
    assert reader.snapshot(first.snapshot_id) is not None
    assert len(reader.cells(first.snapshot_id)) == len(first.cells)
    assert first.cells  # P&L, variance, margins, contributions and decomposition


def test_persisted_and_kernel_fact_packs_agree_on_values_and_lineage(workspace) -> None:
    computed = _compute(workspace)
    kernel = fact_pack_from_kernel(
        computed.snapshot, period=PERIOD, snapshot_id=computed.snapshot_id
    )
    persisted = fact_pack_from_snapshot(WorkspaceReader(workspace), computed.snapshot_id)
    assert {cell.cell_key for cell in kernel.cells} == {cell.cell_key for cell in persisted.cells}
    for key in sorted({cell.cell_key for cell in kernel.cells}):
        left = kernel.cell(key)
        right = persisted.cell(key)
        assert left is not None and right is not None
        assert right.value == left.value
        assert right.metric_identity == left.metric_identity
        assert right.account_id == left.account_id
        assert right.period == left.period
        assert right.currency == left.currency
        assert right.unit == left.unit
        assert right.comparison_basis == left.comparison_basis
        assert right.direction == left.direction
        assert right.evidence_row_ids == left.evidence_row_ids
        assert right.lineage_batch_ids == left.lineage_batch_ids
        assert right.lineage_source_sha256s == left.lineage_source_sha256s


def test_duplicate_id_with_different_content_is_refused(workspace) -> None:
    first = _compute(workspace, snapshot_id="fixed-id")
    assert first.created is True
    with pytest.raises(SnapshotConflictError):
        _compute(
            workspace,
            snapshot_id="fixed-id",
            dataset_batches={"actual": "b-actual", "budget": "b-budget-alt"},
        )


def test_tampered_cell_file_fails_authentication(workspace) -> None:
    computed = _compute(workspace)
    path = workspace.snapshots_dir / computed.snapshot_id / CELLS_FILE
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["value_text"] = "999999.00"
    path.write_text("\n".join([json.dumps(record), *lines[1:]]) + "\n", encoding="utf-8")
    with pytest.raises(SnapshotIntegrityError):
        WorkspaceReader(workspace).verify_snapshot(computed.snapshot_id)
    with pytest.raises(Exception, match="failed authentication"):
        fact_pack_from_snapshot(WorkspaceReader(workspace), computed.snapshot_id)


def test_missing_lineage_artifact_is_detected(workspace) -> None:
    computed = _compute(workspace)
    directory = workspace.snapshots_dir / computed.snapshot_id
    (directory / LINEAGE_FILE).unlink()
    with pytest.raises(SnapshotIntegrityError, match="incomplete"):
        WorkspaceReader(workspace).verify_snapshot(computed.snapshot_id)


def test_tampered_database_cell_fails_authentication(workspace) -> None:
    computed = _compute(workspace)
    workspace.connection.execute(
        "UPDATE model_cell SET value_text = '999999.00' WHERE snapshot_id = ? AND cell_key = ?",
        (computed.snapshot_id, computed.cells[0].cell_key),
    )
    workspace.connection.commit()
    with pytest.raises(SnapshotIntegrityError, match="do not match"):
        WorkspaceReader(workspace).verify_snapshot(computed.snapshot_id)


def test_failure_before_file_creation_rolls_back_and_leaves_no_directory(
    workspace, monkeypatch
) -> None:
    def explode(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("finagentos.data.writer.write_snapshot_files", explode)
    with pytest.raises(OSError):
        _compute(workspace, snapshot_id="failed-early")
    assert WorkspaceReader(workspace).snapshot("failed-early") is None
    assert not (workspace.snapshots_dir / "failed-early").exists()


def test_failure_after_partial_file_write_removes_the_directory(workspace, monkeypatch) -> None:
    def write_then_fail(snapshots_dir, cells, manifest):
        directory = snapshots_dir / manifest["id"]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "manifest.json").write_text("{", encoding="utf-8")
        raise OSError("interrupted after file creation")

    monkeypatch.setattr("finagentos.data.writer.write_snapshot_files", write_then_fail)
    with pytest.raises(OSError):
        _compute(workspace, snapshot_id="failed-partial")
    assert WorkspaceReader(workspace).snapshot("failed-partial") is None
    assert not (workspace.snapshots_dir / "failed-partial").exists()


def test_duplicate_primary_key_rolls_back_rows(workspace) -> None:
    computed = _compute(workspace, snapshot_id="stable")
    reader = WorkspaceReader(workspace)
    count = len(reader.cells("stable"))
    writer = WorkspaceWriter(workspace)
    with pytest.raises(ConstraintViolationError):
        writer.record_snapshot(
            "stable",
            list(computed.cells),
            workspace_id="local",
            model_version="0.6.0",
            schema_versions={"data": 2},
            input_digest=computed.input_digest,
            mapping_digest="b" * 64,
            created_at=NOW,
            actor="test",
        )
    # The original snapshot is untouched and no second, competing set was added.
    assert len(reader.cells("stable")) == count
    assert reader.snapshot("stable") is not None
    stored = reader.snapshot("stable")
    assert stored is not None
    assert computed.storage_digest == stored.state_digest
