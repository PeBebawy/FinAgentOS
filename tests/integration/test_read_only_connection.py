"""Phase 3: the reader can bind to a genuinely read-only SQLite connection.

SQLite is opened with ``mode=ro`` and ``PRAGMA query_only = ON``.  Every
attempted mutation — INSERT, UPDATE, DELETE and schema change — must be
refused by the engine, while legitimate financial queries and snapshot
digest verification keep working.  ``WorkspaceWriter`` must also refuse the
read-only handle.  This is a capability boundary, not a claim of a complete
security sandbox.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_read_only_workspace, open_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.demo import run_demo
from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("read-only") / "demo"
    return run_demo(root)


def test_read_only_reader_serves_financial_evidence(demo) -> None:
    with WorkspaceReader.open_read_only(demo.workspace_root) as reader:
        assert reader.workspace_config().currency.code == "EUR"
        accounts = reader.accounts()
        assert any(account.code == "REV-SUB" for account in accounts)
        header = reader.snapshot(demo.snapshot_id)
        assert header is not None and header.state_digest == demo.state_digest
        reader.verify_snapshot(demo.snapshot_id)
        cells = reader.cells(demo.snapshot_id)
        assert len(cells) == demo.cell_count

        pack = fact_pack_from_snapshot(reader, demo.snapshot_id)
        assert pack.is_authenticated
        assert len(pack.cells) > 0
        assert any(cell.value_reason == "zero_budget" for cell in pack.cells if not cell.has_value)


def test_engine_refuses_every_mutation(demo) -> None:
    workspace = open_read_only_workspace(demo.workspace_root)
    try:
        assert workspace.read_only is True
        assert workspace.connection.execute("PRAGMA query_only").fetchone() == (1,)
        before = workspace.connection.execute("SELECT COUNT(*) FROM model_cell").fetchone()

        attempts = (
            "INSERT INTO workspace (name, currency, currency_exponent, "
            "fiscal_year_start_month, model_version, created_at) VALUES "
            "('x', 'EUR', 2, 1, 'x', 'x')",
            "UPDATE model_cell SET value_text = '0.00'",
            "DELETE FROM model_cell",
            "CREATE TABLE injected (id TEXT)",
            "DROP TABLE model_cell",
            "ALTER TABLE model_cell ADD COLUMN injected TEXT",
        )
        for statement in attempts:
            with pytest.raises(sqlite3.OperationalError):
                workspace.connection.execute(statement)
            workspace.connection.rollback()

        after = workspace.connection.execute("SELECT COUNT(*) FROM model_cell").fetchone()
        assert after == before
        assert (
            workspace.connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'injected'"
            ).fetchone()
            is None
        )
    finally:
        workspace.close()


def test_writer_refuses_the_read_only_handle(demo) -> None:
    workspace = open_read_only_workspace(demo.workspace_root)
    try:
        with pytest.raises(ValueError, match="read-only workspace cannot be written"):
            WorkspaceWriter(workspace)
    finally:
        workspace.close()


def test_reader_exposes_no_arbitrary_sql_surface() -> None:
    for name in ("execute", "executemany", "executescript", "query", "raw_sql"):
        assert not hasattr(WorkspaceReader, name), name


def test_read_only_open_refuses_a_snapshot_before_migration(demo, tmp_path: Path) -> None:
    # Simulate a workspace whose recorded schema is older than the code by
    # rewriting the migration record on a copy.
    import shutil

    copy_root = tmp_path / "old"
    shutil.copytree(demo.workspace_root, copy_root)
    workspace = open_workspace(copy_root)
    workspace.connection.execute("DELETE FROM schema_migrations WHERE version = 3")
    workspace.connection.commit()
    workspace.close()
    from finagentos.data.errors import SchemaVersionError

    with pytest.raises(SchemaVersionError, match="not current"):
        open_read_only_workspace(copy_root)
