"""B8 CLI workflow, envelope, exit-code and demo tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from finagentos.cli.main import main


def _run(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def demo_ws(tmp_path: Path, capsys):
    root = tmp_path / "demo"
    code, out, err = _run(capsys, ["demo", "--workspace", str(root), "--format", "json"])
    assert code == 0, err
    envelope = json.loads(out)
    return root, envelope["data"]


def test_demo_runs_through_the_cli_and_writes_every_format(demo_ws) -> None:
    _root, data = demo_ws
    assert data["recompute"] == "match"
    assert data["snapshot_id"].startswith("snap-2026-11-")
    for path in data["files"]:
        assert Path(path).exists(), path
    html = Path(data["files"][0]).read_text(encoding="utf-8")
    markdown = Path(data["files"][1]).read_text(encoding="utf-8")
    assert "Verified financial facts" in html
    assert "Verified financial facts" in markdown
    assert "AI narration unavailable" not in html  # no AI section is emitted at all


def test_demo_is_deterministic_across_fresh_workspaces(tmp_path, capsys) -> None:
    outputs = []
    for name in ("first", "second"):
        root = tmp_path / name
        code, out, err = _run(capsys, ["demo", "--workspace", str(root), "--format", "json"])
        assert code == 0, err
        data = json.loads(out)["data"]
        outputs.append(
            (
                data["snapshot_id"],
                data["state_digest"],
                Path(data["files"][0]).read_bytes(),
                Path(data["files"][1]).read_bytes(),
                Path(data["files"][2]).read_bytes(),
            )
        )
    assert outputs[0] == outputs[1]


def test_every_command_emits_the_schema_versioned_envelope(demo_ws, capsys) -> None:
    root, data = demo_ws
    base = ["--workspace", str(root), "--format", "json"]
    selection = [
        "--period",
        "2026-11",
        "--actual-batch",
        "demo-actual",
        "--budget-batch",
        "demo-budget",
    ]
    commands = [
        ["version"],
        ["workspace", "show"],
        ["workspace", "validate"],
        ["pnl", *selection],
        ["variance", *selection],
        ["data-quality", *selection],
        ["drivers", "ranking", *selection],
        ["drivers", "decomposition", *selection, "--account", "COGS-HOST"],
        ["verify", "recompute", "--snapshot", data["snapshot_id"]],
    ]
    for command in commands:
        code, out, err = _run(capsys, [*command, *base])
        assert code == 0, (command, err)
        envelope = json.loads(out)
        assert envelope["schema_version"] == "1.0.0"
        assert envelope["command"]
        assert "data" in envelope


def test_verify_claims_records_and_reports_expected_statuses(demo_ws, capsys) -> None:
    root, data = demo_ws
    claims = root / "demo_sources" / "claims.json"
    code, out, err = _run(
        capsys,
        [
            "verify",
            "claims",
            "--workspace",
            str(root),
            "--snapshot",
            data["snapshot_id"],
            "--input",
            str(claims),
            "--record",
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    verdicts = {item["claim_id"]: item for item in json.loads(out)["data"]["verdicts"]}
    assert verdicts["demo-correct"] == {
        "claim_id": "demo-correct",
        "status": "verified",
        "reasons": [],
    }
    assert verdicts["demo-wrong-number"]["status"] == "unsupported"
    assert verdicts["demo-wrong-number"]["reasons"] == ["value_mismatch"]
    assert verdicts["demo-zero-budget"]["status"] == "unverifiable"


def test_verify_claims_strict_exits_two_on_unsupported(demo_ws, capsys, tmp_path) -> None:
    root, data = demo_ws
    single = tmp_path / "one-claim.json"
    single.write_text(
        json.dumps(
            [
                {
                    "claim_id": "bad",
                    "claim_type": "fact",
                    "text": "Subscription revenue variance was EUR 9,999.00.",
                    "value": "9999.00",
                    "metric_identity": "pnl:leaf:REV-SUB:2026-11",
                    "account": "REV-SUB",
                    "period": "2026-11",
                    "currency": "EUR",
                    "unit": {"kind": "currency", "scale": 0},
                    "comparison_basis": "budget_vs_actual",
                    "direction": "favourable",
                    "evidence": {"cell_ids": ["2026-11:leaf:REV-SUB:variance"], "row_ids": []},
                }
            ]
        ),
        encoding="utf-8",
    )
    code, out, _err = _run(
        capsys,
        [
            "verify",
            "claims",
            "--workspace",
            str(root),
            "--snapshot",
            data["snapshot_id"],
            "--input",
            str(single),
            "--strict",
        ],
    )
    assert code == 2
    assert "unsupported" in out


def test_export_writes_markdown_and_html_from_the_same_report(demo_ws, capsys) -> None:
    root, data = demo_ws
    selection = [
        "--workspace",
        str(root),
        "--period",
        "2026-11",
        "--snapshot",
        data["snapshot_id"],
        "--actual-batch",
        "demo-actual",
        "--budget-batch",
        "demo-budget",
    ]
    for fmt, name in (("markdown", "management-report.md"), ("html", "management-report.html")):
        out_dir = root / f"export-{fmt}"
        code, _out, err = _run(
            capsys, ["export", *selection, "--export-format", fmt, "--out", str(out_dir)]
        )
        assert code == 0, err
        assert (out_dir / name).exists()
    md = (root / "export-markdown" / "management-report.md").read_text(encoding="utf-8")
    html = (root / "export-html" / "management-report.html").read_text(encoding="utf-8")
    assert "4,100.00" in md and "4,100.00" in html


def test_usage_error_has_exit_three_and_stable_envelope(capsys) -> None:
    code, out, _err = _run(capsys, ["pnl", "--period", "2026-11", "--format", "json"])
    assert code == 3
    assert "E_USAGE" in out
    payload = json.loads(out)
    assert payload["error"]["code"] == "E_USAGE"


def test_unknown_workspace_is_a_usage_error(capsys, tmp_path) -> None:
    code, _out, err = _run(capsys, ["workspace", "show", "--workspace", str(tmp_path / "missing")])
    assert code == 3
    assert "does not exist" in err


def test_invalid_input_is_a_validation_failure(demo_ws, capsys) -> None:
    root, _ = demo_ws
    code, _out, err = _run(
        capsys,
        [
            "pnl",
            "--workspace",
            str(root),
            "--period",
            "2026-13",
            "--actual-batch",
            "demo-actual",
            "--budget-batch",
            "demo-budget",
        ],
    )
    assert code == 1
    assert "error:" in err


def test_tampered_snapshot_recompute_exits_nonzero(demo_ws, capsys) -> None:
    root, data = demo_ws
    cells = root / "snapshots" / data["snapshot_id"] / "cells.jsonl"
    cells.write_text("{}\n", encoding="utf-8")
    code, out, _err = _run(
        capsys,
        ["verify", "recompute", "--workspace", str(root), "--snapshot", data["snapshot_id"]],
    )
    assert code == 1
    assert "invalid_snapshot_artifact" in out


def test_review_action_never_produces_verified(demo_ws, capsys) -> None:
    root, _data = demo_ws
    code, out, err = _run(
        capsys,
        [
            "review",
            "annotate",
            "--workspace",
            str(root),
            "--claim",
            "demo-wrong-number",
            "--reason",
            "Accepted for commentary only",
            "--format",
            "json",
        ],
    )
    assert code == 0, err
    payload = json.loads(out)["data"]
    assert payload["original_status"] == "unsupported"
    assert payload["status"] == "human_annotated"
