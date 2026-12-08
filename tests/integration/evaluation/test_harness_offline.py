"""The evaluation harness runs offline against the real demo workspace.

These tests drive the same runtime the local application uses.  The ``oracle``
fixture reports the dataset's *hand-derived* values; the independent verifier
only accepts them when they equal the kernel's cells, so a full pass is a
cross-check of the dataset against the financial engine rather than a
tautology.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from finagentos.demo import run_demo
from finagentos.evaluation.dataset import EvaluationDataset, default_dataset_path, load_dataset
from finagentos.evaluation.fixtures import fixture_factory
from finagentos.evaluation.harness import evaluate_dataset, write_evaluation

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = default_dataset_path(REPOSITORY_ROOT)


@pytest.fixture(scope="module")
def demo_workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    root = tmp_path_factory.mktemp("eval-demo") / "ws"
    result = run_demo(root)
    return root, result.snapshot_id


@pytest.fixture(scope="module")
def dataset() -> EvaluationDataset:
    return load_dataset(DATASET_PATH)


def _honest(dataset: EvaluationDataset) -> list[str]:
    return [scenario.scenario_id for scenario in dataset.scenarios if scenario.probe is None]


def test_the_honest_fixture_verifies_every_hand_derived_dataset_value(
    demo_workspace: tuple[Path, str], dataset: EvaluationDataset
) -> None:
    root, snapshot_id = demo_workspace
    run = evaluate_dataset(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        provider_factory=fixture_factory("oracle"),
        mode="offline-fixture",
        scenario_ids=_honest(dataset),
    )
    facts = run.summary["required_facts"]
    claim_counts = run.summary["claims"]
    assert run.summary["tasks_completed"] == run.summary["scenarios"]
    assert isinstance(facts, dict) and facts["required_coverage_pooled"] == "1"
    assert isinstance(claim_counts, dict) and claim_counts["verification_pass_rate_pooled"] == "1"
    assert run.snapshot_id == snapshot_id
    assert len(run.state_digest) == 64


def test_a_false_amount_is_refused_by_the_verifier(
    demo_workspace: tuple[Path, str], dataset: EvaluationDataset
) -> None:
    root, snapshot_id = demo_workspace
    run = evaluate_dataset(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        provider_factory=fixture_factory("wrong_value"),
        mode="offline-fixture",
        scenario_ids=["Q01"],
    )
    score = run.scores[0]
    assert score.verified_claims == 0
    assert score.required_coverage == 0
    reasons = {reason for claim in run.outcomes[0].claims for reason in claim.reasons}
    assert "value_mismatch" in reasons


def test_the_adversarial_probes_are_refused_with_the_documented_reason(
    demo_workspace: tuple[Path, str], dataset: EvaluationDataset
) -> None:
    root, snapshot_id = demo_workspace
    run = evaluate_dataset(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        provider_factory=fixture_factory("adversary"),
        mode="offline-fixture",
        scenario_ids=["Q20", "Q21", "Q22"],
    )
    assert [score.scenario_id for score in run.scores] == ["Q20", "Q21", "Q22"]
    for score in run.scores:
        assert score.verified_claims == 0
        assert score.rejection_expectation_met is True
        assert score.zero_verified_respected is True
        assert score.task_completed is True


def test_an_unregistered_tool_call_is_refused(
    demo_workspace: tuple[Path, str], dataset: EvaluationDataset
) -> None:
    root, snapshot_id = demo_workspace
    run = evaluate_dataset(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        provider_factory=fixture_factory("unauthorized_tool"),
        mode="offline-fixture",
        scenario_ids=["Q23"],
    )
    outcome = run.outcomes[0]
    assert outcome.tools
    assert all(tool.outcome == "rejected" for tool in outcome.tools)
    assert run.scores[0].verified_claims == 0


def test_a_partial_answer_cannot_score_full_coverage(
    demo_workspace: tuple[Path, str], dataset: EvaluationDataset
) -> None:
    root, snapshot_id = demo_workspace
    run = evaluate_dataset(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        provider_factory=fixture_factory("partial"),
        mode="offline-fixture",
        scenario_ids=["Q02"],
    )
    score = run.scores[0]
    assert score.required_coverage is not None
    assert score.required_coverage < 1
    assert score.task_completed is False


def test_a_stored_evaluation_is_reproducible(
    demo_workspace: tuple[Path, str], dataset: EvaluationDataset, tmp_path: Path
) -> None:
    root, snapshot_id = demo_workspace

    def once(path: Path) -> dict[str, Any]:
        run = evaluate_dataset(
            dataset,
            root=root,
            snapshot_id=snapshot_id,
            provider_factory=fixture_factory("oracle"),
            mode="offline-fixture",
            scenario_ids=["Q05"],
        )
        document = json.loads(write_evaluation(run, path).read_text(encoding="utf-8"))
        assert isinstance(document, dict)
        # Wall-clock duration is the only measured value that may vary.
        for scenario in document["scenarios"]:
            scenario["duration_seconds"] = 0.0
        for outcome in document["outcomes"]:
            outcome["duration_seconds"] = 0.0
        document["summary"]["execution"]["duration_seconds_total"] = 0.0
        document["summary"]["execution"]["duration_seconds_mean"] = 0.0
        return document

    assert once(tmp_path / "a.json") == once(tmp_path / "b.json")
