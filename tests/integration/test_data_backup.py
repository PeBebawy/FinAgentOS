"""Backup and restore of a workspace, with path-traversal confinement."""

from __future__ import annotations

import json
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.backup import backup_workspace, restore_backup, workspace_digest
from finagentos.data.errors import BackupError, PathEscapeError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.schema import CURRENT_SCHEMA_VERSION
from finagentos.data.workspace import create_workspace, open_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period

NOW = "2026-01-01T00:00:00Z"


@pytest.fixture
def workspace(tmp_path: Path):
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at=NOW,
    )
    yield workspace
    workspace.close()


def _populate(workspace) -> None:
    writer = WorkspaceWriter(workspace)
    writer.register_period(Period(2026, 1), FiscalCalendar(1), actor="test", now=NOW)
    writer.register_account(
        Account(
            code="REV-001",
            name="Product revenue",
            account_type=AccountType.REVENUE,
        ),
        account_id="acc_rev",
        actor="test",
        now=NOW,
    )
    cells = [
        ModelCellRecord(
            snapshot_id="snap-1",
            cell_key="pnl.revenue",
            metric_identity="pnl.revenue",
            account_id="acc_rev",
            period_id="2026-01",
            currency="EUR",
            unit_kind="currency",
            unit_scale=2,
            comparison_basis="none",
            direction="n_a",
            value_text=canonical_decimal(Decimal("100.00")),
            value_minor=10000,
            formula=None,
            lineage_json=json.dumps({"row_ids": []}),
            ordinal=0,
        )
    ]
    writer.record_snapshot(
        "snap-1",
        cells,
        workspace_id="local",
        model_version="0.0.0",
        schema_versions={"data": CURRENT_SCHEMA_VERSION},
        input_digest="c" * 64,
        mapping_digest="b" * 64,
        created_at=NOW,
        actor="test",
    )


def test_backup_and_restore_round_trip(workspace, tmp_path: Path) -> None:
    _populate(workspace)
    digest_before = workspace_digest(workspace.root)
    archive = backup_workspace(workspace.root, tmp_path / "backup.zip")
    assert archive.exists()

    restored_root = restore_backup(archive, tmp_path / "restored")
    digest_after = workspace_digest(restored_root)
    assert digest_before == digest_after

    restored = open_workspace(restored_root)
    reader = WorkspaceReader(restored)
    reader.verify_snapshot("snap-1")
    assert [p.id for p in reader.periods()] == ["2026-01"]
    assert reader.cell("snap-1", "pnl.revenue") is not None
    restored.close()


def test_backup_refuses_missing_database(tmp_path: Path) -> None:
    with pytest.raises(BackupError):
        backup_workspace(tmp_path / "nothing", tmp_path / "b.zip")


def test_restore_refuses_non_empty_destination(workspace, tmp_path: Path) -> None:
    _populate(workspace)
    archive = backup_workspace(workspace.root, tmp_path / "backup.zip")
    target = tmp_path / "busy"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(BackupError):
        restore_backup(archive, target)


def test_restore_refuses_path_traversal(workspace, tmp_path: Path) -> None:
    _populate(workspace)
    archive = backup_workspace(workspace.root, tmp_path / "backup.zip")
    with zipfile.ZipFile(archive, "a") as archive_file:
        archive_file.writestr("../escape.txt", "boom")
    with pytest.raises(PathEscapeError):
        restore_backup(archive, tmp_path / "restored")


def test_restore_refuses_absolute_member(workspace, tmp_path: Path) -> None:
    _populate(workspace)
    archive = backup_workspace(workspace.root, tmp_path / "backup.zip")
    with zipfile.ZipFile(archive, "a") as archive_file:
        archive_file.writestr(str(tmp_path / "absolute.txt"), "boom")
    with pytest.raises(PathEscapeError):
        restore_backup(archive, tmp_path / "restored")


def test_restore_refuses_archive_without_database(workspace, tmp_path: Path) -> None:
    archive = tmp_path / "empty.zip"
    with zipfile.ZipFile(archive, "w") as archive_file:
        archive_file.writestr("other.txt", "not a workspace")
    with pytest.raises(BackupError):
        restore_backup(archive, tmp_path / "restored")
