"""Local security primitives: workspace isolation, tokens and operation guards.

The browser is untrusted.  A workspace is addressed by an opaque identifier
that the server maps to a directory under one configured root; a request may
never supply a filesystem path.  State-changing requests need both a
per-process token header and an authorised ``Origin`` (or a same-origin host),
so an unrelated web page cannot drive the local API.
"""

from __future__ import annotations

import contextlib
import re
import secrets
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from finagentos.api.config import ApiConfig
from finagentos.api.errors import ConflictError, ForbiddenError, NotFoundError, PayloadTooLargeError
from finagentos.app.chart import ChartDefinition, register_chart
from finagentos.data.workspace import Workspace, create_workspace, open_workspace, resolve_within

__all__ = [
    "OperationGuard",
    "WorkspaceRegistry",
    "check_csrf",
    "safe_upload_name",
]

_WORKSPACE_ID: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_UNSAFE_FILENAME: Final[re.Pattern[str]] = re.compile(r"[^A-Za-z0-9._ -]")
_RESERVED_NAMES: Final[frozenset[str]] = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{index}" for index in range(1, 10)}
    | {f"lpt{index}" for index in range(1, 10)}
)
_ALLOWED_UPLOAD_SUFFIXES: Final[frozenset[str]] = frozenset({".csv", ".xlsx"})
_MAX_FILENAME: Final[int] = 120


def safe_upload_name(filename: str) -> str:
    """Return a safe local filename for an uploaded CSV/XLSX source.

    Raises:
        ForbiddenError: the name is empty, carries a path separator, a
            reserved device name, an unsupported extension or a control
            character.
    """
    raw = filename.strip().replace("\\", "/").rsplit("/", 1)[-1]
    if not raw or raw in {".", ".."}:
        raise ForbiddenError("the upload must have a filename", code="E_UNSAFE_FILENAME")
    if any(ord(character) < 32 for character in raw):
        raise ForbiddenError("the filename contains control characters", code="E_UNSAFE_FILENAME")
    stem, separator, suffix = raw.rpartition(".")
    del stem
    if not separator or f".{suffix.lower()}" not in _ALLOWED_UPLOAD_SUFFIXES:
        raise ForbiddenError(
            "only .csv and .xlsx sources are accepted", code="E_UNSUPPORTED_UPLOAD"
        )
    cleaned = _UNSAFE_FILENAME.sub("_", raw).lstrip(" .")
    cleaned = cleaned[:_MAX_FILENAME]
    if not cleaned or cleaned.rsplit(".", 1)[0].lower() in _RESERVED_NAMES:
        raise ForbiddenError("the filename is not usable", code="E_UNSAFE_FILENAME")
    return cleaned


@dataclass(frozen=True, slots=True)
class WorkspacePaths:
    """The authorised directory of one workspace (never returned to a client)."""

    workspace_id: str
    directory: Path

    @property
    def uploads(self) -> Path:
        """Return the workspace's upload directory, creating it on demand."""
        path = resolve_within(self.directory, "uploads")
        path.mkdir(parents=True, exist_ok=True)
        return path


class WorkspaceRegistry:
    """Map opaque workspace identifiers to server-managed directories."""

    def __init__(self, root: Path) -> None:
        """Bind the registry to one root directory."""
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _directory(self, workspace_id: str) -> Path:
        """Resolve a validated workspace id to its directory inside the root."""
        if not _WORKSPACE_ID.match(workspace_id):
            raise NotFoundError(
                "workspace id must match [a-z0-9][a-z0-9_-]{0,63}", code="E_INVALID_WORKSPACE_ID"
            )
        candidate = resolve_within(self.root, workspace_id)
        if candidate.is_symlink() or not candidate.is_dir():
            raise NotFoundError(f"workspace {workspace_id!r} does not exist")
        if not (candidate / "workspace.db").is_file():
            raise NotFoundError(
                f"workspace {workspace_id!r} holds no workspace database",
                code="E_NOT_A_WORKSPACE",
            )
        return candidate

    def paths(self, workspace_id: str) -> WorkspacePaths:
        """Return the authorised paths of a workspace."""
        return WorkspacePaths(workspace_id=workspace_id, directory=self._directory(workspace_id))

    def ids(self) -> list[str]:
        """Return every authorised workspace id, sorted."""
        found: list[str] = []
        for entry in sorted(self.root.iterdir()):
            if entry.is_symlink() or not entry.is_dir():
                continue
            if not _WORKSPACE_ID.match(entry.name):
                continue
            if (entry / "workspace.db").is_file():
                found.append(entry.name)
        return found

    def create(self, workspace_id: str, chart: ChartDefinition, *, now: str) -> None:
        """Create a fresh workspace directory from a validated chart."""
        if not _WORKSPACE_ID.match(workspace_id):
            raise ConflictError(
                "workspace id must match [a-z0-9][a-z0-9_-]{0,63}",
                code="E_INVALID_WORKSPACE_ID",
            )
        target = resolve_within(self.root, workspace_id)
        if target.exists():
            raise ConflictError(
                f"workspace {workspace_id!r} already exists", code="E_WORKSPACE_EXISTS"
            )
        workspace = create_workspace(
            target,
            name=chart.name,
            currency=chart.currency,
            fiscal_year_start_month=chart.fiscal_year_start_month,
            model_version=chart.model_version,
            applied_at=now,
        )
        try:
            register_chart(workspace, chart, actor="api", now=now)
        except Exception:
            workspace.close()
            with contextlib.suppress(OSError):
                target.rename(target.with_name(target.name + ".failed"))
            raise
        finally:
            with contextlib.suppress(Exception):
                workspace.close()

    def open(self, workspace_id: str, *, read_only: bool = False) -> Workspace:
        """Open the workspace read-write or through the read-only capability."""
        from finagentos.data.workspace import open_read_only_workspace

        directory = self._directory(workspace_id)
        return open_read_only_workspace(directory) if read_only else open_workspace(directory)


class OperationGuard:
    """Bound concurrent expensive work per workspace and process-wide."""

    def __init__(self, *, max_agents: int = 1, max_exports: int = 2) -> None:
        """Initialise the guard with conservative concurrency limits."""
        self._locks: dict[str, threading.Lock] = {}
        self._lock_guard = threading.Lock()
        self._agents = threading.BoundedSemaphore(max_agents)
        self._exports = threading.BoundedSemaphore(max_exports)

    def _lock(self, key: str) -> threading.Lock:
        with self._lock_guard:
            return self._locks.setdefault(key, threading.Lock())

    @contextlib.contextmanager
    def workspace(self, workspace_id: str, operation: str) -> Iterator[None]:
        """Refuse a concurrent write for the same workspace with HTTP 409."""
        lock = self._lock(workspace_id)
        if not lock.acquire(blocking=False):
            raise ConflictError(
                f"another {operation} is already running for this workspace",
                code="E_OPERATION_IN_PROGRESS",
            )
        try:
            yield
        finally:
            lock.release()

    @contextlib.contextmanager
    def agent(self) -> Iterator[None]:
        """Allow only one bounded agent execution at a time."""
        if not self._agents.acquire(blocking=False):
            raise ConflictError("an agent execution is already running", code="E_AGENT_BUSY")
        try:
            yield
        finally:
            self._agents.release()

    @contextlib.contextmanager
    def export(self) -> Iterator[None]:
        """Allow a small number of concurrent report generations."""
        if not self._exports.acquire(blocking=False):
            raise ConflictError("too many report generations are running", code="E_EXPORT_BUSY")
        try:
            yield
        finally:
            self._exports.release()


def check_csrf(
    config: ApiConfig,
    *,
    method: str,
    origin: str | None,
    host: str | None,
    token: str | None,
) -> None:
    """Enforce the local request-authorisation contract for unsafe methods.

    A safe (GET/HEAD/OPTIONS) request is refused only when it carries an
    unexpected ``Origin``.  An unsafe request additionally needs the
    per-process token header, and an ``Origin`` that is either explicitly
    allowed or the request's own origin.

    Raises:
        ForbiddenError: the request is not authorised.
    """
    if origin is not None and not config.is_allowed_origin(origin):
        same_origin = _origin_matches_host(origin, host)
        if not same_origin:
            raise ForbiddenError(
                "the request origin is not authorised", code="E_ORIGIN_NOT_ALLOWED"
            )
    if method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return
    if not token or not secrets.compare_digest(token, config.session_token):
        raise ForbiddenError(
            "a valid X-FinAgentOS-Token header is required for this request",
            code="E_CSRF_TOKEN",
        )


def _origin_matches_host(origin: str, host: str | None) -> bool:
    """Return whether an Origin header describes the request's own host."""
    if not host:
        return False
    without_scheme = origin.split("://", 1)[-1].rstrip("/").lower()
    return without_scheme == host.strip().lower()


def enforce_upload_limit(size: int, config: ApiConfig) -> None:
    """Refuse an upload whose measured size exceeds the configured limit."""
    if size > config.max_upload_bytes:
        raise PayloadTooLargeError(
            f"the upload exceeds the {config.max_upload_bytes}-byte local limit"
        )
