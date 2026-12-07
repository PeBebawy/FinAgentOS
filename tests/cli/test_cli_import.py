"""B8 workspace/import CLI tests using the committed mappings and demo data."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from finagentos.cli.main import main
from finagentos.demo import company
from finagentos.demo.workflow import _COLUMNS


def _run(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _chart_payload() -> dict[str, object]:
    chart = company.chart_definition()
    return {
        "schema_version": "1.0.0",
        "name": chart.name,
        "currency": chart.currency.code,
        "fiscal_year_start_month": chart.fiscal_year_start_month,
        "model_version": chart.model_version,
        "periods": [period.key for period in chart.periods],
        "accounts": [
            {
                "id": declared.id,
                "code": declared.account.code,
                "name": declared.account.name,
                "type": declared.account.account_type.value,
                "category": None
                if declared.account.category is None
                else declared.account.category.value,
                "derived": declared.account.derived,
                "ordinal": declared.account.ordinal,
            }
            for declared in chart.accounts
        ],
    }


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in _COLUMNS})


def test_workspace_create_import_validate_and_compute(tmp_path, capsys) -> None:
    root = tmp_path / "ws"
    chart_path = tmp_path / "chart.json"
    chart_path.write_text(json.dumps(_chart_payload()), encoding="utf-8")
    code, out, err = _run(
        capsys,
        [
            "workspace",
            "create",
            "--path",
            str(root),
            "--chart",
            str(chart_path),
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    created = json.loads(out)["data"]
    assert created["accounts"] == 11
    assert created["currency"] == "EUR"

    actual_path = tmp_path / "actuals.csv"
    budget_path = tmp_path / "budget.csv"
    _write_rows(actual_path, company.rows_for(kind="actual"))
    _write_rows(budget_path, company.rows_for(kind="budget"))

    code, out, err = _run(
        capsys,
        [
            "actuals",
            "--workspace",
            str(root),
            "--file",
            str(actual_path),
            "--mapping",
            "mappings/actuals_csv_1.0.0.json",
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    actual_batch = json.loads(out)["data"]["batch_id"]
    code, out, err = _run(
        capsys,
        [
            "budget",
            "--workspace",
            str(root),
            "--file",
            str(budget_path),
            "--mapping",
            "mappings/budget_csv_1.0.0.json",
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    budget_batch = json.loads(out)["data"]["batch_id"]

    code, out, err = _run(
        capsys, ["validate", "--workspace", str(root), "--batch", actual_batch, "--format", "json"]
    )
    assert code == 0, err
    assert json.loads(out)["data"]["accepted"] > 0

    code, out, err = _run(
        capsys,
        [
            "compute",
            "--workspace",
            str(root),
            "--period",
            "2026-11",
            "--actual-batch",
            actual_batch,
            "--budget-batch",
            budget_batch,
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    data = json.loads(out)["data"]
    assert data["created"] is True
    assert data["cells"] > 50

    code, out, err = _run(
        capsys,
        [
            "verify",
            "recompute",
            "--workspace",
            str(root),
            "--snapshot",
            data["snapshot_id"],
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    assert json.loads(out)["data"]["status"] == "match"


def test_import_with_wrong_mapping_kind_is_a_usage_error(tmp_path, capsys) -> None:
    root = tmp_path / "ws"
    chart_path = tmp_path / "chart.json"
    chart_path.write_text(json.dumps(_chart_payload()), encoding="utf-8")
    assert (
        _run(capsys, ["workspace", "create", "--path", str(root), "--chart", str(chart_path)])[0]
        == 0
    )
    source = tmp_path / "actuals.csv"
    _write_rows(source, company.rows_for(kind="actual"))
    code, _out, err = _run(
        capsys,
        [
            "actuals",
            "--workspace",
            str(root),
            "--file",
            str(source),
            "--mapping",
            "mappings/budget_csv_1.0.0.json",
        ],
    )
    assert code == 3
    assert "declares kind" in err


def test_duplicate_import_is_a_validation_failure(tmp_path, capsys) -> None:
    root = tmp_path / "ws"
    chart_path = tmp_path / "chart.json"
    chart_path.write_text(json.dumps(_chart_payload()), encoding="utf-8")
    assert (
        _run(capsys, ["workspace", "create", "--path", str(root), "--chart", str(chart_path)])[0]
        == 0
    )
    source = tmp_path / "actuals.csv"
    _write_rows(source, company.rows_for(kind="actual"))
    args = [
        "actuals",
        "--workspace",
        str(root),
        "--file",
        str(source),
        "--mapping",
        "mappings/actuals_csv_1.0.0.json",
    ]
    assert _run(capsys, args)[0] == 0
    code, _out, err = _run(capsys, args)
    assert code == 1
    assert "already imported" in err
