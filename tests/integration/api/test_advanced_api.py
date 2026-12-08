"""B14/B15 HTTP integration: multi-period, audit controls and evidence pack."""

from __future__ import annotations

from typing import Any, cast

from fastapi.testclient import TestClient


def _client(api: dict[str, object]) -> TestClient:
    """Return the session's typed test client."""
    return cast(TestClient, api["client"])


def _snapshot(api: dict[str, object]) -> dict[str, Any]:
    client = _client(api)
    response = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}"
    )
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json()["snapshot"])


def test_aggregate_route_returns_exact_strings(api: dict[str, object]) -> None:
    snapshot = _snapshot(api)
    periods = snapshot["periods"]
    client = _client(api)
    response = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/aggregate",
        params={"metric": "revenue", "start": periods[0], "end": periods[-1]},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["aggregate"]
    assert payload["status"] in {"complete", "partial", "missing"}
    assert payload["metric_identity"].startswith("aggregate:pnl:revenue:")
    for field in ("actual", "comparison", "variance"):
        assert payload[field] is None or isinstance(payload[field], str)
    assert payload["periods"][0] == periods[0]


def test_aggregate_margin_route(api: dict[str, object]) -> None:
    snapshot = _snapshot(api)
    periods = snapshot["periods"]
    client = _client(api)
    response = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/aggregate-margin",
        params={"kind": "gross_margin", "start": periods[0], "end": periods[-1]},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["margin"]
    assert payload["actual_ratio"] is None or isinstance(payload["actual_ratio"], str)
    assert payload["kind"] == "gross_margin"


def test_scenario_route_compares_explicit_datasets(api: dict[str, object]) -> None:
    snapshot = _snapshot(api)
    periods = snapshot["periods"]
    labels = sorted(snapshot["datasets"])
    assert len(labels) >= 2
    client = _client(api)
    response = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/scenario",
        params={
            "left": labels[-1],
            "right": labels[0],
            "start": periods[0],
            "end": periods[0],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["scenario"]
    assert payload["left_label"] == labels[-1]
    assert payload["right_label"] == labels[0]


def test_audit_controls_and_evidence_pack(api: dict[str, object]) -> None:
    snapshot = _snapshot(api)
    periods = snapshot["periods"]
    client = _client(api)
    response = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/audit-controls",
        params={"start": periods[0], "end": periods[-1]},
    )
    assert response.status_code == 200, response.text
    audit = response.json()["audit"]
    assert len(audit["controls"]) == 6
    assert audit["input_digest"] != snapshot["state_digest"]
    assert len(audit["input_digest"]) == 64
    assert "not an assurance opinion" in audit["limitations"]

    pack = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}"
        "/audit-evidence-pack",
        params={"start": periods[0], "end": periods[-1]},
    )
    assert pack.status_code == 200, pack.text
    evidence = pack.json()["evidence_pack"]
    assert evidence["input_digest"] == audit["input_digest"]
    assert evidence["kind"] == "finagentos.audit_evidence_pack"


def test_forecast_requires_token_and_returns_typed_result(api: dict[str, object]) -> None:
    snapshot = _snapshot(api)
    periods = snapshot["periods"]
    client = _client(api)
    body = {
        "target_period": "2027-01",
        "base_period": periods[-1],
        "base_dataset": "budget",
        "scenario_id": "base-1",
        "scenario_version": "1.0",
        "assumptions": [{"account": "REV-SUB", "quantity_factor": "1", "rate_factor": "1"}],
    }
    path = f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/forecast"
    denied = client.post(path, json=body)
    assert denied.status_code in (401, 403)
    response = client.post(path, json=body, headers=api["headers"])
    assert response.status_code == 200, response.text
    forecast = response.json()["forecast"]
    assert forecast["kind"] == "forecast"
    assert forecast["scenario_version"] == "1.0"
    assert forecast["status"] in {"complete", "missing_data"}


def test_invalid_window_is_a_documented_error(api: dict[str, object]) -> None:
    client = _client(api)
    response = client.get(
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/aggregate",
        params={"metric": "revenue", "start": "2026-03", "end": "2026-01"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "E_INVALID_WINDOW"
