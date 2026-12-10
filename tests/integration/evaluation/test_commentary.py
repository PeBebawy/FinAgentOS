"""Commentary is classified, and suppression is recorded, without a model judge."""

from __future__ import annotations

from finagentos.evaluation.commentary import HUMAN_REVIEW_RUBRIC, assess_commentary
from finagentos.evaluation.scoring import ScenarioOutcome


def _outcome(**kwargs: object) -> ScenarioOutcome:
    defaults: dict[str, object] = {
        "scenario_id": "C-1",
        "stop_reason": "completed",
        "answer_text": "The run ended completed.",
        "claims": (),
        "tools": (),
        "budget": {},
        "duration_seconds": 0.1,
        "provider": "fixture:oracle",
        "model": "no-model",
    }
    defaults.update(kwargs)
    return ScenarioOutcome(**defaults)  # type: ignore[arg-type]


def test_commentary_classes_are_counted_separately() -> None:
    outcome = _outcome(
        fact_texts=("Total revenue actual was EUR 48,100.00.",),
        kernel_observations=("Data quality: 303 rows read.",),
        interpretations=("Revenue is ahead of plan.",),
        hypotheses=("The campaign may explain part of it.",),
        recommendations=("Review the marketing spend next month.",),
    )
    assessment = assess_commentary([outcome])
    case = assessment.cases[0]
    assert case.verified_fact_count == 1
    assert case.deterministic_observation_count == 1
    assert case.interpretation_count == 1
    assert case.hypothesis_count == 1
    assert case.recommendation_count == 1
    assert case.numeric_free_interpretation is True
    assert assessment.human_review_required is True
    assert len(assessment.rubric) == len(HUMAN_REVIEW_RUBRIC) == 6


def test_narrative_suppression_is_recorded() -> None:
    outcome = _outcome(narrative_suppressed=True, interpretations=())
    assessment = assess_commentary([outcome])
    assert assessment.suppressed_count == 1
    assert assessment.to_json()["suppressed_narrative_count"] == 1
    assert "semantic quality is not scored automatically" in str(
        assessment.to_json()["automatic_scope"]
    )


def test_interpretation_with_a_number_is_not_called_numeric_free() -> None:
    outcome = _outcome(interpretations=("Revenue grew by 9.3 percent.",))
    case = assess_commentary([outcome]).cases[0]
    assert case.numeric_free_interpretation is False
