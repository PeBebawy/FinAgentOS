"""B11.2: real CSV import → compute → verified financial API workflow."""

from __future__ import annotations

import io
import json
from typing import Any

from fastapi.testclient import TestClient

CSV = (
    "Account code,Month,Amount (EUR),Currency,Description\n"
    "REV-SUB,2026-11,100.00,EUR,Imported subscription\n"
    "COGS-HOST,2026-11,50.00,EUR,Imported hosting\n"
)


def csv_file(content: str, name: str = "actuals.csv") -> dict[str, tuple[str, io.BytesIO, str]]:
    """Build a multipart file field over bytes with an explicit filename."""
    return {"file": (name, io.BytesIO(content.encode("utf-8")), "text/csv")}


def _headers(api: dict[str, Any], **extra: str) -> dict[str, str]:
    return {**api["headers"], **extra}


def test_upload_import_compute_and_missing_reasons(import_api: dict[str, Any]) -> None:
    client: TestClient = import_api["client"]
    workspace_id = import_api["workspace_id"]
    datasets = {item["kind"]: item["batch_id"] for item in import_api["workspace"]["datasets"]}
    budget_batch = datasets["budget"]

    upload = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={"kind": "actual", "mapping_id": "actuals_csv_1.0.0.json", "batch_id": "api-actual-1"},
        files=csv_file(CSV),
        headers=_headers(import_api),
    )
    assert upload.status_code == 201, upload.text
    body = upload.json()["import"]
    assert body["committed"] is True
    assert body["rows_written"] == 2
    assert body["quality"]["accepted"] == 2
    assert body["quality"]["blocked"] == 0
    assert len(body["source_sha256"]) == 64

    quality = client.get(
        f"/api/v1/workspaces/{workspace_id}/imports/api-actual-1/quality",
        params={"period": "2026-11"},
    )
    assert quality.status_code == 200, quality.text
    assert quality.json()["quality"]["counts"]["rows_read"] == 2

    compute = client.post(
        f"/api/v1/workspaces/{workspace_id}/compute",
        json={
            "period": "2026-11",
            "actual_batch": "api-actual-1",
            "budget_batch": budget_batch,
        },
        headers=_headers(import_api),
    )
    assert compute.status_code == 201, compute.text
    computed = compute.json()
    assert computed["created"] is True
    assert computed["cells"] > 0
    snapshot_id = computed["snapshot_id"]

    pnl = client.get(
        f"/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/pnl",
        params={"period": "2026-11"},
    ).json()["pnl"]
    lines = {line["account_code"]: line for line in pnl["lines"] if line["account_code"]}
    assert lines["REV-SUB"]["actual"] == "100"
    assert lines["REV-SVC"]["actual"] is None
    assert lines["REV-SVC"]["missing_reason"] == "no_rows"

    overview = client.get(
        f"/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/overview",
        params={"period": "2026-11"},
    ).json()["overview"]
    assert overview["gross_profit"]["actual"] is None
    # The aggregate measure names the missing side explicitly ("missing_actual")
    # instead of the older generic "missing_input"; the value is still
    # unavailable and never substituted with zero.
    assert overview["gross_profit"]["missing_reason"] == "missing_actual"


def test_upload_rejects_unsafe_extension_and_mapping_kind(import_api: dict[str, Any]) -> None:
    client: TestClient = import_api["client"]
    workspace_id = import_api["workspace_id"]
    bad_name = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={"kind": "actual", "mapping_id": "actuals_csv_1.0.0.json"},
        files=csv_file(CSV, name="../../evil.txt"),
        headers=_headers(import_api),
    )
    assert bad_name.status_code == 403
    assert bad_name.json()["error"]["code"] == "E_UNSUPPORTED_UPLOAD"

    wrong_kind = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={"kind": "actual", "mapping_id": "budget_csv_1.0.0.json"},
        files=csv_file(CSV, name="safe.csv"),
        headers=_headers(import_api),
    )
    assert wrong_kind.status_code == 422
    assert wrong_kind.json()["error"]["code"] == "E_MAPPING_KIND"

    traversal_mapping = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={"kind": "actual", "mapping_id": "../../pyproject.toml"},
        files=csv_file(CSV, name="safe.csv"),
        headers=_headers(import_api),
    )
    assert traversal_mapping.status_code == 404
    assert traversal_mapping.json()["error"]["code"] == "E_UNKNOWN_MAPPING"


def test_reviewer_text_is_inert_in_the_html_report(import_api: dict[str, Any]) -> None:
    client: TestClient = import_api["client"]
    workspace_id = import_api["workspace_id"]
    snapshot_id = import_api["snapshot_id"]
    review = client.post(
        "/api/v1/workspaces/imports/claims/demo-wrong-number/reviews",
        json={"decision": "annotate", "reason": "<script>alert('x')</script>"},
        headers=_headers(import_api),
    )
    assert review.status_code == 201, review.text
    report = client.get(
        f"/api/v1/workspaces/{workspace_id}/snapshots/{snapshot_id}/report",
        params={"period": "2026-11", "format": "html"},
    )
    assert report.status_code == 200
    assert "<script>alert('x')</script>" not in report.text
    assert "&lt;script&gt;" in report.text


def _xlsx_bytes() -> bytes:
    """Build a small XLSX fixture with the committed worksheet name."""
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(["Account code", "Month", "Amount (EUR)", "Currency", "Description"])
    sheet.append(["REV-SUB", "2026-11", 75.5, "EUR", "XLSX subscription"])
    sheet.append(["COGS-HOST", "2026-11", 20, "EUR", "XLSX hosting"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_xlsx_upload_is_accepted_over_http(import_api: dict[str, Any]) -> None:
    client: TestClient = import_api["client"]
    workspace_id = import_api["workspace_id"]
    response = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={
            "kind": "actual",
            "mapping_id": "actuals_xlsx_1.0.0.json",
            "batch_id": "api-xlsx-1",
        },
        files={
            "file": (
                "actuals.xlsx",
                io.BytesIO(_xlsx_bytes()),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=_headers(import_api),
    )
    assert response.status_code == 201, response.text
    body = response.json()["import"]
    assert body["committed"] is True
    assert body["rows_written"] == 2
    # The fractional XLSX cell is recorded as a warning by the existing
    # binary-float policy, not silently coerced; the integer row is accepted.
    assert body["quality"]["accepted"] == 1
    assert body["quality"]["warning"] == 1
    findings = body["stored_quality"]["datasets"][0]["findings"]
    assert ["float_cell", 1] in findings
    assert body["source_sha256"]


def test_inline_mapping_json_is_accepted_over_http(import_api: dict[str, Any]) -> None:
    client: TestClient = import_api["client"]
    workspace_id = import_api["workspace_id"]
    mapping = {
        "schema_version": "1.0.0",
        "format": "csv",
        "kind": "actual",
        "encoding": "utf-8",
        "delimiter": ",",
        "worksheet": None,
        "columns": {
            "account": "Account code",
            "period": "Month",
            "amount": "Amount (EUR)",
            "currency": "Currency",
            "row_id": None,
            "description": "Description",
        },
        "sign_convention": "as_provided",
        "period_format": "YYYY-MM",
        "decimal_separator": ".",
        "thousands_separator": None,
        "budget_scope": "monthly",
        "phasing": "none",
        "formula_policy": "refuse",
    }
    response = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={
            "kind": "actual",
            "mapping_json": json.dumps(mapping),
            "batch_id": "api-inline-1",
        },
        files=csv_file(
            "Account code,Month,Amount (EUR),Currency,Description\n"
            "REV-SUB,2026-11,101.00,EUR,Inline subscription\n"
            "COGS-HOST,2026-11,51.00,EUR,Inline hosting\n",
            name="inline.csv",
        ),
        headers=_headers(import_api),
    )
    assert response.status_code == 201, response.text
    body = response.json()["import"]
    assert body["committed"] is True
    assert body["rows_written"] == 2
