"""The versioned evaluation dataset validates and stays internally consistent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from finagentos.evaluation.dataset import (
    DATASET_SCHEMA_VERSION,
    DatasetError,
    canonical_dataset_digest,
    default_dataset_path,
    load_dataset,
    parse_dataset,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = default_dataset_path(REPOSITORY_ROOT)


def _payload() -> dict[str, object]:
    payload = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_the_committed_dataset_loads_with_the_documented_coverage() -> None:
    dataset = load_dataset(DATASET_PATH)
    assert DATASET_SCHEMA_VERSION == "1.0.0"
    assert dataset.dataset_id == "northwind-2026-11"
    assert len(dataset.scenarios) >= 20
    assert dataset.required_fact_total == 23
    assert {scenario.period for scenario in dataset.scenarios} == {"2026-11"}
    categories = {scenario.category for scenario in dataset.scenarios}
    assert {"numeric", "adversarial", "causality", "missing_information"} <= categories


def test_every_numerical_scenario_declares_a_required_fact() -> None:
    dataset = load_dataset(DATASET_PATH)
    for scenario in dataset.scenarios:
        if scenario.numerical_answer_required:
            assert scenario.required_fact_count >= 1, scenario.scenario_id
            assert scenario.expected_facts, scenario.scenario_id


def test_the_dataset_round_trips_through_its_own_json() -> None:
    dataset = load_dataset(DATASET_PATH)
    again = parse_dataset(dataset.to_json())
    assert again.to_json() == dataset.to_json()
    assert canonical_dataset_digest(again) == canonical_dataset_digest(dataset)


def test_a_binary_float_value_is_refused() -> None:
    payload = _payload()
    scenarios = payload["scenarios"]
    assert isinstance(scenarios, list)
    first = scenarios[0]
    assert isinstance(first, dict)
    facts = first["expected_facts"]
    assert isinstance(facts, list)
    facts[0]["value"] = 4100.0
    with pytest.raises(DatasetError, match="binary floating point is not allowed"):
        parse_dataset(payload)


def test_an_unknown_scenario_key_is_refused() -> None:
    payload = _payload()
    scenarios = payload["scenarios"]
    assert isinstance(scenarios, list)
    scenarios[1]["unexpected"] = True
    with pytest.raises(DatasetError, match="unknown keys"):
        parse_dataset(payload)


def test_a_required_count_above_the_declared_facts_is_refused() -> None:
    payload = _payload()
    scenarios = payload["scenarios"]
    assert isinstance(scenarios, list)
    scenarios[0]["required_fact_count"] = 99
    with pytest.raises(DatasetError, match="required_fact_count exceeds"):
        parse_dataset(payload)


def test_duplicate_scenario_identifiers_are_refused() -> None:
    payload = _payload()
    scenarios = payload["scenarios"]
    assert isinstance(scenarios, list)
    scenarios[1]["scenario_id"] = scenarios[0]["scenario_id"]
    with pytest.raises(DatasetError, match="duplicate scenario ids"):
        parse_dataset(payload)


def test_a_dataset_with_fewer_than_twenty_scenarios_is_refused() -> None:
    payload = _payload()
    scenarios = payload["scenarios"]
    assert isinstance(scenarios, list)
    payload["scenarios"] = scenarios[:4]
    with pytest.raises(DatasetError, match="at least 20 scenarios"):
        parse_dataset(payload)


def test_a_probe_without_an_expected_rejection_is_refused() -> None:
    payload = _payload()
    scenarios = payload["scenarios"]
    assert isinstance(scenarios, list)
    probe_scenario = next(item for item in scenarios if isinstance(item, dict) and "probe" in item)
    probe_scenario["expected_rejections"] = []
    with pytest.raises(DatasetError, match="probe needs at least one expected rejection"):
        parse_dataset(payload)
