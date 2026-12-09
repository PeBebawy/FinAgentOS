"""B15 persistent findings and authorised human review (FR-26)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from finagentos.app.audit_service import record_review
from finagentos.audit.review import ReviewState, ReviewTransitionError, validate_transition

NOW = "2026-12-01T00:00:00Z"


def _client(api: dict[str, object]) -> TestClient:
    """Return the session's typed test client."""
    return cast(TestClient, api["client"])


def _headers(api: dict[str, object]) -> dict[str, str]:
    """Return the session's authorised headers."""
    return cast(dict[str, str], api["headers"])


def _root(api: dict[str, object]) -> Path:
    """Return the workspace root directory."""
    return cast(Path, api["root"])


def _persist(
    client: TestClient, headers: dict[str, str], workspace_id: str, snapshot_id: str
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-controls/persist",
        json={"start": "2026-11", "end": "2026-11", "dimension": "cost_center", "now": NOW},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json()["audit_run"])


def _findings(client: TestClient, workspace_id: str, snapshot_id: str) -> list[dict[str, Any]]:
    response = client.get(
        f"/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-findings"
    )
    assert response.status_code == 200, response.text
    runs = response.json()["audit_runs"]
    assert runs
    return cast(list[dict[str, Any]], runs[0]["findings"])


def test_review_workflow_is_append_only_and_does_not_change_the_control(
    api: dict[str, object],
) -> None:
    client = _client(api)
    headers = _headers(api)
    workspace_id = str(api["workspace_id"])
    snapshot_id = str(api["snapshot_id"])

    run = _persist(client, headers, workspace_id, snapshot_id)
    assert run["findings"] > 0
    findings = _findings(client, workspace_id, snapshot_id)
    finding = findings[0]
    assert finding["review_state"] == "unreviewed"
    original_status = finding["status"]

    # A review needs the local token.
    denied = client.post(
        f"/api/v1/workspaces/{workspace_id}/audit-findings/{finding['finding_id']}/review",
        json={
            "decision": "acknowledged",
            "reason": "reviewed with controller",
            "reviewer": "controller",
        },
    )
    assert denied.status_code == 403

    first = client.post(
        f"/api/v1/workspaces/{workspace_id}/audit-findings/{finding['finding_id']}/review",
        json={
            "decision": "acknowledged",
            "reason": "reviewed with controller",
            "reviewer": "controller",
            "now": NOW,
        },
        headers=headers,
    )
    assert first.status_code == 200, first.text
    payload = first.json()["review"]
    assert payload["review_state"] == "acknowledged"
    assert payload["control_status"] == original_status

    # The same transition twice is refused; history is preserved.
    second = client.post(
        f"/api/v1/workspaces/{workspace_id}/audit-findings/{finding['finding_id']}/review",
        json={
            "decision": "acknowledged",
            "reason": "duplicate",
            "reviewer": "controller",
            "now": NOW,
        },
        headers=headers,
    )
    assert second.status_code == 409

    resolved = client.post(
        f"/api/v1/workspaces/{workspace_id}/audit-findings/{finding['finding_id']}/review",
        json={
            "decision": "resolved",
            "reason": "dimension backfilled in source; original finding remains",
            "reviewer": "controller",
            "now": NOW,
        },
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text
    payload = resolved.json()["review"]
    assert payload["review_state"] == "resolved"
    assert payload["control_status"] == original_status
    assert len(payload["review_history"]) == 2

    # The evidence pack carries the review history, separate from the control.
    pack = client.get(
        f"/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-evidence-pack",
        params={"start": "2026-11", "end": "2026-11", "dimension": "cost_center"},
    )
    assert pack.status_code == 200, pack.text
    document = pack.json()["evidence_pack"]
    reviewed = next(
        item for item in document["findings"] if item["finding_id"] == finding["finding_id"]
    )
    assert reviewed["status"] == original_status
    assert reviewed["review_state"] == "resolved"
    assert len(reviewed["human_review"]) == 2
    assert "not a statutory audit file" in document["attestation"]

    # Unknown finding is a scoped 404.
    missing = client.post(
        f"/api/v1/workspaces/{workspace_id}/audit-findings/not-a-finding/review",
        json={"decision": "acknowledged", "reason": "x", "reviewer": "y", "now": NOW},
        headers=headers,
    )
    assert missing.status_code == 404


def test_findings_are_immutable_at_the_database(api: dict[str, object]) -> None:
    client = _client(api)
    headers = _headers(api)
    workspace_id = str(api["workspace_id"])
    snapshot_id = str(api["snapshot_id"])
    _persist(client, headers, workspace_id, snapshot_id)
    finding = _findings(client, workspace_id, snapshot_id)[0]

    root = _root(api)
    connection = sqlite3.connect(root / "demo" / "workspace.db")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE audit_finding SET classification = 'warning' WHERE finding_id = ?",
                (finding["finding_id"],),
            )
    finally:
        connection.close()


def test_cli_persist_and_review(api: dict[str, object]) -> None:
    import contextlib
    import io
    import json

    from finagentos.cli.main import main

    root = _root(api)
    workspace_id = str(api["workspace_id"])
    snapshot_id = str(api["snapshot_id"])
    # Find the batches the snapshot was computed from through the API.
    client = _client(api)
    summary = client.get(f"/api/v1/workspaces/{workspace_id}").json()["workspace"]
    batches = {item["kind"]: item["batch_id"] for item in summary["datasets"]}
    common = ["--workspace", str(root / "demo"), "--format", "json", "--now", NOW]

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(
            [
                "audit",
                "persist",
                *common,
                "--actual-batch",
                batches["actual"],
                "--budget-batch",
                batches["budget"],
                "--snapshot-id",
                snapshot_id,
                "--start",
                "2026-11",
                "--end",
                "2026-11",
                "--dimension",
                "cost_center",
            ]
        )
    assert code == 0
    run = json.loads(buffer.getvalue())
    assert run["data"]["findings"] > 0

    findings = _findings(client, workspace_id, snapshot_id)
    finding = next(item for item in findings if item["review_state"] == "unreviewed")
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(
            [
                "audit",
                "review",
                *common,
                "--finding",
                finding["finding_id"],
                "--decision",
                "acknowledged",
                "--reason",
                "cli review",
                "--reviewer",
                "controller",
            ]
        )
    assert code == 0
    reviewed = json.loads(buffer.getvalue())
    assert reviewed["data"]["review_state"] == "acknowledged"
    assert reviewed["data"]["control_status"] == finding["status"]


def test_invalid_transition_and_cross_workspace_are_refused() -> None:
    with pytest.raises(ReviewTransitionError):
        validate_transition(ReviewState.RESOLVED, ReviewState.ACKNOWLEDGED)
    with pytest.raises(LookupError):
        record_review(
            writer=None,  # type: ignore[arg-type]
            finding_id="f",
            finding_snapshot_id="S-other",
            allowed_snapshot_ids=("S-1",),
            existing=(),
            decision=ReviewState.ACKNOWLEDGED,
            reason="x",
            reviewer="y",
            now=NOW,
        )
