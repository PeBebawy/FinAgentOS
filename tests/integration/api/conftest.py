"""Shared API test fixtures: one real temporary workspace over HTTP in-process."""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest

warnings.filterwarnings(
    "ignore", message=r"Using `httpx` with `starlette\.testclient` is deprecated"
)

from fastapi.testclient import TestClient  # noqa: E402

from finagentos.api import create_app  # noqa: E402
from finagentos.api.config import ApiConfig  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
MAPPINGS = REPO_ROOT / "mappings"


@pytest.fixture(scope="session")
def api(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, object]]:
    """Create a real demo workspace and return a client bound to it."""
    root = tmp_path_factory.mktemp("api-root")
    cfg = ApiConfig(workspace_root=root, mappings_dir=MAPPINGS)
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/session").json()["token"]
        headers = {"X-FinAgentOS-Token": token}
        response = client.post(
            "/api/v1/workspaces/demo", json={"workspace_id": "demo"}, headers=headers
        )
        assert response.status_code == 201, response.text
        workspace = response.json()["workspace"]
        snapshot_id = workspace["snapshots"][0]["snapshot_id"]
        yield {
            "client": client,
            "token": token,
            "headers": headers,
            "root": root,
            "workspace": workspace,
            "snapshot_id": snapshot_id,
            "workspace_id": "demo",
        }


@pytest.fixture(scope="session")
def import_api(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, object]]:
    """Create a second demo workspace reserved for the import workflow."""
    root = tmp_path_factory.mktemp("api-import-root")
    cfg = ApiConfig(workspace_root=root, mappings_dir=MAPPINGS)
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/session").json()["token"]
        headers = {"X-FinAgentOS-Token": token}
        response = client.post(
            "/api/v1/workspaces/demo", json={"workspace_id": "imports"}, headers=headers
        )
        assert response.status_code == 201, response.text
        workspace = response.json()["workspace"]
        yield {
            "client": client,
            "token": token,
            "headers": headers,
            "root": root,
            "workspace": workspace,
            "snapshot_id": workspace["snapshots"][0]["snapshot_id"],
            "workspace_id": "imports",
        }
