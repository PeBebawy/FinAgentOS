"""FR-19 CLI: export a budget workbook, import a validated modification."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

from finagentos.cli.main import main


def _run(argv: list[str]) -> tuple[int, dict[str, object]]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(argv)
    return code, json.loads(buffer.getvalue())


def test_cli_budget_round_trip(import_api: dict[str, object], tmp_path: Path) -> None:
    api = import_api
    root = Path(api["root"])  # type: ignore[arg-type]
    snapshot_id = str(api["snapshot_id"])
    workspace = str(root / "imports")
    book = tmp_path / "cli-budget.xlsx"
    common = ["--workspace", workspace, "--format", "json"]
    code, envelope = _run(
        [
            "budget-export",
            *common,
            "--snapshot-id",
            snapshot_id,
            "--start",
            "2026-11",
            "--end",
            "2026-11",
            "--out",
            str(book),
        ]
    )
    assert code == 0, envelope
    assert envelope["command"] == "budget-export"
    assert book.is_file()

    code, envelope = _run(
        [
            "budget-import",
            *common,
            "--snapshot-id",
            snapshot_id,
            "--file",
            str(book),
            "--start",
            "2026-11",
            "--end",
            "2026-11",
            "--batch-id",
            "cli-budget",
            "--csv-out",
            str(tmp_path / "cli-budget.csv"),
        ]
    )
    assert code == 0, envelope
    data = envelope["data"]
    assert isinstance(data, dict)
    assert data["committed"] is True
    assert data["batch_id"] == "cli-budget"
    assert data["proposal"]["row_count"] >= 1
