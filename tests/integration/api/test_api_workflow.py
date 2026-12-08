"""B11.2: end-to-end HTTP workflow against a real temporary workspace."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from finagentos.api import create_app
from finagentos.api.config import ApiConfig


def _get(api: dict[str, Any], path: str, **params: Any) -> dict[str, Any]:
    response = api["client"].get(f"/api/v1/workspaces/{api['workspace_id']}{path}", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _snapshot(api: dict[str, Any]) -> str:
    return str(api["snapshot_id"])


def test_health_session_and_openapi(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["schema_version"] == "1.0.0"
    assert "token" not in health.text
    session = client.get("/api/v1/session").json()
    assert session["token"] == api["token"]
    assert session["token_header"] == "X-FinAgentOS-Token"
    schema = client.get("/api/v1/openapi.json")
    assert schema.status_code == 200
    assert "/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/pnl" in schema.json()["paths"]


def test_workspace_listing_and_detail(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    listed = client.get("/api/v1/workspaces").json()["workspaces"]
    assert [item["workspace_id"] for item in listed] == ["demo"]
    assert listed[0]["currency"] == "EUR"
    detail = client.get("/api/v1/workspaces/demo").json()["workspace"]
    assert detail["name"].startswith("Northwind Analytics")
    assert len(detail["accounts"]) == 11
    assert detail["periods"][0] == "2026-01"
    assert str(api["root"]) not in str(detail)


def test_pnl_variance_and_zero_budget(api: dict[str, Any]) -> None:
    pnl = _get(api, f"/snapshots/{_snapshot(api)}/pnl", period="2026-11")["pnl"]
    lines = {line["account_code"]: line for line in pnl["lines"] if line["account_code"]}
    assert lines["REV-SUB"]["actual"] == "34100"
    assert lines["REV-SUB"]["budget"] == "30000"
    gross = next(line for line in pnl["lines"] if line["kind"] == "gross_profit")
    assert gross["actual"] == "37535"
    assert pnl["articulation"] == {"actual": "0", "budget": "0"}

    variance = _get(api, f"/snapshots/{_snapshot(api)}/variance", period="2026-11")["variance"]
    rows = {line["account_code"]: line for line in variance["lines"] if line["account_code"]}
    assert rows["REV-SUB"]["variance"] == "4100"
    assert rows["REV-SUB"]["favourability"] == "favourable"
    assert rows["REV-SUB"]["variance_pct"] == "0.1366666666666666666666666667"
    assert rows["REV-PARTNER"]["zero_budget"] is True
    assert rows["REV-PARTNER"]["variance_pct"] is None
    assert rows["REV-PARTNER"]["variance"] == "500"


def test_overview_uses_kernel_values(api: dict[str, Any]) -> None:
    overview = _get(api, f"/snapshots/{_snapshot(api)}/overview", period="2026-11")["overview"]
    assert overview["revenue"]["actual"] == "48100"
    assert overview["revenue"]["budget"] == "44000"
    assert overview["revenue"]["variance"] == "4100"
    assert overview["revenue"]["favourability"] == "favourable"
    # The aggregate percentage is 4,100 / 44,000. The previous expectation
    # (0.13666...) was the REV-SUB account ratio (4,100 / 30,000) wrongly
    # attached to the aggregate amount; see test_api_overview_identity.py.
    assert overview["revenue"]["variance_pct"] == "0.09318181818181818181818181818"
    assert overview["revenue"]["variance_pct_presented"] == "0.0932"
    assert overview["revenue"]["missing_reason"] is None
    assert overview["gross_profit"]["actual"] == "37535"
    assert overview["gross_profit"]["variance"] == "4535"
    assert overview["gross_profit"]["variance_pct"] == "0.1374242424242424242424242424"
    assert overview["operating_result"]["actual"] == "-22085"
    assert overview["operating_result"]["variance"] == "915"
    assert overview["operating_result"]["variance_pct"] == "0.03978260869565217391304347826"
    assert overview["margins"]["gross_margin"]["actual"] == "0.7803534303534303534303534304"
    assert overview["margins"]["gross_margin"]["difference_presented"] == "0.0304"
    assert overview["top_favourable"][0]["account_code"] == "REV-SUB"
    assert overview["top_favourable"][0]["signed_contribution"] == "4100"
    assert overview["top_unfavourable"][0]["account_code"] == "OPX-PEOPLE"
    assert overview["rounding_residual"] == "0"


def test_contribution_ranking_and_residual(api: dict[str, Any]) -> None:
    drivers = _get(api, f"/snapshots/{_snapshot(api)}/drivers", period="2026-11")["drivers"]
    assert drivers["status"] == "ok"
    assert drivers["items"][0]["rank"] == 1
    assert drivers["items"][0]["account_code"] == "REV-SUB"
    assert drivers["items"][0]["signed_contribution"] == "4100"
    assert drivers["items"][0]["favourability"] == "favourable"
    assert drivers["rounding_residual"] == "0"
    assert "not proven causal" in drivers["interpretation_warning"]


def test_source_evidence_is_bounded_and_exact(api: dict[str, Any]) -> None:
    evidence = _get(
        api,
        f"/snapshots/{_snapshot(api)}/evidence",
        cell_key="2026-11:leaf:REV-SUB:variance",
    )["evidence"]
    assert evidence["row_count"] == 3
    assert evidence["evidence_available"] is True
    assert evidence["has_more"] is False
    assert evidence["cell"]["value"] == "4100"
    first = evidence["rows"][0]
    assert first["currency"] == "EUR"
    assert first["dataset"] == "actual"
    assert isinstance(first["amount"], str)
    assert len(first["source_sha256"]) == 64
    assert first["dimensions"]["vendor"] == "A&B Cloud"
    assert first["description"] == "Subscription billing (actual)"
    unknown = api["client"].get(
        f"/api/v1/workspaces/demo/snapshots/{_snapshot(api)}/evidence",
        params={"cell_key": "does-not-exist"},
    )
    assert unknown.status_code == 404


def test_evidence_resolves_an_aggregate_pnl_cell_to_the_stored_side(api: dict[str, Any]) -> None:
    evidence = _get(
        api,
        f"/snapshots/{_snapshot(api)}/evidence",
        cell_key="2026-11:leaf:REV-SUB",
    )["evidence"]
    assert evidence["cell"]["cell_key"] == "2026-11:leaf:REV-SUB:actual"
    assert evidence["cell"]["value"] == "34100"
    assert evidence["row_count"] == 3
    assert {row["dataset"] for row in evidence["rows"]} == {"actual", "budget"}
    assert evidence["evidence_available"] is True


def test_data_quality_counts(api: dict[str, Any]) -> None:
    quality = _get(api, f"/snapshots/{_snapshot(api)}/data-quality", period="2026-11")["quality"]
    assert quality["counts"] == {"rows_read": 303, "accepted": 303, "warning": 0, "blocked": 0}
    assert quality["counts_complete"] is True
    assert quality["zero_is_measured"] is True
    assert {row["dataset"] for row in quality["datasets"]} == {"actual", "budget"}


def test_recompute_matches(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    response = client.post(
        f"/api/v1/workspaces/demo/snapshots/{_snapshot(api)}/recompute",
        headers=api["headers"],
    )
    assert response.status_code == 200, response.text
    recon = response.json()["recompute"]
    assert recon["status"] == "match"
    assert recon["matches"] is True
    assert recon["stored_digest"] == recon["recomputed_digest"]


def test_report_downloads_are_safe(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    for report_format in (
        "html",
        "markdown",
        "variance_csv",
        "claim_ledger_csv",
        "data_quality_csv",
    ):
        response = client.get(
            f"/api/v1/workspaces/demo/snapshots/{_snapshot(api)}/report",
            params={"period": "2026-11", "format": report_format},
        )
        assert response.status_code == 200, response.text
        assert "attachment" in response.headers["content-disposition"]
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "no-store" in response.headers["cache-control"]
        if report_format == "html":
            assert "<script" not in response.text.lower()
            assert "default-src 'none'" in response.headers["content-security-policy"]


def test_verified_agent_run_and_audit(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    response = client.post(
        "/api/v1/workspaces/demo/agent/runs",
        json={
            "question": "How did revenue perform against budget?",
            "snapshot_id": _snapshot(api),
            "provider": "scripted",
        },
        headers=api["headers"],
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["provider"]["mode"] == "simulated"
    assert payload["response"]["counts"]["verified"] == 1
    fact = payload["response"]["verified_facts"][0]
    assert fact["text"].startswith("Subscription revenue")
    assert fact["value"] == "4100"
    assert "pnl:leaf" not in fact["text"]
    assert payload["budget"]["model_calls"] == 2
    runs = client.get("/api/v1/workspaces/demo/agent/runs").json()["runs"]
    assert any(run["run_id"] == payload["run_id"] for run in runs)


def test_unsupported_scripted_question_is_transparent(api: dict[str, Any]) -> None:
    response = api["client"].post(
        "/api/v1/workspaces/demo/agent/runs",
        json={"question": "Predict next quarter revenue", "snapshot_id": _snapshot(api)},
        headers=api["headers"],
    )
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "E_SCRIPTED_QUESTION_UNSUPPORTED"
    assert len(error["detail"]["suggestions"]) == 7


def test_live_provider_is_refused_without_a_request(api: dict[str, Any]) -> None:
    response = api["client"].post(
        "/api/v1/workspaces/demo/agent/runs",
        json={
            "question": "How did revenue perform against budget?",
            "snapshot_id": _snapshot(api),
            "provider": "nebius",
        },
        headers=api["headers"],
    )
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "E_LIVE_PROVIDER_DISABLED"


def test_claim_ledger_and_human_review_preserve_original_status(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    ledger = client.get("/api/v1/workspaces/demo/claims").json()
    entries = {row["claim_id"]: row for row in ledger["claims"]}
    verified = entries["demo-correct"]
    assert verified["original_status"] == "verified"
    assert verified["verified_statement"].startswith("Subscription revenue")
    annotated = entries["demo-human-annotation"]
    assert annotated["original_status"] == "unsupported"
    assert annotated["effective_status"] == "human_annotated"

    review = client.post(
        "/api/v1/workspaces/demo/claims/demo-extra-prose-amount/reviews",
        json={"decision": "annotate", "reason": "Reviewed for the owner pack."},
        headers=api["headers"],
    )
    assert review.status_code == 201, review.text
    body = review.json()["review"]
    assert body["original_status"] == "unsupported"
    assert body["effective_status"] == "human_annotated"
    assert body["decision"] == "annotate"


def test_cancel_is_reported_as_unsupported(api: dict[str, Any]) -> None:
    response = api["client"].post(
        "/api/v1/workspaces/demo/agent/runs/run-nothing/cancel",
        headers=api["headers"],
    )
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "E_CANCEL_UNSUPPORTED"


def test_create_workspace_from_a_chart_document(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    chart = {
        "workspace_id": "custom",
        "name": "Custom analyst workspace",
        "currency": "EUR",
        "fiscal_year_start_month": 1,
        "model_version": "0.6.0",
        "periods": ["2026-01", "2026-02"],
        "accounts": [
            {
                "id": "acc_rev",
                "code": "REV-001",
                "name": "Revenue",
                "type": "revenue",
                "ordinal": 10,
            },
            {
                "id": "acc_cogs",
                "code": "COGS-001",
                "name": "Cost of sales",
                "type": "cogs",
                "ordinal": 20,
            },
            {
                "id": "acc_opex",
                "code": "OPX-001",
                "name": "Operating expenses",
                "type": "opex",
                "category": "people",
                "ordinal": 30,
            },
            {
                "id": "acc_gp",
                "code": "GP-001",
                "name": "Gross profit",
                "type": "gross_profit",
                "derived": True,
                "ordinal": 90,
            },
        ],
    }
    created = client.post("/api/v1/workspaces", json=chart, headers=api["headers"])
    assert created.status_code == 201, created.text
    assert created.json()["workspace_id"] == "custom"
    detail = client.get("/api/v1/workspaces/custom").json()["workspace"]
    assert detail["name"] == "Custom analyst workspace"
    assert [account["code"] for account in detail["accounts"]] == [
        "REV-001",
        "COGS-001",
        "OPX-001",
        "GP-001",
    ]
    assert detail["periods"] == ["2026-01", "2026-02"]


def test_decomposition_endpoint_reports_supported_effects(api: dict[str, Any]) -> None:
    decomposition = _get(
        api,
        f"/snapshots/{_snapshot(api)}/decomposition",
        period="2026-11",
        account="REV-SUB",
    )["decomposition"]
    assert decomposition["account_code"] == "REV-SUB"
    assert decomposition["has_drivers"] is True
    assert decomposition["total_variance"] == "4100"
    assert decomposition["rate_variance"] == "1100"
    assert decomposition["unexplained"] is not None
    assert decomposition["rounding_residual"] is not None


def test_claim_verification_endpoint_matches_the_ledger(api: dict[str, Any]) -> None:
    claim = {
        "claim_id": "api-verify-1",
        "claim_type": "fact",
        "text": "Subscription revenue variance was EUR 4,100.00 favourable.",
        "value": "4100",
        "metric_identity": "pnl:leaf:REV-SUB:2026-11",
        "account": "REV-SUB",
        "period": "2026-11",
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": ["2026-11:leaf:REV-SUB:variance"], "row_ids": []},
    }
    response = api["client"].post(
        "/api/v1/workspaces/demo/claims/verify",
        json={"snapshot_id": _snapshot(api), "claims": [claim]},
        headers=api["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()["verification"]
    assert body["authenticated"] is True
    assert body["verified_count"] == 1
    assert body["verdicts"][0]["status"] == "verified"


def test_claim_verification_rejects_a_fabricated_value(api: dict[str, Any]) -> None:
    claim = {
        "claim_id": "api-verify-2",
        "claim_type": "fact",
        "text": "Subscription revenue variance was EUR 9,999.00.",
        "value": "9999",
        "metric_identity": "pnl:leaf:REV-SUB:2026-11",
        "account": "REV-SUB",
        "period": "2026-11",
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": ["2026-11:leaf:REV-SUB:variance"], "row_ids": []},
    }
    response = api["client"].post(
        "/api/v1/workspaces/demo/claims/verify",
        json={"snapshot_id": _snapshot(api), "claims": [claim]},
        headers=api["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()["verification"]
    assert body["verified_count"] == 0
    assert body["verdicts"][0]["status"] == "unsupported"
    assert "value_mismatch" in body["verdicts"][0]["reasons"]


def test_api_report_is_byte_identical_to_the_demo_exporter(tmp_path: Path) -> None:
    """AC-16.2: the API download equals the deterministic demo/CLI exporter."""
    mappings = Path(__file__).resolve().parents[3] / "mappings"
    cfg = ApiConfig(workspace_root=tmp_path / "root", mappings_dir=mappings)
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/session").json()["token"]
        headers = {"X-FinAgentOS-Token": token}
        workspace = client.post(
            "/api/v1/workspaces/demo", json={"workspace_id": "demo"}, headers=headers
        ).json()["workspace"]
        snapshot_id = workspace["snapshots"][0]["snapshot_id"]
        title = "Northwind Analytics — November 2026 management report"
        response = client.get(
            f"/api/v1/workspaces/demo/snapshots/{snapshot_id}/report",
            params={"period": "2026-11", "format": "html", "title": title},
        )
        assert response.status_code == 200, response.text
        exported = (tmp_path / "root" / "demo" / "reports" / "management-report.html").read_text(
            encoding="utf-8"
        )
        assert response.text == exported
        assert "<script" not in response.text.lower()
