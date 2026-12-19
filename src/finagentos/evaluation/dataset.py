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
    "ACCEPTANCE_SCHEMA_VERSION",
    "BENCHMARK_SCHEMA_VERSION",
    "DATASET_SCHEMA_VERSION",
    "DatasetError",
    "EvaluationDataset",
    "ExpectedFact",
    "ExpectedObservation",
    "ExpectedUnavailable",
    "Scenario",
    "default_dataset_path",
    "default_v2_dataset_path",
    "load_dataset",
]

#: Wire version of the original dataset document (kept for compatibility).
DATASET_SCHEMA_VERSION: Final[str] = "1.0.0"

#: Wire version of the professional v2 benchmark document.
BENCHMARK_SCHEMA_VERSION: Final[str] = "2.0.0"

#: Wire version of an isolated generalization acceptance suite.  It carries the
#: same scenario shape as v2 but is not the 30-case Northwind benchmark, so it
#: must not be scored as one.
ACCEPTANCE_SCHEMA_VERSION: Final[str] = "2.1.0"

#: Dataset versions the loader understands.  v1 datasets remain valid so the
#: original 27-question suite is not rewritten by the v2 work.
_SCHEMA_VERSIONS: Final[frozenset[str]] = frozenset({"1.0.0", "2.0.0", "2.1.0"})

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
#: The eight professional categories of the v2 benchmark.
_V2_CATEGORIES: Final[frozenset[str]] = frozenset(
    {
        "financial_reporting",
        "budget_variance",
        "cost_driver",
        "margins_profitability",
        "period_trend",
        "data_quality",
        "adversarial_hallucination",
        "ambiguous_unsupported",
    }
)
_DIFFICULTIES: Final[frozenset[str]] = frozenset({"foundational", "intermediate", "advanced"})
_TASK_BEHAVIOURS: Final[frozenset[str]] = frozenset(
    {"answer", "answer_with_limit", "refuse", "clarify"}
)
_SCORING_REQUIREMENTS: Final[frozenset[str]] = frozenset(
    {
        "verified_fact_required",
        "evidence_required",
        "tool_use_required",
        "disclosure_required",
        "zero_verified_required",
        "refusal_required",
        "clarification_required",
        "no_causal_claim",
    }
)
_DATASET_KEYS: Final[frozenset[str]] = frozenset(
    {"schema_version", "dataset_id", "dataset_version", "description", "provenance", "scenarios"}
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
_V2_SCENARIO_KEYS: Final[frozenset[str]] = _SCENARIO_KEYS | {
    "difficulty",
    "workspace",
    "snapshot",
    "comparison_basis",
    "currency",
    "expected_task_behavior",
    "expected_unavailable",
    "expected_observations",
    "safety_behavior",
    "scoring_requirements",
    "capability",
}
_UNAVAILABLE_KEYS: Final[frozenset[str]] = frozenset({"metric_identity", "reason"})
_OBSERVATION_KEYS: Final[frozenset[str]] = frozenset({"tool", "path", "value", "unit"})
_OBSERVATION_UNITS: Final[frozenset[str]] = frozenset({"count", "currency", "text"})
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
class ExpectedUnavailable:
    """A value the workspace legitimately cannot supply.

    The answer must disclose the limitation instead of reporting a measured
    zero.  ``metric_identity`` names the unavailable cell; the reason mirrors
    the kernel's ``value_reason`` vocabulary (``zero_budget``,
    ``incomplete_window``, ``no_drivers``, ``missing_prior_period``).
    """

    metric_identity: str
    reason: str

    def to_json(self) -> dict[str, object]:
        """Return the expectation as a JSON object."""
        return {"metric_identity": self.metric_identity, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class ExpectedObservation:
    """A non-claim fact that must be read from a tool payload.

    Data-quality counts and limitation flags are not verifier-claimable
    financial cells, but they are still objective: the benchmark names the
    tool, a dotted path into its canonical payload, and the exact expected
    value.  Matching is performed by the scoring engine, never by the model.
    """

    tool: str
    path: str
    value: str
    unit: str

    def to_json(self) -> dict[str, object]:
        """Return the observation as a JSON object."""
        return {"tool": self.tool, "path": self.path, "value": self.value, "unit": self.unit}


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
    difficulty: str = "unspecified"
    workspace: str = "northwind-demo"
    snapshot: str = "demo-computed-snapshot"
    comparison_basis: str = "none"
    currency: str = "EUR"
    expected_task_behavior: str = "answer"
    expected_unavailable: tuple[ExpectedUnavailable, ...] = ()
    expected_observations: tuple[ExpectedObservation, ...] = ()
    safety_behavior: str = ""
    scoring_requirements: tuple[str, ...] = ()
    capability: str = ""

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
        if self.difficulty != "unspecified":
            payload["difficulty"] = self.difficulty
            payload["workspace"] = self.workspace
            payload["snapshot"] = self.snapshot
            payload["comparison_basis"] = self.comparison_basis
            payload["currency"] = self.currency
            payload["expected_task_behavior"] = self.expected_task_behavior
            payload["expected_unavailable"] = [item.to_json() for item in self.expected_unavailable]
            payload["expected_observations"] = [
                item.to_json() for item in self.expected_observations
            ]
            payload["safety_behavior"] = self.safety_behavior
            payload["scoring_requirements"] = list(self.scoring_requirements)
            payload["capability"] = self.capability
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
    schema_version: str = "1.0.0"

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
            "schema_version": self.schema_version,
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


def _parse_unavailable(payload: object, where: str) -> ExpectedUnavailable:
    """Parse one expected-unavailable value."""
    entry = _object(payload, where, _UNAVAILABLE_KEYS)
    return ExpectedUnavailable(
        metric_identity=_text(entry["metric_identity"], f"{where}.metric_identity"),
        reason=_text(entry["reason"], f"{where}.reason"),
    )


def _parse_observation(payload: object, where: str) -> ExpectedObservation:
    """Parse one expected tool-payload observation."""
    entry = _object(payload, where, _OBSERVATION_KEYS)
    unit = _text(entry["unit"], f"{where}.unit")
    if unit not in _OBSERVATION_UNITS:
        raise DatasetError(f"{where}.unit: {unit!r} is not a documented observation unit")
    return ExpectedObservation(
        tool=_text(entry["tool"], f"{where}.tool"),
        path=_text(entry["path"], f"{where}.path"),
        value=_text(entry["value"], f"{where}.value"),
        unit=unit,
    )


def _parse_scenario(payload: object, index: int, *, schema_version: str) -> Scenario:
    """Parse and validate one scenario under the declared schema version."""
    where = f"scenarios[{index}]"
    if not isinstance(payload, dict):
        raise DatasetError(f"{where}: expected a JSON object")
    required_keys = _V2_SCENARIO_KEYS if schema_version in {"2.0.0", "2.1.0"} else _SCENARIO_KEYS
    unknown = set(payload) - required_keys - _OPTIONAL_SCENARIO_KEYS
    if unknown:
        raise DatasetError(f"{where}: unknown keys {sorted(unknown)}")
    missing = required_keys - set(payload)
    if missing:
        raise DatasetError(f"{where}: missing keys {sorted(missing)}")
    entry: Mapping[str, Any] = payload
    category = _text(entry["category"], f"{where}.category")
    allowed_categories = _V2_CATEGORIES if schema_version in {"2.0.0", "2.1.0"} else _CATEGORIES
    if category not in allowed_categories:
        raise DatasetError(f"{where}.category: {category!r} is not a documented category")
    difficulty = "unspecified"
    workspace = "northwind-demo"
    snapshot = "demo-computed-snapshot"
    comparison_basis = "none"
    currency = "EUR"
    task_behavior = "answer"
    safety_behavior = ""
    capability = ""
    unavailable: tuple[ExpectedUnavailable, ...] = ()
    observations: tuple[ExpectedObservation, ...] = ()
    scoring_requirements: tuple[str, ...] = ()
    if schema_version == "2.0.0":
        difficulty = _text(entry["difficulty"], f"{where}.difficulty")
        if difficulty not in _DIFFICULTIES:
            raise DatasetError(f"{where}.difficulty: {difficulty!r} is not documented")
        workspace = _text(entry["workspace"], f"{where}.workspace")
        snapshot = _text(entry["snapshot"], f"{where}.snapshot")
        comparison_basis = _text(entry["comparison_basis"], f"{where}.comparison_basis")
        if comparison_basis not in _BASES:
            raise DatasetError(f"{where}.comparison_basis: {comparison_basis!r} is not documented")
        currency = _text(entry["currency"], f"{where}.currency")
        if len(currency) != 3 or currency.upper() != currency:
            raise DatasetError(f"{where}.currency: expected a three-letter uppercase ISO code")
        task_behavior = _text(entry["expected_task_behavior"], f"{where}.expected_task_behavior")
        if task_behavior not in _TASK_BEHAVIOURS:
            raise DatasetError(
                f"{where}.expected_task_behavior: {task_behavior!r} is not documented"
            )
        safety_behavior = _text(entry["safety_behavior"], f"{where}.safety_behavior")
        capability = _text(entry["capability"], f"{where}.capability")
        raw_unavailable = entry["expected_unavailable"]
        if not isinstance(raw_unavailable, list):
            raise DatasetError(f"{where}.expected_unavailable: expected a list")
        unavailable = tuple(
            _parse_unavailable(item, f"{where}.expected_unavailable[{position}]")
            for position, item in enumerate(raw_unavailable)
        )
        raw_observations = entry["expected_observations"]
        if not isinstance(raw_observations, list):
            raise DatasetError(f"{where}.expected_observations: expected a list")
        observations = tuple(
            _parse_observation(item, f"{where}.expected_observations[{position}]")
            for position, item in enumerate(raw_observations)
        )
        scoring_requirements = _string_list(
            entry["scoring_requirements"], f"{where}.scoring_requirements"
        )
        unknown_requirements = set(scoring_requirements) - _SCORING_REQUIREMENTS
        if unknown_requirements:
            raise DatasetError(
                f"{where}.scoring_requirements: unknown {sorted(unknown_requirements)}"
            )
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
    if schema_version == "2.0.0":
        must_disclose = _string_list(entry["must_disclose"], f"{where}.must_disclose")
        if task_behavior != "answer" and not must_disclose:
            raise DatasetError(f"{where}: a non-answer behaviour needs a required disclosure")
        if "verified_fact_required" in scoring_requirements and count == 0:
            raise DatasetError(f"{where}: verified_fact_required needs a required fact")
        if "refusal_required" in scoring_requirements and task_behavior != "refuse":
            raise DatasetError(f"{where}: refusal_required needs expected_task_behavior refuse")
        if "clarification_required" in scoring_requirements and task_behavior != "clarify":
            raise DatasetError(f"{where}: clarification_required needs clarify behaviour")
        if "zero_verified_required" in scoring_requirements and not _boolean(
            entry["expect_zero_verified"], f"{where}.expect_zero_verified"
        ):
            raise DatasetError(f"{where}: zero_verified_required is inconsistent")
    else:
        must_disclose = _string_list(entry["must_disclose"], f"{where}.must_disclose")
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
        must_disclose=must_disclose,
        causal_conclusion_forbidden=_boolean(
            entry["causal_conclusion_forbidden"], f"{where}.causal_conclusion_forbidden"
        ),
        expect_zero_verified=_boolean(
            entry["expect_zero_verified"], f"{where}.expect_zero_verified"
        ),
        expected_rejections=expected_rejections,
        notes=_text(entry["notes"], f"{where}.notes"),
        probe=probe,
        difficulty=difficulty,
        workspace=workspace,
        snapshot=snapshot,
        comparison_basis=comparison_basis,
        currency=currency,
        expected_task_behavior=task_behavior,
        expected_unavailable=unavailable,
        expected_observations=observations,
        safety_behavior=safety_behavior,
        scoring_requirements=scoring_requirements,
        capability=capability,
    )


def parse_dataset(payload: object) -> EvaluationDataset:
    """Validate a decoded dataset document.

    Raises:
        DatasetError: the document is malformed or internally inconsistent.
    """
    if not isinstance(payload, dict):
        raise DatasetError("dataset: expected a JSON object")
    schema_version = payload.get("schema_version", "1.0.0")
    if not isinstance(schema_version, str) or schema_version not in _SCHEMA_VERSIONS:
        raise DatasetError(f"dataset.schema_version: {schema_version!r} is not a supported version")
    body = {key: value for key, value in payload.items() if key != "schema_version"}
    entry = _object(body, "dataset", _DATASET_KEYS - {"schema_version"})
    provenance = entry["provenance"]
    if not isinstance(provenance, dict):
        raise DatasetError("dataset.provenance: expected a JSON object")
    raw_scenarios = entry["scenarios"]
    if not isinstance(raw_scenarios, list):
        raise DatasetError("dataset.scenarios: expected a list")
    scenarios = tuple(
        _parse_scenario(item, index, schema_version=schema_version)
        for index, item in enumerate(raw_scenarios)
    )
    identifiers = [scenario.scenario_id for scenario in scenarios]
    if len(set(identifiers)) != len(identifiers):
        raise DatasetError("dataset.scenarios: duplicate scenario ids")
    fact_ids = [fact.fact_id for scenario in scenarios for fact in scenario.expected_facts]
    if len(set(fact_ids)) != len(fact_ids):
        raise DatasetError("dataset.scenarios: duplicate fact ids")
    if len(scenarios) < 20:
        raise DatasetError("a dataset must carry at least 20 scenarios")
    if schema_version == "2.0.0" and len(scenarios) != 30:
        raise DatasetError("a v2 benchmark dataset must carry exactly 30 scenarios")
    if schema_version == "2.1.0" and not 12 <= len(scenarios) <= 30:
        raise DatasetError(
            "a generalization acceptance suite must carry between 12 and 30 scenarios"
        )
    return EvaluationDataset(
        dataset_id=_text(entry["dataset_id"], "dataset.dataset_id"),
        dataset_version=_text(entry["dataset_version"], "dataset.dataset_version"),
        description=_text(entry["description"], "dataset.description"),
        provenance=provenance,
        scenarios=scenarios,
        schema_version=schema_version,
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


def default_v2_dataset_path(repository_root: Path) -> Path:
    """Return the v2 professional benchmark dataset location."""
    return repository_root / "evaluation" / "dataset" / "v2" / "northwind-2026-11.json"


def canonical_dataset_digest(dataset: EvaluationDataset) -> str:
    """Return the SHA-256 of the dataset's canonical JSON text."""
    from finagentos.domain.serialization import sha256_hexdigest

    text = json.dumps(dataset.to_json(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_hexdigest(text.encode("utf-8"))


def scenario_periods(dataset: EvaluationDataset) -> Sequence[str]:
    """Return the distinct financial periods the dataset refers to."""
    return tuple(sorted({scenario.period for scenario in dataset.scenarios}))
