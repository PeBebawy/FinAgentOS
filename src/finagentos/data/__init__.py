"""FinAgentOS persistence layer.

The storage layer owns the SQLite schema, the migrations, the repositories
(:class:`WorkspaceReader` and :class:`WorkspaceWriter`), the versioned
snapshot store and workspace backup/restore.  It depends on
:mod:`finagentos.domain` for value types and canonical serialisation, and on
nothing else (ARCHITECTURE.md §4).
"""

from __future__ import annotations

from finagentos.data.errors import (
    AmountOverflowError,
    BackupError,
    ConstraintViolationError,
    DataError,
    DuplicateImportError,
    MutationNotAllowedError,
    PathEscapeError,
    SchemaVersionError,
    SnapshotIntegrityError,
    WorkspaceExistsError,
    WorkspaceNotFoundError,
)
from finagentos.data.reader import WorkspaceReader
from finagentos.data.schema import CURRENT_SCHEMA_VERSION, apply_migrations
from finagentos.data.workspace import (
    Workspace,
    WorkspaceConfig,
    create_workspace,
    open_workspace,
    resolve_within,
)

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "AmountOverflowError",
    "BackupError",
    "ConstraintViolationError",
    "DataError",
    "DuplicateImportError",
    "MutationNotAllowedError",
    "PathEscapeError",
    "SchemaVersionError",
    "SnapshotIntegrityError",
    "Workspace",
    "WorkspaceConfig",
    "WorkspaceExistsError",
    "WorkspaceNotFoundError",
    "WorkspaceReader",
    "apply_migrations",
    "create_workspace",
    "open_workspace",
    "resolve_within",
]
