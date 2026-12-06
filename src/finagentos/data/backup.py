"""Workspace backup and restoration.

A backup is a ZIP archive of the workspace database (checkpointed) and the
snapshot store.  Restoration rebuilds a workspace directory from the archive
and verifies snapshot integrity and foreign keys before the workspace is
handed back.  Archive members are confined: a member path that escapes the
restore root — through ``..``, an absolute path or a drive letter — is refused
rather than followed (PRD §9.3 path traversal).
"""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path

from finagentos.data.errors import BackupError, PathEscapeError
from finagentos.data.workspace import (
    DATABASE_NAME,
    LOGS_DIRNAME,
    SNAPSHOTS_DIRNAME,
    open_workspace,
)
from finagentos.domain.serialization import canonical_json, sha256_hexdigest

__all__ = ["backup_workspace", "restore_backup", "workspace_digest"]


def _safe_member(name: str) -> Path:
    """Return the relative path of an archive member, refusing any escape."""
    member = Path(name)
    if member.is_absolute() or member.drive or member.root:
        raise PathEscapeError(f"archive member {name!r} is an absolute path")
    if any(part == ".." for part in member.parts):
        raise PathEscapeError(f"archive member {name!r} escapes the restore root")
    return member


def workspace_digest(root: Path) -> str:
    """Return a content digest of the durable workspace state.

    The digest is *logical*: every table is dumped row by row in canonical
    order and serialised with the domain's canonical JSON, so the digest is
    independent of SQLite page layout, WAL state or vacuum history.  Logs are
    excluded (they are not part of any deterministic artefact,
    ARCHITECTURE.md §12).
    """
    workspace = open_workspace(root)
    try:
        tables = [
            row[0]
            for row in workspace.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        parts: list[str] = []
        for table in tables:
            if table in {"schema_migrations", "workspace"}:
                continue
            columns = [
                col[1] for col in workspace.connection.execute(f'PRAGMA table_info("{table}")')
            ]
            rows = workspace.connection.execute(f'SELECT * FROM "{table}"').fetchall()
            payload = [canonical_json(dict(zip(columns, row, strict=True))) for row in rows]
            parts.append(f"{table}:" + canonical_json(payload))
        return sha256_hexdigest("\n".join(parts).encode("utf-8"))
    finally:
        workspace.close()


def backup_workspace(root: Path, destination: Path) -> Path:
    """Write a ZIP backup of the workspace and return its path.

    The database is checkpointed into the archive via SQLite's backup API so
    the copy is transactionally consistent even while connections are open.

    Raises:
        BackupError: the workspace database is missing or the archive
            cannot be written.
    """
    database = root / DATABASE_NAME
    if not database.exists():
        raise BackupError(f"{root} holds no workspace database to back up")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.with_name(destination.name + ".db")
    try:
        source = sqlite3.connect(database)
        try:
            target = sqlite3.connect(staging)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(staging, arcname=DATABASE_NAME)
            snapshots = root / SNAPSHOTS_DIRNAME
            if snapshots.exists():
                for path in sorted(snapshots.rglob("*")):
                    if path.is_file():
                        relative = path.relative_to(root).as_posix()
                        archive.write(path, arcname=relative)
    except (OSError, sqlite3.Error, zipfile.BadZipFile) as error:
        raise BackupError(f"backup failed: {error}") from error
    finally:
        staging.unlink(missing_ok=True)
    return destination


def restore_backup(archive_path: Path, destination_root: Path) -> Path:
    """Restore a workspace backup into a new directory and verify it.

    The restored workspace is opened, its foreign keys and every snapshot
    digest are verified, and its root is returned.

    Raises:
        BackupError: the archive is not a valid workspace backup, or
            verification fails after restore.
        PathEscapeError: an archive member would escape the destination.
    """
    if destination_root.exists() and any(destination_root.iterdir()):
        raise BackupError(f"{destination_root} is not empty")
    destination_root.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            if DATABASE_NAME not in archive.namelist():
                raise BackupError(f"{archive_path} holds no workspace database")
            for name in archive.namelist():
                member = _safe_member(name)
                if member.parts and member.parts[0] == LOGS_DIRNAME:
                    continue
                target = destination_root / member
                if name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as source:
                    target.write_bytes(source.read())
    except (OSError, zipfile.BadZipFile) as error:
        raise BackupError(f"restore failed: {error}") from error

    workspace = open_workspace(destination_root)
    try:
        violations = workspace.connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise BackupError(f"restored workspace holds {len(violations)} foreign-key violations")
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        for header in reader.snapshots():
            reader.verify_snapshot(header.id)
    finally:
        workspace.close()
    return destination_root
