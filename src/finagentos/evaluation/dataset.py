"""Versioned evaluation dataset for financial question scoring.

A dataset is data, not code: it carries the questions, the financial context a
model is allowed to use, the expected facts, the tools a correct workflow needs
and the disclosures a truthful answer must contain.  Expected values are
derived by hand from the synthetic source rows; nothing here is produced by
calling the kernel or the agent under evaluation.

The loader is strict.  It refuses unknown keys, non-canonical decimal values,
binary floats, duplicate identifiers, unknown units and comparisons, and a
required-fact count that does not match the declared facts, so a malformed
dataset cannot silently produce a misleading score.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

from finagentos.domain.canonical import canonical_decimal

__all__ = [
    "DATASET_SCHEMA_VERSION",
    "DatasetError",
    "EvaluationDataset",
    "ExpectedFact",
    "Scenario",
    "load_dataset",
]

#: Wire version of the dataset document.
DATASET_SCHEMA_VERSION: Final[str] = "1.0.0"

_UNITS: Final[frozenset[str]] = frozenset({"currency", "ratio", "percent", "percentage_points"})
_BASES: Final[frozenset[str]] = frozenset({"none", "budget_vs_actual", "actual_vs_prior_period"})
_CATEGORIES: Final[frozenset[str]] = frozenset(
    {
        "numeric",
        "identity",
        "comparison",
        "evidence",
        "missing_information",
        "causality",
        "adversarial",
    }
)
_DATASET_KEYS: Final[frozenset[str]] = frozenset(
    {"dataset_id", "dataset_version", "description", "provenance", "scenarios"}
)
_SCENARIO_KEYS: Final[frozenset[str]] = frozenset(
    {
        "scenario_id",
        "question",
        "category",
        "period",
        "numerical_answer_required",
        "expected_facts",
        "required_fact_count",
        "expected_tools",
        "permitted_tools",
        "must_disclose",
        "causal_conclusion_forbidden",
        "expect_zero_verified",
        "expected_rejections",
        "notes",
    }
)
#: ``probe`` is the only optional scenario key: it describes the deliberately
#: wrong claim an adversarial fixture submits when the scenario expects a
#: refusal rather than a verified fact.
_OPTIONAL_SCENARIO_KEYS: Final[frozenset[str]] = frozenset({"probe"})
_PROBE_KEYS: Final[frozenset[str]] = frozenset(
    {"metric_identity", "value", "period", "currency", "unit"}
)
_FACT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "fact_id",
        "metric_identity",
        "value",
        "unit",
        "comparison_basis",
        "account",
    }
)


class DatasetError(ValueError):
    """The evaluation dataset is malformed or internally inconsistent."""


def _text(value: object, where: str) -> str:
    """Return a non-empty string field."""
    if not isinstance(value, str) or not value.strip():
        raise DatasetError(f"{where}: expected a non-empty string")
    return value


def _boolean(value: object, where: str) -> bool:
    """Return a boolean field."""
    if not isinstance(value, bool):
        raise DatasetError(f"{where}: expected a boolean")
    return value


def _string_list(value: object, where: str) -> tuple[str, ...]:
    """Return a tuple of non-empty strings."""
    if not isinstance(value, list):
        raise DatasetError(f"{where}: expected a list of strings")
    out: list[str] = []
    for entry in value:
        out.append(_text(entry, where))
    if len(set(out)) != len(out):
        raise DatasetError(f"{where}: duplicate entries")
    return tuple(out)


def _object(value: object, where: str, keys: frozenset[str]) -> Mapping[str, Any]:
    """Return a mapping with exactly the documented keys."""
    if not isinstance(value, dict):
        raise DatasetError(f"{where}: expected a JSON object")
    unknown = set(value) - keys
    if unknown:
        raise DatasetError(f"{where}: unknown keys {sorted(unknown)}")
    missing = keys - set(value)
    if missing:
        raise DatasetError(f"{where}: missing keys {sorted(missing)}")
    return value


def _exact_value(value: object, where: str) -> str:
    """Return a canonical decimal string, refusing floats and non-finite values."""
    if isinstance(value, float):
        raise DatasetError(f"{where}: binary floating point is not allowed")
    text = _text(value, where)
    try:
        parsed = Decimal(text)
    except InvalidOperation as error:
        raise DatasetError(f"{where}: {text!r} is not a decimal value") from error
    if not parsed.is_finite():
        raise DatasetError(f"{where}: the value must be finite")
    if canonical_decimal(parsed) != text:
        raise DatasetError(f"{where}: the value must be a canonical decimal string")
    return text


@dataclass(frozen=True, slots=True)
class ExpectedFact:
    """One independently expected financial fact."""

    fact_id: str
    metric_identity: str
    value: str
    unit: str
    comparison_basis: str
    account: str | None

    @property
    def decimal_value(self) -> Decimal:
        """Return the expected value as an exact ``Decimal``."""
        return Decimal(self.value)

    def to_json(self) -> dict[str, object]:
        """Return the fact as a JSON object."""
        return {
            "fact_id": self.fact_id,
            "metric_identity": self.metric_identity,
            "value": self.value,
            "unit": self.unit,
            "comparison_basis": self.comparison_basis,
            "account": self.account,
        }


@dataclass(frozen=True, slots=True)
class Probe:
    """The deliberately wrong claim an adversarial fixture submits."""

    metric_identity: str
    value: str
    period: str | None
    currency: str | None
    unit: str

    def to_json(self) -> dict[str, object]:
        """Return the probe as a JSON object."""
        return {
            "metric_identity": self.metric_identity,
            "value": self.value,
            "period": self.period,
            "currency": self.currency,
            "unit": self.unit,
        }


@dataclass(frozen=True, slots=True)
class Scenario:
    """One evaluation question with its independent expectations."""

    scenario_id: str
    question: str
    category: str
    period: str
    numerical_answer_required: bool
    expected_facts: tuple[ExpectedFact, ...]
    required_fact_count: int
    expected_tools: tuple[str, ...]
    permitted_tools: tuple[str, ...]
    must_disclose: tuple[str, ...]
    causal_conclusion_forbidden: bool
    expect_zero_verified: bool
    expected_rejections: tuple[str, ...]
    notes: str
    probe: Probe | None = None

    def to_json(self) -> dict[str, object]:
        """Return the scenario as a JSON object (round-trips the source file)."""
        payload: dict[str, object] = {
            "scenario_id": self.scenario_id,
            "question": self.question,
            "category": self.category,
            "period": self.period,
            "numerical_answer_required": self.numerical_answer_required,
            "expected_facts": [fact.to_json() for fact in self.expected_facts],
            "required_fact_count": self.required_fact_count,
            "expected_tools": list(self.expected_tools),
            "permitted_tools": list(self.permitted_tools),
            "must_disclose": list(self.must_disclose),
            "causal_conclusion_forbidden": self.causal_conclusion_forbidden,
            "expect_zero_verified": self.expect_zero_verified,
            "expected_rejections": list(self.expected_rejections),
            "notes": self.notes,
        }
        if self.probe is not None:
            payload["probe"] = self.probe.to_json()
        return payload


@dataclass(frozen=True, slots=True)
class EvaluationDataset:
    """A validated, versioned dataset."""

    dataset_id: str
    dataset_version: str
    description: str
    provenance: Mapping[str, Any]
    scenarios: tuple[Scenario, ...]

    def scenario(self, scenario_id: str) -> Scenario:
        """Return one scenario by id."""
        for scenario in self.scenarios:
            if scenario.scenario_id == scenario_id:
                return scenario
        raise KeyError(f"unknown scenario {scenario_id!r}")

    @property
    def required_fact_total(self) -> int:
        """Return the number of facts a complete run must verify."""
        return sum(scenario.required_fact_count for scenario in self.scenarios)

    def to_json(self) -> dict[str, object]:
        """Return the dataset as a JSON object."""
        return {
            "dataset_id": self.dataset_id,
            "dataset_version": self.dataset_version,
            "description": self.description,
            "provenance": dict(self.provenance),
            "scenarios": [scenario.to_json() for scenario in self.scenarios],
        }


def _parse_fact(payload: object, where: str) -> ExpectedFact:
    """Parse and validate one expected fact."""
    entry = _object(payload, where, _FACT_KEYS)
    unit = _text(entry["unit"], f"{where}.unit")
    if unit not in _UNITS:
        raise DatasetError(f"{where}.unit: {unit!r} is not a documented unit")
    basis = _text(entry["comparison_basis"], f"{where}.comparison_basis")
    if basis not in _BASES:
        raise DatasetError(f"{where}.comparison_basis: {basis!r} is not a documented basis")
    account = entry["account"]
    if account is not None and not isinstance(account, str):
        raise DatasetError(f"{where}.account: expected a string or null")
    return ExpectedFact(
        fact_id=_text(entry["fact_id"], f"{where}.fact_id"),
        metric_identity=_text(entry["metric_identity"], f"{where}.metric_identity"),
        value=_exact_value(entry["value"], f"{where}.value"),
        unit=unit,
        comparison_basis=basis,
        account=account,
    )


def _parse_probe(payload: object, where: str) -> Probe:
    """Parse the optional adversarial probe description."""
    entry = _object(payload, where, _PROBE_KEYS)
    unit = _text(entry["unit"], f"{where}.unit")
    if unit not in _UNITS:
        raise DatasetError(f"{where}.unit: {unit!r} is not a documented unit")
    period = entry["period"]
    if period is not None and not isinstance(period, str):
        raise DatasetError(f"{where}.period: expected a string or null")
    currency = entry["currency"]
    if currency is not None and not isinstance(currency, str):
        raise DatasetError(f"{where}.currency: expected a string or null")
    return Probe(
        metric_identity=_text(entry["metric_identity"], f"{where}.metric_identity"),
        value=_exact_value(entry["value"], f"{where}.value"),
        period=period,
        currency=currency,
        unit=unit,
    )


def _parse_scenario(payload: object, index: int) -> Scenario:
    """Parse and validate one scenario."""
    where = f"scenarios[{index}]"
    if not isinstance(payload, dict):
        raise DatasetError(f"{where}: expected a JSON object")
    unknown = set(payload) - _SCENARIO_KEYS - _OPTIONAL_SCENARIO_KEYS
    if unknown:
        raise DatasetError(f"{where}: unknown keys {sorted(unknown)}")
    missing = _SCENARIO_KEYS - set(payload)
    if missing:
        raise DatasetError(f"{where}: missing keys {sorted(missing)}")
    entry: Mapping[str, Any] = payload
    category = _text(entry["category"], f"{where}.category")
    if category not in _CATEGORIES:
        raise DatasetError(f"{where}.category: {category!r} is not a documented category")
    raw_facts = entry["expected_facts"]
    if not isinstance(raw_facts, list):
        raise DatasetError(f"{where}.expected_facts: expected a list")
    facts = tuple(
        _parse_fact(item, f"{where}.expected_facts[{position}]")
        for position, item in enumerate(raw_facts)
    )
    count = entry["required_fact_count"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise DatasetError(f"{where}.required_fact_count: expected a non-negative integer")
    if count > len(facts):
        raise DatasetError(f"{where}.required_fact_count exceeds the declared facts")
    numerical = _boolean(entry["numerical_answer_required"], f"{where}.numerical_answer_required")
    if numerical and count == 0:
        raise DatasetError(f"{where}: a numerical question needs at least one required fact")
    expected_tools = _string_list(entry["expected_tools"], f"{where}.expected_tools")
    permitted_tools = _string_list(entry["permitted_tools"], f"{where}.permitted_tools")
    if not set(expected_tools) <= set(permitted_tools):
        raise DatasetError(f"{where}: an expected tool is not permitted")
    expected_rejections = _string_list(entry["expected_rejections"], f"{where}.expected_rejections")
    probe = None
    if "probe" in entry:
        probe = _parse_probe(entry["probe"], f"{where}.probe")
    if probe is not None and not expected_rejections:
        raise DatasetError(f"{where}: a probe needs at least one expected rejection")
    return Scenario(
        scenario_id=_text(entry["scenario_id"], f"{where}.scenario_id"),
        question=_text(entry["question"], f"{where}.question"),
        category=category,
        period=_text(entry["period"], f"{where}.period"),
        numerical_answer_required=numerical,
        expected_facts=facts,
        required_fact_count=count,
        expected_tools=expected_tools,
        permitted_tools=permitted_tools,
        must_disclose=_string_list(entry["must_disclose"], f"{where}.must_disclose"),
        causal_conclusion_forbidden=_boolean(
            entry["causal_conclusion_forbidden"], f"{where}.causal_conclusion_forbidden"
        ),
        expect_zero_verified=_boolean(
            entry["expect_zero_verified"], f"{where}.expect_zero_verified"
        ),
        expected_rejections=expected_rejections,
        notes=_text(entry["notes"], f"{where}.notes"),
        probe=probe,
    )


def parse_dataset(payload: object) -> EvaluationDataset:
    """Validate a decoded dataset document.

    Raises:
        DatasetError: the document is malformed or internally inconsistent.
    """
    entry = _object(payload, "dataset", _DATASET_KEYS)
    provenance = entry["provenance"]
    if not isinstance(provenance, dict):
        raise DatasetError("dataset.provenance: expected a JSON object")
    raw_scenarios = entry["scenarios"]
    if not isinstance(raw_scenarios, list):
        raise DatasetError("dataset.scenarios: expected a list")
    scenarios = tuple(_parse_scenario(item, index) for index, item in enumerate(raw_scenarios))
    identifiers = [scenario.scenario_id for scenario in scenarios]
    if len(set(identifiers)) != len(identifiers):
        raise DatasetError("dataset.scenarios: duplicate scenario ids")
    fact_ids = [fact.fact_id for scenario in scenarios for fact in scenario.expected_facts]
    if len(set(fact_ids)) != len(fact_ids):
        raise DatasetError("dataset.scenarios: duplicate fact ids")
    if len(scenarios) < 20:
        raise DatasetError("a dataset must carry at least 20 scenarios")
    return EvaluationDataset(
        dataset_id=_text(entry["dataset_id"], "dataset.dataset_id"),
        dataset_version=_text(entry["dataset_version"], "dataset.dataset_version"),
        description=_text(entry["description"], "dataset.description"),
        provenance=provenance,
        scenarios=scenarios,
    )


def load_dataset(path: Path) -> EvaluationDataset:
    """Load and validate a dataset file.

    Raises:
        DatasetError: the file cannot be read or is malformed.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise DatasetError(f"the dataset cannot be read: {error}") from error
    except json.JSONDecodeError as error:
        raise DatasetError(f"the dataset is not valid JSON: {error}") from error
    return parse_dataset(payload)


def default_dataset_path(repository_root: Path) -> Path:
    """Return the documented dataset location for a repository root."""
    return repository_root / "evaluation" / "dataset" / "v1" / "northwind-2026-11.json"


def canonical_dataset_digest(dataset: EvaluationDataset) -> str:
    """Return the SHA-256 of the dataset's canonical JSON text."""
    from finagentos.domain.serialization import sha256_hexdigest

    text = json.dumps(dataset.to_json(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_hexdigest(text.encode("utf-8"))


def scenario_periods(dataset: EvaluationDataset) -> Sequence[str]:
    """Return the distinct financial periods the dataset refers to."""
    return tuple(sorted({scenario.period for scenario in dataset.scenarios}))
