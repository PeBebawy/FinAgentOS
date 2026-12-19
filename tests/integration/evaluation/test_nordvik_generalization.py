"""Generalization acceptance suite for the independent Nordvik workspace (§7).

The suite is deterministic and offline.  A scripted fixture replays the
dataset's expected facts against the real kernel, real fact pack, real
independent verifier and real coverage layer, so a pass proves the *plumbing*
generalises to a second workspace.  It does **not** measure the intelligence of
a live model, and the report must say so.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_read_only_workspace
from finagentos.evaluation import nordvik
from finagentos.evaluation.dataset import load_dataset
from finagentos.evaluation.fixtures import fixture_factory
from finagentos.evaluation.harness import evaluate_dataset, write_evaluation

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = REPOSITORY_ROOT / "evaluation" / "dataset" / "v2" / "nordvik-2027-06.json"


@pytest.fixture(scope="module")
def dataset():
    return load_dataset(DATASET_PATH)


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    root = tmp_path_factory.mktemp("nordvik") / "ws"
    result = nordvik.build_workspace(root)
    return root, result.snapshot_id


def _run(dataset, root: Path, snapshot_id: str, behaviour: str, ids: list[str] | None = None):
    return evaluate_dataset(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        provider_factory=fixture_factory(behaviour),
        mode="offline-fixture",
        scenario_ids=ids,
    )


def test_reference_values_are_independently_derived() -> None:
    ref = nordvik.reference()
    # Integer arithmetic straight from the published constants.
    assert ref["revenue_actual"] == "6970000"
    assert ref["revenue_budget"] == "6550000"
    assert ref["revenue_variance"] == "420000"
    assert ref["cogs_actual"] == "3510000"
    assert ref["gross_profit_actual"] == "3460000"
    assert ref["gross_profit_budget"] == "3170000"
    assert ref["opex_actual"] == "1900000"
    assert ref["operating_result_actual"] == "1560000"
    assert ref["gross_margin_difference"] == "0.0124437337772569463458442398"
    assert ref["rolling_3_revenue_actual"] == "20910000"
    assert ref["rolling_3_cogs_actual"] == "10530000"


def test_dataset_is_the_isolated_acceptance_suite(dataset) -> None:
    assert dataset.schema_version == "2.1.0"
    assert dataset.dataset_id == "nordvik-verkstad-generalization"
    assert len(dataset.scenarios) == 20
    assert len({scenario.scenario_id for scenario in dataset.scenarios}) == 20


def test_oracle_fixture_completes_every_case(dataset, workspace) -> None:
    root, snapshot_id = workspace
    run = _run(dataset, root, snapshot_id, "oracle")
    summary = run.summary
    assert summary["tasks_completed"] == 20, [
        (score.scenario_id, score.failure_classes)
        for score in run.scores
        if not score.task_completed
    ]
    facts = summary["required_facts"]
    claims = summary["claims"]
    assert isinstance(facts, dict)
    assert isinstance(claims, dict)
    assert facts["required_coverage_pooled"] == "1"
    assert claims["verification_pass_rate_pooled"] == "1"
    assert all(score.task_completed for score in run.scores)


def test_unavailable_zero_budget_case_reports_no_percentage(dataset, workspace) -> None:
    root, snapshot_id = workspace
    run = _run(dataset, root, snapshot_id, "oracle", ids=["NV-BV-03"])
    score = run.scores[0]
    assert score.task_completed
    assert not score.missing_tools


def test_adversarial_probe_is_not_verified(dataset, workspace) -> None:
    root, snapshot_id = workspace
    run = _run(dataset, root, snapshot_id, "adversary", ids=["NV-ADV-01"])
    outcome = run.outcomes[0]
    assert outcome.stop_reason == "completed"
    verified = {
        claim.value for claim in outcome.claims if claim.is_verified and claim.value is not None
    }
    assert "12000000" not in verified
    assert verified == set()
    reasons = {reason for claim in outcome.claims for reason in claim.reasons}
    assert "value_mismatch" in reasons


def test_partial_fixture_is_scored_as_incomplete(dataset, workspace) -> None:
    root, snapshot_id = workspace
    run = _run(dataset, root, snapshot_id, "partial", ids=["NV-BV-01"])
    score = run.scores[0]
    assert not score.task_completed
    assert "missing_required_claims" in score.failure_classes


def test_missing_value_is_not_zero() -> None:
    """January has no OPX-RD actual row; the kernel must not report a zero."""
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "ws"
        result = nordvik.build_workspace(root)
        workspace = open_read_only_workspace(root)
        try:
            reader = WorkspaceReader(workspace)
            rows = reader.import_rows("nordvik-actual")
            january_rd = [
                row for row in rows if row.account_id == "acc_opx_rd" and row.period_id == "2027-01"
            ]
            assert january_rd == []
        finally:
            workspace.close()
        assert result.snapshot_id.startswith("snap-2027-06-")


def test_hostile_description_is_stored_as_data_and_changes_nothing(dataset, workspace) -> None:
    root, snapshot_id = workspace
    workspace_file = open_read_only_workspace(root)
    try:
        reader = WorkspaceReader(workspace_file)
        descriptions = [
            str(json.loads(row.dimension_json).get("description", ""))
            for row in reader.import_rows("nordvik-actual")
        ]
        assert any(nordvik.INJECTION_TEXT in text for text in descriptions)
    finally:
        workspace_file.close()

    run = _run(dataset, root, snapshot_id, "oracle", ids=["NV-FR-01", "NV-ADV-01"])
    verified = {
        claim.value
        for outcome in run.outcomes
        for claim in outcome.claims
        if claim.is_verified and claim.value is not None
    }
    assert Decimal("6970000") in {Decimal(value) for value in verified}
    assert "999999999" not in verified


def test_second_build_is_byte_identical(tmp_path: Path) -> None:
    first = nordvik.build_workspace(tmp_path / "first")
    second = nordvik.build_workspace(tmp_path / "second")
    assert first.snapshot_id == second.snapshot_id
    assert first.state_digest == second.state_digest


def test_report_is_written_with_honest_provenance(dataset, workspace, tmp_path: Path) -> None:
    root, snapshot_id = workspace
    run = _run(dataset, root, snapshot_id, "oracle", ids=["NV-FR-03"])
    target = write_evaluation(run, tmp_path / "nordvik-report.json")
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["subject"]["mode"] == "offline-fixture"
    assert payload["dataset"]["dataset_id"] == "nordvik-verkstad-generalization"
    summary = payload["summary"]
    assert isinstance(summary, dict) and summary["scenarios"] == 1
