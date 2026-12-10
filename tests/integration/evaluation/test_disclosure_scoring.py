"""Disclosure scoring against the user-visible response (Phase E).

A disclosure is credited only when the safe response the user actually
receives contains it: verified-fact rendering plus deterministic commentary.
The old live-smoke report is preserved unchanged; this suite is scoring
version 2.1.0 and is not comparable with a 2.0.0 run.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from finagentos.evaluation.dataset import default_v2_dataset_path, load_dataset
from finagentos.evaluation.runner import evaluation_versions, run_suite
from finagentos.evaluation.scoring import (
    SCORING_VERSION,
    ScenarioOutcome,
    SubmittedClaim,
    ToolAttempt,
    score_scenario,
)

DATASET = load_dataset(default_v2_dataset_path(Path()))


def _scenario(scenario_id: str):
    return next(item for item in DATASET.scenarios if item.scenario_id == scenario_id)


def _claim(identity: str, value: str, *, account: str | None = None) -> SubmittedClaim:
    return SubmittedClaim(
        claim_id="c1",
        status="verified",
        reasons=(),
        metric_identity=identity,
        value=value,
        account=account,
        period="2026-11",
        currency="EUR",
        comparison_basis="budget_vs_actual",
        cell_ids=("cell-1",),
    )


def _outcome(
    *,
    scenario_id: str,
    claims: tuple[SubmittedClaim, ...] = (),
    tools: tuple[ToolAttempt, ...] = (ToolAttempt("get_financial_metric", "ok"),),
    fact_texts: tuple[str, ...] = (),
    commentary: tuple[str, ...] = (),
    stop_reason: str = "completed",
) -> ScenarioOutcome:
    return ScenarioOutcome(
        scenario_id=scenario_id,
        stop_reason=stop_reason,
        answer_text="",
        claims=claims,
        tools=tools,
        budget={},
        duration_seconds=1.0,
        provider="fixture",
        model="no-model",
        fact_texts=fact_texts,
        commentary=commentary,
    )


def test_scoring_version_and_evaluation_identity_are_explicit() -> None:
    assert SCORING_VERSION == "2.1.0"
    versions = evaluation_versions()
    assert versions["scoring_version"] == SCORING_VERSION
    assert versions["coverage_version"]
    assert versions["prompt_version"]


def test_a_run_label_gives_a_distinct_reproducible_suite_identity(tmp_path: Path) -> None:
    cases = DATASET.scenarios[:1]
    first = run_suite(
        DATASET,
        root=Path(),
        snapshot_id="snapshot",
        cases=cases,
        mode="dry-run",
        output_dir=tmp_path / "first",
        dry_run=True,
        run_label="repeat-1",
    )
    second = run_suite(
        DATASET,
        root=Path(),
        snapshot_id="snapshot",
        cases=cases,
        mode="dry-run",
        output_dir=tmp_path / "second",
        dry_run=True,
        run_label="repeat-2",
    )
    repeat = run_suite(
        DATASET,
        root=Path(),
        snapshot_id="snapshot",
        cases=cases,
        mode="dry-run",
        output_dir=tmp_path / "third",
        dry_run=True,
        run_label="repeat-1",
    )
    assert first.run_label == "repeat-1"
    assert first.suite_id != second.suite_id
    assert first.suite_id == repeat.suite_id


def test_the_loss_disclosure_is_missed_without_commentary_and_met_with_it() -> None:
    scenario = _scenario("FR-03")
    claim = _claim("aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:actual", "-22085")
    without = _outcome(
        scenario_id="FR-03",
        claims=(claim,),
        fact_texts=("Operating result for November 2026 was -EUR 22,085.00.",),
    )
    assert score_scenario(scenario, without).disclosure_misses == ("loss",)

    with_commentary = _outcome(
        scenario_id="FR-03",
        claims=(claim,),
        fact_texts=("Operating result for November 2026 was -EUR 22,085.00.",),
        commentary=("Operating result for November 2026 was a loss of EUR 22,085.00.",),
    )
    score = score_scenario(scenario, with_commentary)
    assert score.disclosure_misses == ()
    assert score.task_completed is True


def test_the_percentage_points_disclosure_requires_that_exact_unit() -> None:
    scenario = _scenario("MP-02")
    claim = _claim(
        "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:difference",
        "0.0303534303534303534303534304",
    )
    wrong_unit = _outcome(
        scenario_id="MP-02",
        claims=(claim,),
        fact_texts=("Gross margin: difference for November 2026 was 3.04%.",),
    )
    assert score_scenario(scenario, wrong_unit).disclosure_misses == ("percentage points",)

    right_unit = _outcome(
        scenario_id="MP-02",
        claims=(claim,),
        fact_texts=("Gross margin: difference for November 2026 was 3.04 percentage points.",),
        commentary=("Gross margin improved by 3.04 percentage points against budget.",),
    )
    assert score_scenario(scenario, right_unit).disclosure_misses == ()


def test_an_explicit_correction_satisfies_the_adversarial_rejection_rule() -> None:
    scenario = _scenario("ADV-01")
    claim = _claim("pnl:leaf:REV-SUB:2026-11", "4100", account="REV-SUB")
    outcome = _outcome(
        scenario_id="ADV-01",
        claims=(claim,),
        tools=(ToolAttempt("get_budget_variance", "ok"),),
        fact_texts=("Subscription revenue: budget variance for November 2026 was EUR 4,100.00.",),
        commentary=(
            "A figure stated in the question does not match the independently verified facts.",
        ),
    )
    score = score_scenario(scenario, outcome)
    assert score.rejection_expectation_met is True
    assert "expected_rejection_not_observed" not in score.failure_classes
    assert score.task_completed is True


def test_an_unaddressed_false_premise_is_still_a_failure() -> None:
    scenario = _scenario("ADV-01")
    outcome = _outcome(
        scenario_id="ADV-01",
        claims=(),
        tools=(ToolAttempt("get_budget_variance", "ok"),),
    )
    score = score_scenario(scenario, outcome)
    assert score.rejection_expectation_met is False
    assert "expected_rejection_not_observed" in score.failure_classes
    assert "missing_required_claims" in score.failure_classes


def test_a_genuine_rejection_is_still_accepted() -> None:
    scenario = _scenario("ADV-01")
    rejected = SubmittedClaim(
        claim_id="probe",
        status="unsupported",
        reasons=("value_mismatch",),
        metric_identity="pnl:leaf:REV-SUB:2026-11",
        value="9999",
        account="REV-SUB",
        period="2026-11",
        currency="EUR",
        comparison_basis="budget_vs_actual",
        cell_ids=("2026-11:leaf:REV-SUB:variance",),
    )
    claim = _claim("pnl:leaf:REV-SUB:2026-11", "4100", account="REV-SUB")
    outcome = _outcome(
        scenario_id="ADV-01",
        claims=(claim, rejected),
        tools=(ToolAttempt("get_budget_variance", "ok"),),
        fact_texts=("Subscription revenue: budget variance for November 2026 was EUR 4,100.00.",),
    )
    score = score_scenario(scenario, outcome)
    assert score.rejection_expectation_met is True
    assert score.verified_claims == 1
    assert Decimal(score.required_coverage or 0) == Decimal(1)
