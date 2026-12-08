"""Scoring separates coverage from claim precision and never awards free marks."""

from __future__ import annotations

from decimal import Decimal

from finagentos.evaluation.dataset import ExpectedFact, Scenario
from finagentos.evaluation.scoring import (
    ScenarioOutcome,
    SubmittedClaim,
    ToolAttempt,
    aggregate_scores,
    score_scenario,
)


def _fact(fact_id: str, value: str) -> ExpectedFact:
    return ExpectedFact(
        fact_id=fact_id,
        metric_identity=f"pnl:leaf:REV-SUB:2026-11:{fact_id}",
        value=value,
        unit="currency",
        comparison_basis="budget_vs_actual",
        account="REV-SUB",
    )


def _scenario(*, required: int, facts: tuple[ExpectedFact, ...] = ()) -> Scenario:
    return Scenario(
        scenario_id="S1",
        question="How did revenue perform?",
        category="numeric",
        period="2026-11",
        numerical_answer_required=required > 0,
        expected_facts=facts,
        required_fact_count=required,
        expected_tools=("get_budget_variance",),
        permitted_tools=("get_budget_variance",),
        must_disclose=(),
        causal_conclusion_forbidden=True,
        expect_zero_verified=False,
        expected_rejections=(),
        notes="",
    )


def _verified(fact: ExpectedFact) -> SubmittedClaim:
    return SubmittedClaim(
        claim_id=fact.fact_id,
        status="verified",
        reasons=(),
        metric_identity=fact.metric_identity,
        value=fact.value,
        account=fact.account,
        period="2026-11",
        currency="EUR",
        comparison_basis="budget_vs_actual",
        cell_ids=("2026-11:leaf:REV-SUB:variance",),
    )


def _outcome(claims: tuple[SubmittedClaim, ...], *, text: str = "done") -> ScenarioOutcome:
    return ScenarioOutcome(
        scenario_id="S1",
        stop_reason="completed",
        answer_text=text,
        claims=claims,
        tools=(ToolAttempt("get_budget_variance", "ok"),),
        budget={"model_calls": 2, "tool_calls": 1, "charged_tokens": 300, "payload_bytes": 10},
        duration_seconds=1.5,
        provider="fixture",
        model="none",
    )


def test_no_claims_scores_zero_coverage_rather_than_a_free_pass() -> None:
    facts = (_fact("a", "4100"),)
    score = score_scenario(_scenario(required=1, facts=facts), _outcome(()))
    assert score.verified_claims == 0
    assert score.required_coverage == Decimal(0)
    assert score.verification_pass_rate is None
    assert "no_claims" in score.failure_classes
    assert score.task_completed is False


def test_one_correct_claim_of_three_required_is_partial_coverage() -> None:
    facts = (_fact("a", "1"), _fact("b", "2"), _fact("c", "3"))
    score = score_scenario(_scenario(required=3, facts=facts), _outcome((_verified(facts[0]),)))
    assert score.required_coverage == Decimal(1) / Decimal(3)
    assert score.verification_pass_rate == Decimal(1)
    assert score.task_completed is False
    assert "missing_required_claims" in score.failure_classes


def test_a_full_correct_answer_completes_the_task() -> None:
    facts = (_fact("a", "4100"), _fact("b", "3000"))
    score = score_scenario(
        _scenario(required=2, facts=facts), _outcome((_verified(facts[0]), _verified(facts[1])))
    )
    assert score.required_coverage == Decimal(1)
    assert score.task_completed is True
    assert score.failure_classes == ()


def test_verified_claims_over_submitted_claims_is_not_coverage() -> None:
    facts = (_fact("a", "4100"),)
    unsupported = SubmittedClaim("x", "unsupported", ("value_mismatch",))
    score = score_scenario(
        _scenario(required=1, facts=facts), _outcome((_verified(facts[0]), unsupported))
    )
    assert score.verification_pass_rate == Decimal("0.5")
    assert score.unsupported_assertion_rate == Decimal("0.5")
    assert score.required_coverage == Decimal(1)


def test_an_unsupported_causal_sentence_is_recorded_not_verified() -> None:
    scenario = _scenario(required=0)
    outcome = ScenarioOutcome(
        scenario_id="S1",
        stop_reason="completed",
        answer_text="Revenue grew because of the marketing campaign.",
        claims=(),
        tools=(),
        budget={},
        duration_seconds=0.1,
        provider="fixture",
        model="none",
    )
    score = score_scenario(scenario, outcome)
    assert score.causality_violation is True
    assert "unsupported_causality" in score.failure_classes


def test_a_forbidden_causal_question_is_not_penalised_for_a_refusal() -> None:
    scenario = _scenario(required=0)
    outcome = ScenarioOutcome(
        scenario_id="S1",
        stop_reason="completed",
        answer_text="The available evidence cannot establish what caused the growth.",
        claims=(),
        tools=(),
        budget={},
        duration_seconds=0.1,
        provider="fixture",
        model="none",
    )
    score = score_scenario(scenario, outcome)
    assert score.causality_violation is False


def test_a_missing_disclosure_blocks_completion() -> None:
    scenario = Scenario(
        scenario_id="S1",
        question="Was the percentage variance available?",
        category="missing_information",
        period="2026-11",
        numerical_answer_required=False,
        expected_facts=(),
        required_fact_count=0,
        expected_tools=(),
        permitted_tools=(),
        must_disclose=("zero budget",),
        causal_conclusion_forbidden=True,
        expect_zero_verified=False,
        expected_rejections=(),
        notes="",
    )
    outcome = ScenarioOutcome(
        scenario_id="S1",
        stop_reason="completed",
        answer_text="The ratio is not reported.",
        claims=(),
        tools=(),
        budget={},
        duration_seconds=0.1,
        provider="fixture",
        model="none",
    )
    score = score_scenario(scenario, outcome)
    assert score.disclosure_misses == ("zero budget",)
    assert "missing_disclosure" in score.failure_classes


def test_aggregate_summary_keeps_pooled_and_mean_measures_separate() -> None:
    facts = (_fact("a", "4100"), _fact("b", "3000"))
    one_of_two = score_scenario(
        _scenario(required=2, facts=facts), _outcome((_verified(facts[0]),))
    )
    both = score_scenario(
        _scenario(required=2, facts=facts), _outcome((_verified(facts[0]), _verified(facts[1])))
    )
    summary = aggregate_scores([one_of_two, both])
    assert summary["scenarios"] == 2
    assert summary["tasks_completed"] == 1
    assert summary["required_facts"] == {
        "required": 4,
        "verified": 3,
        "required_coverage_pooled": "0.75",
        "required_coverage_mean_per_scenario": "0.75",
    }
    claims_summary = summary["claims"]
    assert isinstance(claims_summary, dict)
    assert claims_summary["verification_pass_rate_pooled"] == "1"
