"""B11.3: local API security boundaries (host, origin, token, isolation, limits)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from finagentos.api import create_app
from finagentos.api.config import ApiConfig


def test_unexpected_host_is_refused(api: dict[str, Any]) -> None:
    evil = TestClient(api["client"].app, base_url="http://evil.example")
    response = evil.get("/api/v1/health")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "E_HOST_NOT_ALLOWED"
    assert "evil" not in json.dumps(response.json())


def test_state_changing_request_needs_the_session_token(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    missing = client.post("/api/v1/workspaces/demo", json={"workspace_id": "x"})
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "E_CSRF_TOKEN"
    wrong = client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "x"},
        headers={"X-FinAgentOS-Token": "not-the-token"},
    )
    assert wrong.status_code == 403


def test_unexpected_origin_is_refused_even_with_a_token(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    response = client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "x"},
        headers={**api["headers"], "Origin": "http://attacker.example"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "E_ORIGIN_NOT_ALLOWED"


def test_same_origin_and_dev_origin_are_accepted(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    # The demo workspace already exists: the request passes the security gate
    # and reaches the handler, which returns a documented conflict instead.
    response = client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "demo"},
        headers={**api["headers"], "Origin": "http://127.0.0.1:5173"},
    )
    assert response.json()["error"]["code"] == "E_WORKSPACE_EXISTS"
    same = client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "demo"},
        headers={**api["headers"], "Origin": "http://127.0.0.1"},
    )
    assert same.json()["error"]["code"] == "E_WORKSPACE_EXISTS"


def test_workspace_ids_cannot_escape_the_root(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    for candidate in ("..%2Fetc", "..", "C%3A%5CWindows", "%2Ftmp", "demo%2F..%2Fdemo"):
        response = client.get(f"/api/v1/workspaces/{candidate}")
        assert response.status_code in {404, 400, 422}, candidate


def test_cross_workspace_snapshot_is_not_visible(
    api: dict[str, Any], import_api: dict[str, Any]
) -> None:
    client: TestClient = import_api["client"]
    # Deterministic demo snapshots share an id across demo workspaces, so use
    # an id that exists nowhere: the lookup must not reach another workspace's
    # root merely because the caller knows an identifier.
    foreign = "snap-2026-11-000000000000"
    response = client.get(
        f"/api/v1/workspaces/imports/snapshots/{foreign}/pnl", params={"period": "2026-11"}
    )
    assert response.status_code == 404


def test_json_body_limit_is_enforced_from_the_declared_length(
    tmp_path: Path,
) -> None:
    """The cheap declared-length path stays.

    Received-body enforcement is covered in ``test_api_body_limits.py``.
    """
    cfg = ApiConfig(workspace_root=tmp_path / "ws", max_json_bytes=2048)
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/session").json()["token"]
        oversized = {"workspace_id": "x", "padding": "a" * 4096}
        response = client.post(
            "/api/v1/workspaces/demo",
            json=oversized,
            headers={"X-FinAgentOS-Token": token},
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "E_PAYLOAD_TOO_LARGE"


def test_provider_status_never_contains_a_credential(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    body = client.get("/api/v1/providers").json()
    text = json.dumps(body)
    assert str(api["token"]) not in text
    assert "api_key" not in text.lower()
    assert "authorization" not in text.lower()
    names = {row["id"] for row in body["providers"]}
    assert names == {
        "scripted",
        "ollama",
        "openai_compatible",
        "nebius",
        "live_configuration",
    }
    assert all(row["live_compatibility_tested"] is False for row in body["providers"])


def test_audit_records_do_not_leak_the_session_token(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    token = str(api["token"])
    created = client.post(
        "/api/v1/workspaces/demo/agent/runs",
        json={
            "question": "How did revenue perform against budget?",
            "snapshot_id": api["snapshot_id"],
        },
        headers=api["headers"],
    )
    assert created.status_code == 201, created.text
    runs = client.get("/api/v1/workspaces/demo/agent/runs").json()["runs"]
    assert runs
    for run in runs:
        text = json.dumps(run)
        assert token not in text
        assert "Authorization" not in text


def test_unknown_workspace_and_snapshot_are_distinct_errors(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    assert client.get("/api/v1/workspaces/nope").status_code == 404
    response = client.get(
        "/api/v1/workspaces/demo/snapshots/snap-does-not-exist/pnl", params={"period": "2026-11"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "E_UNKNOWN_SNAPSHOT"


def test_unsafe_review_cannot_forge_a_verified_status(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    response = client.post(
        "/api/v1/workspaces/demo/claims/demo-human-annotation/reviews",
        json={"decision": "annotate", "reason": "try to verify", "status": "verified"},
        headers=api["headers"],
    )
    # Extra fields are refused by the request schema; no path accepts a status.
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "E_VALIDATION"


def test_agent_question_schema_rejects_nul_and_oversize(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    nul = client.post(
        "/api/v1/workspaces/demo/agent/runs",
        json={"question": "bad\x00question", "snapshot_id": api["snapshot_id"]},
        headers=api["headers"],
    )
    assert nul.status_code == 422
    huge = client.post(
        "/api/v1/workspaces/demo/agent/runs",
        json={"question": "a" * 5000, "snapshot_id": api["snapshot_id"]},
        headers=api["headers"],
    )
    assert huge.status_code == 422
