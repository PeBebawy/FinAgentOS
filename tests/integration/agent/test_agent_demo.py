"""B10 offline demonstration: seven scripted questions, labelled simulated."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

from finagentos.cli.main import main
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_read_only_workspace
from finagentos.demo import run_agent_demo


def test_agent_demo_covers_every_documented_question(tmp_path: Path) -> None:
    result = run_agent_demo(tmp_path / "ws")
    json.dumps(result.to_json())  # canonical JSON serialisable
    assert len(result.scenarios) == 7
    keys = [scenario.key for scenario in result.scenarios]
    assert keys == [
        "q1-revenue-vs-budget",
        "q2-largest-contributors",
        "q3-gross-margin",
        "q4-rate-volume",
        "q5-source-evidence",
        "q6-missing-values",
        "q7-fabricated-claim",
    ]
    by_key = {scenario.key: scenario for scenario in result.scenarios}
    assert by_key["q1-revenue-vs-budget"].verified_facts
    assert by_key["q2-largest-contributors"].verified_facts
    assert by_key["q3-gross-margin"].verified_facts
    assert by_key["q4-rate-volume"].verified_facts
    assert by_key["q7-fabricated-claim"].unsupported_claims == (
        ("agent-q7-wrong", ("value_mismatch",)),
    )
    assert all(scenario.stop_reason == "completed" for scenario in result.scenarios)
    assert all(scenario.tool_summaries for scenario in result.scenarios)
    assert "simulated" in json.dumps(result.to_json()).lower()
    for path in result.audit_paths:
        assert path.exists()
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["stop_reason"] == "completed"
        assert payload["containment"]["executed_violations"] == 0


def test_agent_demo_persists_verified_claims_once(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    run_agent_demo(root)
    workspace = open_read_only_workspace(root)
    try:
        reader = WorkspaceReader(workspace)
        before = {record.id for record in reader.claims()}
    finally:
        reader.close()
        workspace.close()
    assert "agent-q1-variance" in before
    assert "agent-q7-wrong" in before

    # A second demonstration run is idempotent and never overwrites history.
    run_agent_demo(root)
    workspace = open_read_only_workspace(root)
    try:
        reader = WorkspaceReader(workspace)
        after = {record.id for record in reader.claims()}
    finally:
        reader.close()
        workspace.close()
    assert after == before


def test_cli_agent_demo_emits_json(tmp_path: Path) -> None:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(
            [
                "agent-demo",
                "--path",
                str(tmp_path / "ws"),
                "--format",
                "json",
                "--now",
                "2026-12-01T00:00:00Z",
            ]
        )
    assert code == 0
    envelope = json.loads(buffer.getvalue())
    assert envelope["command"] == "agent-demo"
    payload = envelope["data"]
    assert payload["provider"].startswith("scripted-fake")
    assert len(payload["scenarios"]) == 7
