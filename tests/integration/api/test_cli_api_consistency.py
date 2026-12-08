"""AC-16.7: the CLI and the HTTP API return the same authoritative facts.

Both interfaces are driven against the *same persisted workspace*: the demo is
initialised over the API, then the CLI is launched as a separate process on
that workspace directory. The comparison is value-by-value on the emitted
documents — snapshot identity and canonical digest, P&L cells, variance cells
including percentages and favourability, unavailable values, and source
lineage — not merely "both call the kernel".
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from finagentos.api import create_app
from finagentos.api.config import ApiConfig

MAPPINGS = Path(__file__).resolve().parents[3] / "mappings"
PERIOD = "2026-11"


def _json_object(text: str, *, where: str) -> dict[str, Any]:
    """Parse the CLI's JSON document and narrow it to an object."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{where}: output was not JSON: {error}") from error
    if not isinstance(payload, dict):
        raise AssertionError(f"{where}: expected a JSON object, got {type(payload).__name__}")
    return payload


def _cli(workspace: Path, *arguments: str) -> dict[str, Any]:
    command = [
        sys.executable,
        "-m",
        "finagentos",
        *arguments,
        "--workspace",
        str(workspace),
        "--format",
        "json",
    ]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=180)
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return _json_object(completed.stdout, where=f"finagentos {' '.join(arguments)}")


def _setup(tmp_path: Path) -> tuple[dict[str, Any], Path]:
    root = tmp_path / "root"
    app = create_app(ApiConfig(workspace_root=root, mappings_dir=MAPPINGS))
    client = TestClient(app, base_url="http://127.0.0.1")
    token = client.get("/api/v1/session").json()["token"]
    headers = {"X-FinAgentOS-Token": token}
    created = client.post("/api/v1/workspaces/demo", json={"workspace_id": "demo"}, headers=headers)
    assert created.status_code == 201, created.text
    workspace = created.json()["workspace"]
    batches = {row["kind"]: row["batch_id"] for row in workspace["datasets"]}
    return (
        {
            "client": client,
            "headers": headers,
            "workspace_id": "demo",
            "snapshot_id": workspace["snapshots"][0]["snapshot_id"],
            "actual_batch": batches["actual"],
            "budget_batch": batches["budget"],
        },
        root / "demo",
    )


def test_cli_and_api_agree_on_pnl_cells_and_snapshot_identity(tmp_path: Path) -> None:
    api, directory = _setup(tmp_path)
    client: TestClient = api["client"]
    snapshot_id = api["snapshot_id"]
    base = f"/api/v1/workspaces/demo/snapshots/{snapshot_id}"

    api_pnl = client.get(f"{base}/pnl", params={"period": PERIOD}).json()["pnl"]
    api_snapshot = client.get(f"{base}").json()["snapshot"]
    cli_pnl = _cli(
        directory,
        "pnl",
        "--period",
        PERIOD,
        "--actual-batch",
        api["actual_batch"],
        "--budget-batch",
        api["budget_batch"],
    )
    cli_recompute = _cli(directory, "verify", "recompute", "--snapshot", snapshot_id)

    assert cli_pnl["data"]["period"] == api_pnl["period"] == PERIOD
    assert cli_pnl["data"]["currency"] == api_pnl["currency"] == "EUR"
    assert cli_pnl["schema_version"] == "1.0.0"

    # Snapshot identity and the canonical state digest are identical.
    assert cli_recompute["data"]["snapshot_id"] == snapshot_id
    assert cli_recompute["data"]["status"] == "match"
    assert cli_recompute["data"]["stored_digest"] == api_snapshot["state_digest"]
    assert cli_recompute["data"]["recomputed_digest"] == api_snapshot["state_digest"]

    # Every P&L cell matches, including the unavailable partner row.
    cli_rows = {row["line"]: row for row in cli_pnl["data"]["rows"]}
    for line in api_pnl["lines"]:
        row = cli_rows[line["account_name"]]
        assert row["kind"] == line["kind"]
        assert row["actual"] == line["actual"], line["account_name"]
        assert row["budget"] == line["budget"], line["account_name"]


def test_cli_and_api_agree_on_variance_unavailable_values_and_favourability(
    tmp_path: Path,
) -> None:
    api, directory = _setup(tmp_path)
    base = f"/api/v1/workspaces/demo/snapshots/{api['snapshot_id']}"
    api_variance = (
        api["client"].get(f"{base}/variance", params={"period": PERIOD}).json()["variance"]
    )
    cli_variance = _cli(
        directory,
        "variance",
        "--period",
        PERIOD,
        "--actual-batch",
        api["actual_batch"],
        "--budget-batch",
        api["budget_batch"],
    )["data"]

    assert cli_variance["currency"] == api_variance["currency"]
    cli_rows = {row["account"]: row for row in cli_variance["rows"]}
    for line in api_variance["lines"]:
        key = line["account_code"]
        row = cli_rows[key]
        assert row["actual"] == line["actual"], key
        assert row["budget"] == line["budget"], key
        assert row["variance"] == line["variance"], key
        assert row["variance_pct"] == line["variance_pct"], key
        expected_direction = line["favourability"] or "n/a"
        assert row["direction"] == expected_direction, key
        expected_reason = line["missing_reason"] or ("zero_budget" if line["zero_budget"] else None)
        assert row["reason"] == expected_reason, key

    # The zero-budget account is unavailable in both interfaces, never 0 %.
    assert cli_rows["REV-PARTNER"]["variance_pct"] is None
    assert cli_rows["REV-PARTNER"]["reason"] == "zero_budget"


def test_cli_and_api_agree_on_source_lineage(tmp_path: Path) -> None:
    api, directory = _setup(tmp_path)
    client: TestClient = api["client"]
    contribution = f"{PERIOD}:contribution:operating_result:REV-SUB"
    base = f"/api/v1/workspaces/demo/snapshots/{api['snapshot_id']}"
    api_rows = client.get(
        f"{base}/drivers/evidence",
        params={
            "period": PERIOD,
            "account": "operating_result",
            "contribution_id": contribution,
            "page": 1,
            "page_size": 50,
        },
    ).json()["contribution_evidence"]
    cli_rows = _cli(
        directory,
        "drivers",
        "rows",
        "--period",
        PERIOD,
        "--actual-batch",
        api["actual_batch"],
        "--budget-batch",
        api["budget_batch"],
        "--account",
        "operating_result",
        "--contribution",
        contribution,
    )["data"]

    assert cli_rows["contribution"] == api_rows["contribution_id"]
    assert cli_rows["account"] == api_rows["account_code"]
    cli_evidence = {row["row_id"]: row for row in cli_rows["evidence"]}
    api_evidence = {row["row_id"]: row for row in api_rows["rows"]}
    assert set(cli_evidence) == set(api_evidence)
    assert len(cli_evidence) > 0
    for row_id, row in api_evidence.items():
        assert cli_evidence[row_id]["amount"] == row["amount"], row_id
        assert cli_evidence[row_id]["dataset"] == row["dataset"], row_id
        assert cli_evidence[row_id]["dimensions"] == row["dimensions"], row_id


def test_cli_and_api_agree_on_the_aggregate_overview_identity(tmp_path: Path) -> None:
    """The corrected KPI identity holds on both interfaces for the same cells."""
    api, directory = _setup(tmp_path)
    base = f"/api/v1/workspaces/demo/snapshots/{api['snapshot_id']}"
    overview = api["client"].get(f"{base}/overview", params={"period": PERIOD}).json()["overview"]
    cli_variance = _cli(
        directory,
        "variance",
        "--period",
        PERIOD,
        "--actual-batch",
        api["actual_batch"],
        "--budget-batch",
        api["budget_batch"],
    )["data"]
    rows = {row["line"]: row for row in cli_variance["rows"]}

    gross = rows["Gross profit"]
    assert gross["actual"] == overview["gross_profit"]["actual"] == "37535"
    assert gross["variance_pct"] == overview["gross_profit"]["variance_pct"]

    operating = rows["Operating result"]
    assert operating["actual"] == overview["operating_result"]["actual"] == "-22085"
    assert operating["variance_pct"] == overview["operating_result"]["variance_pct"]

    # Revenue has no aggregate statement row; both sides agree on the leaves,
    # and the aggregate percentage is the aggregate ratio (not REV-SUB's).
    revenue_actual = sum(
        int(row["actual"])
        for row in cli_variance["rows"]
        if row["account"] and row["account"].startswith("REV-")
    )
    assert str(revenue_actual) == overview["revenue"]["actual"]
    assert overview["revenue"]["variance_pct"] == "0.09318181818181818181818181818"
