"""AC-16.3: enforced offline operation, not merely "no request was observed".

The test installs a process-level egress guard that refuses every socket
``connect``/``connect_ex`` and DNS lookup for a non-loopback host. It first
proves the guard is live by attempting a real external connection (which must
fail), then performs the documented offline workflow in-process: initialise
the synthetic demo, load the built frontend, compute and read financial
results, execute the scripted analysis, and generate a management report.
Any application attempt to reach the network would raise inside the run.
"""

from __future__ import annotations

import socket
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from finagentos.api import create_app
from finagentos.api.config import ApiConfig

MAPPINGS = Path(__file__).resolve().parents[3] / "mappings"
LOCAL = {"127.0.0.1", "::1", "localhost", ""}


@pytest.fixture()
def egress_guard(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Deny every outbound connection and DNS lookup to a non-local host."""
    attempts: list[str] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def _host(address: Any) -> str:
        if isinstance(address, tuple) and address:
            return str(address[0])
        return str(address)

    def guarded_connect(self: socket.socket, address: Any) -> Any:
        host = _host(address)
        if host in LOCAL:
            return real_connect(self, address)
        attempts.append(f"connect:{host}")
        raise OSError(f"outbound network is denied by the AC-16.3 guard: {host}")

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        host = _host(address)
        if host in LOCAL:
            return real_connect_ex(self, address)
        attempts.append(f"connect_ex:{host}")
        raise OSError(f"outbound network is denied by the AC-16.3 guard: {host}")

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        name = str(host)
        if name.lower() in LOCAL:
            return real_getaddrinfo(host, *args, **kwargs)
        attempts.append(f"dns:{name}")
        raise socket.gaierror(f"DNS is denied by the AC-16.3 guard: {name}")

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    yield attempts


def test_guard_actually_refuses_an_external_connection(egress_guard: list[str]) -> None:
    """Proves enforcement: an unauthorised outbound request must fail."""
    with pytest.raises((OSError, urllib.error.URLError)):
        urllib.request.urlopen("http://example.com/", timeout=2)
    assert any(
        item.startswith("dns:example.com") or item.startswith("connect") for item in egress_guard
    )


def test_full_offline_workflow_runs_without_external_network(
    tmp_path: Path, egress_guard: list[str]
) -> None:
    before = len(egress_guard)
    app = create_app(ApiConfig(workspace_root=tmp_path / "root", mappings_dir=MAPPINGS))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/session").json()["token"]
        headers = {"X-FinAgentOS-Token": token}

        created = client.post(
            "/api/v1/workspaces/demo", json={"workspace_id": "offline"}, headers=headers
        )
        assert created.status_code == 201, created.text
        workspace = created.json()["workspace"]
        snapshot_id = workspace["snapshots"][0]["snapshot_id"]
        base = f"/api/v1/workspaces/offline/snapshots/{snapshot_id}"

        overview = client.get(f"{base}/overview", params={"period": "2026-11"})
        assert overview.status_code == 200
        payload = overview.json()["overview"]
        assert payload["revenue"]["actual"] == "48100"
        assert payload["operating_result"]["actual"] == "-22085"

        pnl = client.get(f"{base}/pnl", params={"period": "2026-11"})
        assert pnl.status_code == 200
        assert pnl.json()["pnl"]["articulation"] == {"actual": "0", "budget": "0"}

        agent = client.post(
            "/api/v1/workspaces/offline/agent/runs",
            json={
                "question": "How did revenue perform against budget?",
                "snapshot_id": snapshot_id,
                "period": "2026-11",
                "provider": "scripted",
            },
            headers=headers,
        )
        assert agent.status_code == 201, agent.text
        assert agent.json()["provider"]["mode"] == "simulated"
        assert agent.json()["response"]["verified_facts"]

        report = client.get(f"{base}/report", params={"period": "2026-11", "format": "markdown"})
        assert report.status_code == 200
        assert "Management Report" in report.text

        # Built frontend assets are served from disk, not a CDN.
        index = client.get("/")
        assert index.status_code == 200
        assert "FinAgentOS" in index.text

    assert len(egress_guard) == before, f"the workflow attempted egress: {egress_guard[before:]}"
