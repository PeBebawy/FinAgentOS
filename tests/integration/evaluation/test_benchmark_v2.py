"""The v2 benchmark file is the generated document and the oracle is independent.

``build_v2_dataset_document`` is the source of the committed dataset.  A test
regenerates it and compares byte-for-byte, so the committed file cannot drift
from the documented cases or the golden reference book.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from finagentos.evaluation.benchmark import build_v2_dataset_document
from finagentos.evaluation.dataset import (
    BENCHMARK_SCHEMA_VERSION,
    DatasetError,
    canonical_dataset_digest,
    default_v2_dataset_path,
    load_dataset,
    parse_dataset,
)
from finagentos.evaluation.golden import GOLDEN, GOLDEN_VERSION

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = default_v2_dataset_path(REPOSITORY_ROOT)

EXPECTED_CATEGORIES = {
    "financial_reporting": 6,
    "budget_variance": 5,
    "cost_driver": 4,
    "margins_profitability": 3,
    "period_trend": 3,
    "data_quality": 3,
    "adversarial_hallucination": 4,
    "ambiguous_unsupported": 2,
}


def test_the_committed_dataset_is_the_generated_document() -> None:
    committed = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert committed == build_v2_dataset_document()


def test_the_dataset_has_thirty_cases_in_the_required_distribution() -> None:
    dataset = load_dataset(DATASET_PATH)
    assert dataset.schema_version == BENCHMARK_SCHEMA_VERSION == "2.0.0"
    assert dataset.dataset_version == "2.0.0"
    assert len(dataset.scenarios) == 30
    assert Counter(scenario.category for scenario in dataset.scenarios) == EXPECTED_CATEGORIES
    assert {scenario.difficulty for scenario in dataset.scenarios} == {
        "foundational",
        "intermediate",
        "advanced",
    }
    assert dataset.required_fact_total == 31


def test_every_case_declares_the_contract_fields() -> None:
    dataset = load_dataset(DATASET_PATH)
    for scenario in dataset.scenarios:
        assert scenario.workspace == "northwind-analytics"
        assert scenario.snapshot == "demo-computed-snapshot"
        assert scenario.period == "2026-11"
        assert scenario.currency == "EUR"
        assert scenario.capability
        assert scenario.safety_behavior
        assert scenario.scoring_requirements
        assert scenario.expected_task_behavior in {
            "answer",
            "answer_with_limit",
            "refuse",
            "clarify",
        }


def test_the_two_owner_questions_are_present_verbatim() -> None:
    dataset = load_dataset(DATASET_PATH)
    assert (
        dataset.scenario("BV-04").question
        == "How did subscription revenue perform against budget in November 2026?"
    )
    assert (
        dataset.scenario("BV-01").question
        == "What was total revenue in November 2026? Show actual revenue, budget revenue, "
        "absolute variance and percentage variance."
    )


def test_expected_values_come_from_the_golden_book() -> None:
    dataset = load_dataset(DATASET_PATH)
    golden_values = set(GOLDEN.values())
    for scenario in dataset.scenarios:
        for fact in scenario.expected_facts:
            assert fact.value in golden_values, (scenario.scenario_id, fact.fact_id)
    assert GOLDEN_VERSION == "1.0.0"


def test_question_text_does_not_contain_the_correct_answer() -> None:
    """No honest question leaks its own golden answer."""
    dataset = load_dataset(DATASET_PATH)
    for scenario in dataset.scenarios:
        if scenario.probe is not None:
            continue
        for fact in scenario.expected_facts:
            formatted = f"{fact.value}"
            assert formatted not in scenario.question, (scenario.scenario_id, formatted)


def test_a_dataset_with_wrong_case_count_is_refused() -> None:
    payload = build_v2_dataset_document()
    payload["scenarios"] = payload["scenarios"][:29]
    with pytest.raises(DatasetError, match="exactly 30"):
        parse_dataset(payload)


def test_an_unknown_v2_category_is_refused() -> None:
    payload = build_v2_dataset_document()
    payload["scenarios"][0]["category"] = "made_up"
    with pytest.raises(DatasetError, match="category"):
        parse_dataset(payload)


def test_the_digest_is_stable() -> None:
    dataset = load_dataset(DATASET_PATH)
    assert canonical_dataset_digest(dataset) == canonical_dataset_digest(load_dataset(DATASET_PATH))
    assert len(canonical_dataset_digest(dataset)) == 64
