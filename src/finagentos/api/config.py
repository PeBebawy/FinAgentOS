"""Typed configuration for the local FinAgentOS HTTP application.

Every value has a conservative, loopback-only default.  Nothing here reads a
credential: provider keys stay in the environment and are never exposed by the
API.  The session token is generated at process start and is not read from a
file or an environment variable.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

__all__ = ["DEFAULT_DEV_ORIGINS", "ApiConfig", "default_token"]

API_SCHEMA_VERSION: Final[str] = "1.0.0"
API_PREFIX: Final[str] = "/api/v1"

#: Origins the Vite development server may use when it proxies to this API.
#: Requests arrive same-origin through the proxy, so this list is only a
#: defence-in-depth allowlist for a direct development connection.
DEFAULT_DEV_ORIGINS: Final[tuple[str, ...]] = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
)


def default_token() -> str:
    """Return a fresh, unpredictable local session token."""
    return secrets.token_urlsafe(32)


@dataclass(frozen=True, slots=True)
class ApiConfig:
    """Runtime configuration of the local API."""

    workspace_root: Path
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    allowed_origins: tuple[str, ...] = DEFAULT_DEV_ORIGINS
    session_token: str = field(default_factory=default_token, repr=False)
    mappings_dir: Path | None = None
    max_json_bytes: int = 1_000_000
    max_upload_bytes: int = 64 * 1024 * 1024
    max_response_items: int = 500
    max_agent_runs_retained: int = 200

    def __post_init__(self) -> None:
        """Refuse a configuration that would expose the server."""
        if self.host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                "the API binds to loopback only; refusing host "
                f"{self.host!r} (use the CLI with an explicit, reviewed override)"
            )
        if not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if not self.session_token or len(self.session_token) < 16:
            raise ValueError("the local session token is missing or too short")
        if self.max_json_bytes < 1024 or self.max_upload_bytes < 1024:
            raise ValueError("request limits are unrealistically small")

    def is_allowed_host(self, host_header: str) -> bool:
        """Return whether a ``Host`` header names an allowed loopback host."""
        host = host_header.strip().lower()
        if not host or host.startswith("["):
            return False
        # Strip a single numeric port; IPv6 literals are not served locally.
        name, separator, port = host.partition(":")
        if separator and port.isdigit():
            host = name
        return host in {item.lower() for item in self.allowed_hosts}

    def is_allowed_origin(self, origin: str) -> bool:
        """Return whether an ``Origin`` header is explicitly authorised."""
        return origin.rstrip("/") in {item.rstrip("/") for item in self.allowed_origins}

    def mapping_path(self, mapping_id: str) -> Path:
        """Resolve a committed mapping id to a file inside the mappings dir.

        Raises:
            ValueError: the id is unsafe or the mappings directory is
                not configured.
            FileNotFoundError: the mapping file does not exist.
        """
        import re

        if self.mappings_dir is None:
            raise ValueError("no mapping directory is configured")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.json$", mapping_id):
            raise ValueError("mapping id must be a committed .json file name")
        path = (self.mappings_dir / mapping_id).resolve()
        root = self.mappings_dir.resolve()
        if root not in path.parents:
            raise ValueError("mapping id resolves outside the mapping directory")
        if not path.is_file():
            raise FileNotFoundError(f"mapping {mapping_id!r} does not exist")
        return path
