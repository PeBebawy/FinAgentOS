"""Workspace directories, configuration and connections.

A workspace is one directory holding one SQLite file, one snapshot store and
its logs.  Every write path in the product is confined to the workspace (or
an explicitly authorised export directory), so :func:`resolve_within` is the
single gate every path must pass through.

The connection is configured the way ARCHITECTURE.md §3 requires: WAL mode,
``foreign_keys=ON`` and a busy timeout, with writes serialised per workspace.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from pathlib import Path
from typing import Final

from finagentos.data.errors import (
    PathEscapeError,
    SchemaVersionError,
    WorkspaceExistsError,
    WorkspaceNotFoundError,
)
from finagentos.data.schema import (
    CURRENT_SCHEMA_VERSION,
    apply_migrations,
    assert_no_real_columns,
    read_schema_version,
)
from finagentos.domain.currency import Currency
from finagentos.domain.errors import InvalidCurrencyError

__all__ = [
    "DATABASE_NAME",
    "LOGS_DIRNAME",
    "SNAPSHOTS_DIRNAME",
    "Workspace",
    "WorkspaceConfig",
    "configure_connection",
    "create_workspace",
    "open_read_only_workspace",
    "open_workspace",
    "resolve_within",
]

DATABASE_NAME: Final = "workspace.db"
SNAPSHOTS_DIRNAME: Final = "snapshots"
LOGS_DIRNAME: Final = "logs"
BUSY_TIMEOUT_MS: Final = 30_000


@dataclasses.dataclass(frozen=True)
class WorkspaceConfig:
    """The configuration row of a workspace, read back as a value object."""

    name: str
    currency: Currency
    fiscal_year_start_month: int
    model_version: str
    created_at: str


def configure_connection(connection: sqlite3.Connection) -> None:
    """Apply the connection settings every workspace connection needs.

    ``isolation_level = None`` disables the driver's implicit transactions so
    transaction boundaries are explicit: each writer operation that spans
    several statements wraps itself in :meth:`WorkspaceWriter.transaction`.
    """
    connection.isolation_level = None
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")


def resolve_within(root: Path, relative: Path | str) -> Path:
    """Resolve ``relative`` under ``root`` and refuse any escape from it.

    Raises:
        PathEscapeError: the resolved path is outside ``root`` — through
            ``..``, a symlink, an absolute path on another drive or an
            absolute path that does not live under the root.
    """
    if isinstance(relative, str):
        relative = Path(relative)
    candidate = (root / relative).resolve()
    root_resolved = root.resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise PathEscapeError(f"path {relative!s} resolves outside the workspace root {root}")
    return candidate


def _database_path(root: Path) -> Path:
    return resolve_within(root, DATABASE_NAME)


def create_workspace(
    root: Path,
    *,
    name: str,
    currency: Currency,
    fiscal_year_start_month: int,
    model_version: str,
    applied_at: str,
) -> Workspace:
    """Create a workspace directory with its database and configuration.

    Raises:
        WorkspaceExistsError: the directory already holds a database.
    """
    if _database_path(root).exists():
        raise WorkspaceExistsError(f"{root} already holds a workspace database")
    root.mkdir(parents=True, exist_ok=False)
    (root / SNAPSHOTS_DIRNAME).mkdir()
    (root / LOGS_DIRNAME).mkdir()

    connection = sqlite3.connect(_database_path(root))
    try:
        configure_connection(connection)
        apply_migrations(connection, applied_at=applied_at)
        assert_no_real_columns(connection)
        connection.execute(
            "INSERT INTO workspace (name, currency, currency_exponent, "
            "fiscal_year_start_month, model_version, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                name,
                currency.code,
                currency.exponent,
                fiscal_year_start_month,
                model_version,
                applied_at,
            ),
        )
        connection.commit()
    except Exception:
        connection.close()
        raise
    return Workspace(
        root=root,
        connection=connection,
        config=WorkspaceConfig(
            name=name,
            currency=currency,
            fiscal_year_start_month=fiscal_year_start_month,
            model_version=model_version,
            created_at=applied_at,
        ),
    )


def open_workspace(root: Path) -> Workspace:
    """Open an existing workspace, verifying its schema version.

    Raises:
        WorkspaceNotFoundError: the directory holds no database.
        SchemaVersionError: the schema is newer than the code or has drifted.
    """
    database = _database_path(root)
    if not database.exists():
        raise WorkspaceNotFoundError(f"{root} holds no workspace database")
    connection = sqlite3.connect(database)
    configure_connection(connection)
    try:
        apply_migrations(connection, applied_at="")
        assert_no_real_columns(connection)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            connection.close()
            raise AssertionError("foreign-key violations detected on open")
        row = connection.execute(
            "SELECT name, currency, currency_exponent, fiscal_year_start_month, "
            "model_version, created_at FROM workspace"
        ).fetchone()
    except Exception:
        connection.close()
        raise
    if row is None:
        connection.close()
        raise WorkspaceNotFoundError(f"{root} holds a database without configuration")
    try:
        currency = Currency.of(row[1])
    except InvalidCurrencyError as error:
        connection.close()
        raise WorkspaceNotFoundError(f"{root}: {error}") from error
    return Workspace(
        root=root,
        connection=connection,
        config=WorkspaceConfig(
            name=row[0],
            currency=currency,
            fiscal_year_start_month=row[3],
            model_version=row[4],
            created_at=row[5],
        ),
    )


def open_read_only_workspace(root: Path) -> Workspace:
    """Open an existing workspace through a genuinely read-only connection.

    SQLite is opened with ``mode=ro`` at the URI level *and*
    ``PRAGMA query_only = ON``, so ``INSERT``, ``UPDATE``, ``DELETE``, DDL and
    any other mutation are refused by the database engine itself rather than
    by application-level discipline or import hygiene.  The workspace is also
    marked ``read_only`` so :class:`~finagentos.data.writer.WorkspaceWriter`
    refuses to bind to it.

    This is a capability boundary for the future agent query surface.  It is
    *not* a complete security sandbox: it does not constrain the Python
    process, filesystem access outside the workspace, or code that opens
    another connection.  Read queries and snapshot digest verification remain
    available.

    The connection never migrates.  A workspace at an older schema version is
    refused with :class:`~finagentos.data.errors.SchemaVersionError`; the
    owner must open it read-write once first.

    Raises:
        WorkspaceNotFoundError: the directory holds no database.
        SchemaVersionError: the workspace schema is not current.
    """
    database = _database_path(root)
    if not database.exists():
        raise WorkspaceNotFoundError(f"{root} holds no workspace database")
    uri = f"{database.resolve().as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        version = read_schema_version(connection)
        if version != CURRENT_SCHEMA_VERSION:
            raise SchemaVersionError(
                f"workspace schema version {version} is not current "
                f"({CURRENT_SCHEMA_VERSION}); open it read-write once to migrate "
                "before using the read-only interface"
            )
        assert_no_real_columns(connection)
        row = connection.execute(
            "SELECT name, currency, currency_exponent, fiscal_year_start_month, "
            "model_version, created_at FROM workspace"
        ).fetchone()
    except Exception:
        connection.close()
        raise
    if row is None:
        connection.close()
        raise WorkspaceNotFoundError(f"{root} holds a database without configuration")
    try:
        currency = Currency.of(row[1])
    except InvalidCurrencyError as error:
        connection.close()
        raise WorkspaceNotFoundError(f"{root}: {error}") from error
    return Workspace(
        root=root,
        connection=connection,
        config=WorkspaceConfig(
            name=row[0],
            currency=currency,
            fiscal_year_start_month=row[3],
            model_version=row[4],
            created_at=row[5],
        ),
        read_only=True,
    )


@dataclasses.dataclass
class Workspace:
    """An open workspace: its directory, connection and configuration."""

    root: Path
    connection: sqlite3.Connection
    config: WorkspaceConfig
    #: True when the connection was opened with SQLite ``mode=ro``.  The
    #: writer refuses such a workspace; read queries are unaffected.
    read_only: bool = False

    def close(self) -> None:
        """Close the underlying connection."""
        self.connection.close()

    def __enter__(self) -> Workspace:
        """Return the workspace for use as a context manager."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """Close the underlying connection."""
        self.close()

    # -- path handling ---------------------------------------------------

    def resolve(self, relative: Path | str) -> Path:
        """Resolve a path inside this workspace, refusing escapes."""
        return resolve_within(self.root, relative)

    @property
    def snapshots_dir(self) -> Path:
        """The directory holding versioned snapshot stores."""
        return resolve_within(self.root, SNAPSHOTS_DIRNAME)

    @property
    def logs_dir(self) -> Path:
        """The directory holding structured logs (excluded from digests)."""
        return resolve_within(self.root, LOGS_DIRNAME)
