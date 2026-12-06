"""Unit tests for the schema, migrations and workspace configuration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from finagentos.data.errors import (
    PathEscapeError,
    SchemaVersionError,
    WorkspaceExistsError,
    WorkspaceNotFoundError,
)
from finagentos.data.reader import WorkspaceReader
from finagentos.data.schema import (
    CURRENT_SCHEMA_VERSION,
    assert_no_real_columns,
    read_schema_version,
)
from finagentos.data.workspace import create_workspace, open_workspace, resolve_within
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period


@pytest.fixture
def eur() -> Currency:
    return Currency.of("EUR")


def test_ac_1_4_fresh_database_reports_version_zero(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "fresh.db")
    assert read_schema_version(connection) == 0


def test_ac_1_4_migrations_reach_the_current_version(tmp_path: Path) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    assert read_schema_version(workspace.connection) == CURRENT_SCHEMA_VERSION


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    from finagentos.data.schema import apply_migrations

    apply_migrations(workspace.connection, applied_at="2026-01-02T00:00:00Z")
    assert read_schema_version(workspace.connection) == CURRENT_SCHEMA_VERSION
    rows = workspace.connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
    assert rows == (CURRENT_SCHEMA_VERSION,)


def test_no_real_column_exists(tmp_path: Path) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    assert_no_real_columns(workspace.connection)

    workspace.connection.execute("CREATE TABLE rogue (value REAL)")
    with pytest.raises(SchemaVersionError):
        assert_no_real_columns(workspace.connection)


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    workspace.connection.execute(
        "INSERT INTO schema_migrations (version, applied_at, checksum) VALUES (?, ?, ?)",
        (999, "2026-01-01T00:00:00Z", "x"),
    )
    workspace.connection.commit()
    with pytest.raises(SchemaVersionError):
        open_workspace(tmp_path / "ws")


def test_checksum_drift_is_refused(tmp_path: Path) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    workspace.connection.execute("UPDATE schema_migrations SET checksum = 'tampered'")
    workspace.connection.commit()
    with pytest.raises(SchemaVersionError):
        open_workspace(tmp_path / "ws")


def test_workspace_round_trip(tmp_path: Path, eur: Currency) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo Co",
        currency=eur,
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    workspace.close()

    reopened = open_workspace(tmp_path / "ws")
    assert reopened.config.name == "Demo Co"
    assert reopened.config.currency == eur
    assert reopened.config.fiscal_year_start_month == 1
    reopened.close()


def test_create_refuses_existing_workspace(tmp_path: Path, eur: Currency) -> None:
    create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=eur,
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    ).close()
    with pytest.raises(WorkspaceExistsError):
        create_workspace(
            tmp_path / "ws",
            name="Demo",
            currency=eur,
            fiscal_year_start_month=1,
            model_version="0.0.0",
            applied_at="2026-01-01T00:00:00Z",
        )


def test_open_refuses_missing_workspace(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceNotFoundError):
        open_workspace(tmp_path / "empty")


def test_path_confinement(tmp_path: Path) -> None:
    assert resolve_within(tmp_path, "snapshots/x.json").exists is not None
    assert resolve_within(tmp_path, "snapshots/x.json") == (tmp_path / "snapshots/x.json").resolve()
    with pytest.raises(PathEscapeError):
        resolve_within(tmp_path, "../outside.txt")
    with pytest.raises(PathEscapeError):
        resolve_within(tmp_path, str(tmp_path.parent / "elsewhere.db"))


def test_period_registration(tmp_path: Path, eur: Currency) -> None:
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo",
        currency=eur,
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at="2026-01-01T00:00:00Z",
    )
    calendar = FiscalCalendar(start_month=1)
    writer = WorkspaceWriter(workspace)
    writer.register_period(Period(2026, 1), calendar, actor="test", now="2026-01-01T00:00:00Z")
    writer.register_period(Period(2026, 12), calendar, actor="test", now="2026-01-01T00:00:00Z")
    reader = WorkspaceReader(workspace)
    periods = reader.periods()
    assert [p.id for p in periods] == ["2026-01", "2026-12"]
    assert periods[0].fiscal_year_label == "FY2026"
    assert periods[0].is_closed is False
    workspace.close()
