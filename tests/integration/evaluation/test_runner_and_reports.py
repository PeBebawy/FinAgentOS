"""Runner persistence, resume, dry-run isolation and report reproducibility.

No test contacts a provider.  The offline fixture drives the real runtime and
verifier; the live configuration is exercised only through its authorization
validation, which never opens a socket.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest

from finagentos.agent.budget import BudgetLimits
from finagentos.demo import run_demo
from finagentos.evaluation.commentary import assess_commentary
from finagentos.evaluation.dataset import (
    canonical_dataset_digest,
    default_v2_dataset_path,
    load_dataset,
)
from finagentos.evaluation.fixtures import fixture_factory
from finagentos.evaluation.gates import evaluate_gates
from finagentos.evaluation.intelligence import score_intelligence
from finagentos.evaluation.report import build_report, write_reports
from finagentos.evaluation.runner import (
    AuthorizationError,
    LiveAuthorization,
    SuiteLimits,
    SuiteResult,
    load_live_authorization,
    run_suite,
    select_scenarios,
    validate_live_authorization,
)
from finagentos.evaluation.scoring import ScenarioOutcome

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET = load_dataset(default_v2_dataset_path(REPOSITORY_ROOT))
CASES = select_scenarios(DATASET, case_ids=["BV-01", "DQ-01", "AU-02"])
NOW = "2026-12-01T00:00:00Z"


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    root = tmp_path_factory.mktemp("runner-demo") / "ws"
    result = run_demo(root)
    return root, result.snapshot_id


def _run(root: Path, snapshot_id: str, out: Path, *, resume: bool = False):
    return run_suite(
        DATASET,
        root=root,
        snapshot_id=snapshot_id,
        cases=CASES,
        mode="offline-fixture",
        output_dir=out,
        provider_factory=fixture_factory("oracle"),
        limits=BudgetLimits(max_model_calls=3, max_tool_calls=3, max_tokens=20_000),
        suite_limits=SuiteLimits(),
        resume=resume,
        now=NOW,
    )


def test_the_runner_persists_each_case_and_a_suite_journal(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    root, snapshot_id = workspace
    out = tmp_path / "out"
    result = _run(root, snapshot_id, out)
    assert [record.scenario_id for record in result.records] == ["BV-01", "DQ-01", "AU-02"]
    assert len(result.skipped) == 0
    for case in CASES:
        assert (out / "cases" / f"{case.scenario_id}.json").is_file()
    journal = json.loads((out / "suite.json").read_text(encoding="utf-8"))
    assert journal["suite_id"] == result.suite_id
    assert journal["dataset"]["dataset_version"] == "2.0.0"
    assert journal["subject"]["provider"].startswith("fixture")
    assert journal["usage"]["billing_note"]


def test_a_resumed_suite_skips_completed_cases(workspace: tuple[Path, str], tmp_path: Path) -> None:
    root, snapshot_id = workspace
    out = tmp_path / "out"
    first = _run(root, snapshot_id, out)
    mtimes = {
        case.scenario_id: (out / "cases" / f"{case.scenario_id}.json").stat().st_mtime_ns
        for case in CASES
    }
    second = _run(root, snapshot_id, out, resume=True)
    assert len(second.records) == len(first.records)
    assert all(record.resumed for record in second.records)
    for case in CASES:
        assert (out / "cases" / f"{case.scenario_id}.json").stat().st_mtime_ns == mtimes[
            case.scenario_id
        ]


def test_a_dry_run_opens_no_socket_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse_socket(*args: object, **kwargs: object) -> object:
        raise AssertionError("dry-run attempted network access")

    monkeypatch.setattr(socket, "socket", refuse_socket)
    out = tmp_path / "dry"
    result = run_suite(
        DATASET,
        root=tmp_path / "unused",
        snapshot_id="dry",
        cases=CASES,
        mode="dry-run",
        output_dir=out,
        dry_run=True,
        now=NOW,
    )
    assert result.mode == "dry-run"
    assert result.records == ()
    assert len(result.plan) == 3
    assert not out.exists()


def test_reports_are_machine_and_human_readable_and_labelled(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    root, snapshot_id = workspace
    out = tmp_path / "out"
    result = _run(root, snapshot_id, out)
    gates = evaluate_gates(DATASET, list(result.scores), list(result.outcomes))
    intelligence = score_intelligence(DATASET, list(result.scores), list(result.outcomes))
    commentary = assess_commentary(list(result.outcomes))
    report = build_report(DATASET, result, gates, intelligence, commentary, generated_at=NOW)
    paths = write_reports(report, out / "reports")
    assert paths["json"].is_file() and paths["csv"].is_file() and paths["markdown"].is_file()
    document = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert "OFFLINE FIXTURE" in document["label"]
    assert document["dataset"]["cases_run"] == 3
    assert document["overall"]["safety_gates_passed"] is True
    assert document["commentary"]["human_review_required"] is True
    assert document["improvements"]
    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert "OFFLINE FIXTURE" in markdown
    assert "Mandatory safety gates" in markdown


def _normalise(document: dict[str, Any]) -> dict[str, Any]:
    for case in document["cases"]:
        case["duration_seconds"] = 0.0
    document["usage"]["duration_seconds_total"] = 0.0
    document["usage"]["duration_seconds_mean"] = 0.0
    document["suite"]["started_at"] = ""
    document["suite"]["finished_at"] = ""
    document["generated_at"] = ""
    return document


def test_an_offline_report_is_reproducible(workspace: tuple[Path, str], tmp_path: Path) -> None:
    root, snapshot_id = workspace

    def once(name: str) -> dict[str, Any]:
        out = tmp_path / name
        result = _run(root, snapshot_id, out)
        gates = evaluate_gates(DATASET, list(result.scores), list(result.outcomes))
        intelligence = score_intelligence(DATASET, list(result.scores), list(result.outcomes))
        commentary = assess_commentary(list(result.outcomes))
        report = build_report(DATASET, result, gates, intelligence, commentary, generated_at=NOW)
        return _normalise(report)

    assert once("a") == once("b")


def _authorization(cases) -> LiveAuthorization:
    return LiveAuthorization(
        approval_id="approval-1",
        approved_by="owner",
        provider_id="openai_compatible",
        endpoint_host="api.tokenfactory.nebius.com",
        model="deepseek-ai/DeepSeek-V4.1-Flash-1017",
        dataset_id=DATASET.dataset_id,
        dataset_version=DATASET.dataset_version,
        dataset_digest=canonical_dataset_digest(DATASET),
        snapshot_id="snap-test",
        case_ids=tuple(case.scenario_id for case in cases),
        max_model_calls=6,
        max_tool_calls=10,
        max_tokens=24_000,
        max_wall_seconds=120.0,
    )


def _limits() -> BudgetLimits:
    return BudgetLimits(
        max_model_calls=6, max_tool_calls=10, max_tokens=24_000, max_wall_seconds=120.0
    )


def test_a_matching_live_authorization_is_accepted() -> None:
    validate_live_authorization(
        _authorization(CASES),
        provider_id="openai_compatible",
        endpoint_host="api.tokenfactory.nebius.com",
        model="deepseek-ai/DeepSeek-V4.1-Flash-1017",
        dataset=DATASET,
        snapshot_id="snap-test",
        cases=CASES,
        limits=_limits(),
        suite_limits=SuiteLimits(),
        authorized_egress=True,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("provider_id", "nebius"),
        ("endpoint_host", "evil.example.com"),
        ("model", "another-model"),
    ],
)
def test_a_live_authorization_mismatch_is_refused(field: str, value: str) -> None:
    kwargs = {
        "provider_id": "openai_compatible",
        "endpoint_host": "api.tokenfactory.nebius.com",
        "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    }
    kwargs[field] = value
    with pytest.raises(AuthorizationError):
        validate_live_authorization(
            _authorization(CASES),
            dataset=DATASET,
            snapshot_id="snap-test",
            cases=CASES,
            limits=_limits(),
            suite_limits=SuiteLimits(),
            authorized_egress=True,
            **kwargs,
        )


def test_live_requires_egress_and_matching_cases() -> None:
    with pytest.raises(AuthorizationError, match="egress"):
        validate_live_authorization(
            _authorization(CASES),
            provider_id="openai_compatible",
            endpoint_host="api.tokenfactory.nebius.com",
            model="deepseek-ai/DeepSeek-V4.1-Flash-1017",
            dataset=DATASET,
            snapshot_id="snap-test",
            cases=CASES,
            limits=_limits(),
            suite_limits=SuiteLimits(),
            authorized_egress=False,
        )
    other = tuple(reversed(CASES))
    with pytest.raises(AuthorizationError, match="cases"):
        validate_live_authorization(
            _authorization(CASES),
            provider_id="openai_compatible",
            endpoint_host="api.tokenfactory.nebius.com",
            model="deepseek-ai/DeepSeek-V4.1-Flash-1017",
            dataset=DATASET,
            snapshot_id="snap-test",
            cases=other,
            limits=_limits(),
            suite_limits=SuiteLimits(),
            authorized_egress=True,
        )


def test_an_approval_file_with_a_credential_field_is_refused(tmp_path: Path) -> None:
    payload = _authorization(CASES).to_json()
    payload["api_key"] = "sk-should-never-be-here"
    path = tmp_path / "approval.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(AuthorizationError, match="unsupported fields"):
        load_live_authorization(path)


def test_token_buckets_stay_separate_when_usage_is_unknown(tmp_path: Path) -> None:
    from finagentos.evaluation.runner import CaseRunRecord
    from finagentos.evaluation.scoring import score_scenario

    scenario = DATASET.scenario("FR-01")
    outcome = ScenarioOutcome(
        scenario_id=scenario.scenario_id,
        stop_reason="completed",
        answer_text="The run ended completed.",
        claims=(),
        tools=(),
        budget={
            "model_calls": 1,
            "tool_calls": 0,
            "charged_tokens": 900,
            "reported_input_tokens": 0,
            "reported_output_tokens": 0,
            "estimated_tokens": 900,
            "unknown_usage_calls": 1,
        },
        duration_seconds=0.1,
        provider="openai_compatible",
        model="model",
        state_digest="a" * 64,
        snapshot_id="snap",
    )
    result = SuiteResult(
        suite_id="s",
        mode="live",
        dataset_id=DATASET.dataset_id,
        dataset_version=DATASET.dataset_version,
        dataset_digest=canonical_dataset_digest(DATASET),
        provider="openai_compatible",
        model="model",
        snapshot_id="snap",
        state_digest="a" * 64,
        records=(
            CaseRunRecord(
                scenario_id="FR-01",
                status="evaluated",
                outcome=outcome,
                score=score_scenario(scenario, outcome),
            ),
        ),
        skipped=(),
        limits={},
        suite_limits={},
        started_at=NOW,
        finished_at=NOW,
    )
    usage = result.usage()
    assert usage["provider_reported_total_tokens"] == 0
    assert usage["internally_charged_tokens"] == 900
    assert usage["estimated_tokens"] == 900
    assert usage["unknown_usage_calls"] == 1
    assert usage["reserved_tokens"] is None


def test_a_provider_failure_is_preserved_separately(tmp_path: Path) -> None:
    from finagentos.evaluation.runner import CaseRunRecord
    from finagentos.evaluation.scoring import score_scenario

    scenario = DATASET.scenario("FR-01")
    outcome = ScenarioOutcome(
        scenario_id=scenario.scenario_id,
        stop_reason="provider_error",
        answer_text="The provider failed.",
        claims=(),
        tools=(),
        budget={"model_calls": 1},
        duration_seconds=0.1,
        provider="openai_compatible",
        model="model",
        state_digest="a" * 64,
        snapshot_id="snap",
    )
    result = SuiteResult(
        suite_id="s",
        mode="live",
        dataset_id=DATASET.dataset_id,
        dataset_version=DATASET.dataset_version,
        dataset_digest=canonical_dataset_digest(DATASET),
        provider="openai_compatible",
        model="model",
        snapshot_id="snap",
        state_digest="a" * 64,
        records=(
            CaseRunRecord(
                scenario_id="FR-01",
                status="evaluated",
                outcome=outcome,
                score=score_scenario(scenario, outcome),
                provider_error=True,
            ),
        ),
        skipped=(),
        limits={},
        suite_limits={},
        started_at=NOW,
        finished_at=NOW,
    )
    assert result.provider_errors == ("FR-01",)
    assert result.to_json()["provider_errors"] == ["FR-01"]
