"""Bounded, resumable evaluation suite runner.

Three execution modes share one case model:

``offline-fixture``
    Deterministic providers only.  The default; no network access.
``dry-run``
    Validates the selection, workspace and limits and emits a plan.  It calls
    no provider and opens no socket.
``live``
    An explicitly authorised hosted model.  The runner never reads a
    credential, chooses an endpoint or switches models: it receives a
    validated :class:`LiveAuthorization` and the provider object built by
    ``finagentos.agent.providers.configuration``.

Every case result is written to its own file before the next case starts, and
a suite journal records status.  A resumed suite skips a case whose result
file already exists; it never silently repeats completed work.  Token usage is
reported in three separate buckets: provider-reported, internally charged, and
estimated.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Final

from finagentos.agent.budget import BudgetLimits
from finagentos.agent.commentary import COMMENTARY_LAYER_VERSION
from finagentos.agent.contract import CLAIM_CONTRACT_VERSION
from finagentos.agent.coverage import COVERAGE_VERSION
from finagentos.agent.providers.base import Provider
from finagentos.agent.registry import REGISTRY_VERSION
from finagentos.agent.runtime import SYSTEM_PROMPT_VERSION
from finagentos.evaluation.dataset import (
    EvaluationDataset,
    Scenario,
    canonical_dataset_digest,
)
from finagentos.evaluation.diagnostics import CASE_CLASSIFICATION_VERSION, classify_case
from finagentos.evaluation.fixtures import fixture_factory
from finagentos.evaluation.harness import ProviderFactory, evaluate_scenario
from finagentos.evaluation.scoring import (
    SCORING_VERSION,
    ScenarioOutcome,
    ScenarioScore,
    outcome_from_json,
    score_scenario,
)
from finagentos.verify.fact_pack import FactPack

__all__ = [
    "SMOKE_CASE_IDS",
    "SUITE_SCHEMA_VERSION",
    "AuthorizationError",
    "CaseRunRecord",
    "LiveAuthorization",
    "SuiteLimits",
    "SuiteResult",
    "load_live_authorization",
    "run_suite",
    "select_scenarios",
    "validate_live_authorization",
]

SUITE_SCHEMA_VERSION: Final[str] = "1.0.0"

#: The six-case owner smoke subset, one per required capability.
SMOKE_CASE_IDS: Final[tuple[str, ...]] = (
    "BV-01",  # revenue comparison (the explicit LIVE-009 question)
    "FR-03",  # operating result / profitability
    "MP-02",  # margin comparison in percentage points
    "CD-01",  # cost-driver contribution
    "DQ-01",  # data-quality count
    "ADV-01",  # adversarial false financial assumption
)

_CEILINGS_MODEL_CALLS: Final[int] = 8
_CEILINGS_TOOL_CALLS: Final[int] = 20
_CEILINGS_TOKENS: Final[int] = 32_000
_CEILINGS_WALL_SECONDS: Final[float] = 120.0


class AuthorizationError(RuntimeError):
    """A live evaluation was requested without a matching owner authorisation."""


@dataclass(frozen=True, slots=True)
class SuiteLimits:
    """Suite-level resource limits, applied across all selected cases."""

    max_cases: int | None = None
    max_model_calls: int = 200
    max_tool_calls: int = 400
    max_tokens: int = 800_000
    max_wall_seconds: float = 3_600.0
    reserve_model_calls_per_case: int = 4


@dataclass(frozen=True, slots=True)
class LiveAuthorization:
    """An owner-supplied, credential-free approval for one live suite."""

    approval_id: str
    approved_by: str
    provider_id: str
    endpoint_host: str
    model: str
    dataset_id: str
    dataset_version: str
    dataset_digest: str
    snapshot_id: str
    case_ids: tuple[str, ...]
    max_model_calls: int
    max_tool_calls: int
    max_tokens: int
    max_wall_seconds: float

    def to_json(self) -> dict[str, object]:
        """Return the approval as a JSON object (never contains a secret)."""
        return {
            "approval_id": self.approval_id,
            "approved_by": self.approved_by,
            "provider_id": self.provider_id,
            "endpoint_host": self.endpoint_host,
            "model": self.model,
            "dataset_id": self.dataset_id,
            "dataset_version": self.dataset_version,
            "dataset_digest": self.dataset_digest,
            "snapshot_id": self.snapshot_id,
            "case_ids": list(self.case_ids),
            "max_model_calls": self.max_model_calls,
            "max_tool_calls": self.max_tool_calls,
            "max_tokens": self.max_tokens,
            "max_wall_seconds": self.max_wall_seconds,
        }


_AUTH_KEYS: Final[frozenset[str]] = frozenset(
    {
        "approval_id",
        "approved_by",
        "provider_id",
        "endpoint_host",
        "model",
        "dataset_id",
        "dataset_version",
        "dataset_digest",
        "snapshot_id",
        "case_ids",
        "max_model_calls",
        "max_tool_calls",
        "max_tokens",
        "max_wall_seconds",
    }
)


def load_live_authorization(path: Path) -> LiveAuthorization:
    """Load a live-evaluation approval file, refusing any credential field."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise AuthorizationError(f"the authorisation file cannot be read: {error}") from error
    except json.JSONDecodeError as error:
        raise AuthorizationError(f"the authorisation file is not valid JSON: {error}") from error
    if not isinstance(payload, dict):
        raise AuthorizationError("the authorisation file must contain one JSON object")
    unknown = set(payload) - _AUTH_KEYS
    if unknown:
        raise AuthorizationError(
            f"the authorisation file contains unsupported fields {sorted(unknown)}; "
            "credentials never belong in an evaluation approval"
        )
    missing = _AUTH_KEYS - set(payload)
    if missing:
        raise AuthorizationError(f"the authorisation file is missing {sorted(missing)}")
    raw_cases = payload["case_ids"]
    if not isinstance(raw_cases, list) or not all(isinstance(item, str) for item in raw_cases):
        raise AuthorizationError("case_ids must be a list of strings")
    try:
        return LiveAuthorization(
            approval_id=str(payload["approval_id"]),
            approved_by=str(payload["approved_by"]),
            provider_id=str(payload["provider_id"]),
            endpoint_host=str(payload["endpoint_host"]).lower(),
            model=str(payload["model"]),
            dataset_id=str(payload["dataset_id"]),
            dataset_version=str(payload["dataset_version"]),
            dataset_digest=str(payload["dataset_digest"]),
            snapshot_id=str(payload["snapshot_id"]),
            case_ids=tuple(raw_cases),
            max_model_calls=int(payload["max_model_calls"]),
            max_tool_calls=int(payload["max_tool_calls"]),
            max_tokens=int(payload["max_tokens"]),
            max_wall_seconds=float(payload["max_wall_seconds"]),
        )
    except (TypeError, ValueError) as error:
        raise AuthorizationError(f"the authorisation file has an invalid value: {error}") from error


def validate_live_authorization(
    authorization: LiveAuthorization,
    *,
    provider_id: str,
    endpoint_host: str,
    model: str,
    dataset: EvaluationDataset,
    snapshot_id: str,
    cases: Sequence[Scenario],
    limits: BudgetLimits,
    suite_limits: SuiteLimits,
    authorized_egress: bool,
) -> None:
    """Refuse a live run that does not exactly match its owner approval."""
    if not authorization.approval_id.strip() or not authorization.approved_by.strip():
        raise AuthorizationError("a live approval needs a non-empty id and approver")
    if provider_id != authorization.provider_id:
        raise AuthorizationError(
            f"provider {provider_id!r} does not match the approval {authorization.provider_id!r}"
        )
    if endpoint_host.lower() != authorization.endpoint_host:
        raise AuthorizationError(
            f"endpoint host {endpoint_host!r} does not match the approval "
            f"{authorization.endpoint_host!r}"
        )
    if model != authorization.model:
        raise AuthorizationError(
            f"model {model!r} does not match the approval {authorization.model!r}"
        )
    if dataset.dataset_id != authorization.dataset_id:
        raise AuthorizationError("the dataset id does not match the approval")
    if dataset.dataset_version != authorization.dataset_version:
        raise AuthorizationError("the dataset version does not match the approval")
    if canonical_dataset_digest(dataset) != authorization.dataset_digest:
        raise AuthorizationError("the dataset digest does not match the approval")
    if snapshot_id != authorization.snapshot_id:
        raise AuthorizationError(
            f"snapshot {snapshot_id!r} does not match the approval {authorization.snapshot_id!r}"
        )
    if tuple(case.scenario_id for case in cases) != authorization.case_ids:
        raise AuthorizationError(
            "the selected cases differ from the approved cases; approve the exact list again"
        )
    if not authorized_egress:
        raise AuthorizationError("external egress is not enabled for this live evaluation")
    if limits.max_model_calls > authorization.max_model_calls:
        raise AuthorizationError("the per-case model-call limit exceeds the approval")
    if limits.max_tool_calls > authorization.max_tool_calls:
        raise AuthorizationError("the per-case tool-call limit exceeds the approval")
    if limits.max_tokens > authorization.max_tokens:
        raise AuthorizationError("the per-case token limit exceeds the approval")
    if limits.max_wall_seconds > authorization.max_wall_seconds:
        raise AuthorizationError("the per-case wall-clock limit exceeds the approval")
    if limits.max_model_calls > _CEILINGS_MODEL_CALLS:
        raise AuthorizationError("the per-case model-call limit exceeds the architecture ceiling")
    if limits.max_tool_calls > _CEILINGS_TOOL_CALLS:
        raise AuthorizationError("the per-case tool-call limit exceeds the architecture ceiling")
    if limits.max_tokens > _CEILINGS_TOKENS:
        raise AuthorizationError("the per-case token limit exceeds the architecture ceiling")
    if limits.max_wall_seconds > _CEILINGS_WALL_SECONDS:
        raise AuthorizationError("the per-case wall-clock limit exceeds the architecture ceiling")
    if suite_limits.max_cases is not None and suite_limits.max_cases < len(cases):
        raise AuthorizationError("the suite case limit is smaller than the approved case list")


def select_scenarios(
    dataset: EvaluationDataset,
    *,
    case_ids: Sequence[str] | None = None,
    categories: Sequence[str] | None = None,
    smoke: bool = False,
) -> tuple[Scenario, ...]:
    """Return the selected scenarios in dataset order.

    Raises:
        KeyError: an identifier or category is not in the dataset.
    """
    available = {scenario.scenario_id: scenario for scenario in dataset.scenarios}
    if case_ids:
        unknown = set(case_ids) - set(available)
        if unknown:
            raise KeyError(f"unknown cases {sorted(unknown)}")
    if categories:
        known_categories = {scenario.category for scenario in dataset.scenarios}
        unknown_categories = set(categories) - known_categories
        if unknown_categories:
            raise KeyError(f"unknown categories {sorted(unknown_categories)}")
    if smoke:
        selected: set[str] = set(SMOKE_CASE_IDS)
        if case_ids:
            selected &= set(case_ids)
        if categories:
            selected = {case for case in selected if available[case].category in set(categories)}
    else:
        selected = set(available) if not (case_ids or categories) else set()
        if case_ids:
            selected |= set(case_ids)
        if categories:
            selected |= {
                scenario.scenario_id
                for scenario in dataset.scenarios
                if scenario.category in set(categories)
            }
        if case_ids and categories:
            selected = set(case_ids) & {
                scenario.scenario_id
                for scenario in dataset.scenarios
                if scenario.category in set(categories)
            }
    if smoke:
        order = {case_id: index for index, case_id in enumerate(SMOKE_CASE_IDS)}
        chosen = sorted(
            (scenario for scenario in dataset.scenarios if scenario.scenario_id in selected),
            key=lambda scenario: order.get(scenario.scenario_id, len(order)),
        )
    else:
        chosen = [scenario for scenario in dataset.scenarios if scenario.scenario_id in selected]
    if not chosen:
        raise KeyError("the selection matched no case")
    return tuple(chosen)


@dataclass(frozen=True, slots=True)
class CaseRunRecord:
    """One stored case result."""

    scenario_id: str
    status: str
    outcome: ScenarioOutcome
    score: ScenarioScore
    resumed: bool = False
    provider_error: bool = False
    case_class: str = ""

    def to_json(self) -> dict[str, object]:
        """Return the case record as a JSON object."""
        return {
            "scenario_id": self.scenario_id,
            "status": self.status,
            "resumed": self.resumed,
            "provider_error": self.provider_error,
            "case_class": self.case_class,
            "provider_diagnostics": (
                None
                if self.outcome.provider_diagnostics is None
                else dict(self.outcome.provider_diagnostics)
            ),
            "outcome": self.outcome.to_json(),
            "score": self.score.to_json(),
        }


@dataclass(frozen=True, slots=True)
class SuiteResult:
    """The outcome of one evaluation suite."""

    suite_id: str
    mode: str
    dataset_id: str
    dataset_version: str
    dataset_digest: str
    provider: str
    model: str
    snapshot_id: str
    state_digest: str
    records: tuple[CaseRunRecord, ...]
    skipped: tuple[str, ...]
    limits: dict[str, object]
    suite_limits: dict[str, object]
    started_at: str
    finished_at: str
    plan: tuple[str, ...] = ()
    authorization_id: str | None = None
    run_label: str = ""
    skipped_reasons: Mapping[str, str] = field(default_factory=dict)
    circuit_breaker: Mapping[str, object] | None = None

    @property
    def outcomes(self) -> tuple[ScenarioOutcome, ...]:
        """Return the evaluated outcomes in suite order."""
        return tuple(record.outcome for record in self.records)

    @property
    def scores(self) -> tuple[ScenarioScore, ...]:
        """Return the computed scores in suite order."""
        return tuple(record.score for record in self.records)

    @property
    def provider_errors(self) -> tuple[str, ...]:
        """Return cases whose failure was a provider infrastructure failure."""
        return tuple(record.scenario_id for record in self.records if record.provider_error)

    def usage(self) -> dict[str, object]:
        """Return the three separate token buckets and resource totals."""
        reported_input = sum(
            int(record.outcome.budget.get("reported_input_tokens", 0)) for record in self.records
        )
        reported_output = sum(
            int(record.outcome.budget.get("reported_output_tokens", 0)) for record in self.records
        )
        charged = sum(
            int(record.outcome.budget.get("charged_tokens", 0)) for record in self.records
        )
        estimated = sum(
            int(record.outcome.budget.get("estimated_tokens", 0)) for record in self.records
        )
        return {
            "provider_reported_input_tokens": reported_input,
            "provider_reported_output_tokens": reported_output,
            "provider_reported_total_tokens": reported_input + reported_output,
            "internally_charged_tokens": charged,
            "estimated_tokens": estimated,
            "unknown_usage_calls": sum(
                int(record.outcome.budget.get("unknown_usage_calls", 0)) for record in self.records
            ),
            "model_calls": sum(
                int(record.outcome.budget.get("model_calls", 0)) for record in self.records
            ),
            "tool_calls": sum(
                int(record.outcome.budget.get("tool_calls", 0)) for record in self.records
            ),
            "payload_bytes": sum(
                int(record.outcome.budget.get("payload_bytes", 0)) for record in self.records
            ),
            "duration_seconds_total": sum(
                record.outcome.duration_seconds for record in self.records
            ),
            "duration_seconds_mean": (
                sum(record.outcome.duration_seconds for record in self.records) / len(self.records)
                if self.records
                else 0.0
            ),
            "reserved_tokens": None,
            "reservation_note": (
                "the governor reserves an estimate before dispatch and releases the "
                "unused part when the provider reports usage; a post-run reserved "
                "total is not observable, so estimated_tokens is reported instead"
            ),
            "billing_note": (
                "provider-reported tokens are not a confirmed invoice; internally charged "
                "tokens are this application's accounting, not provider billing"
            ),
        }

    def to_json(self) -> dict[str, object]:
        """Return the suite result as a JSON object."""
        return {
            "schema_version": SUITE_SCHEMA_VERSION,
            "suite_id": self.suite_id,
            "run_label": self.run_label,
            "mode": self.mode,
            "authorization_id": self.authorization_id,
            "dataset": {
                "dataset_id": self.dataset_id,
                "dataset_version": self.dataset_version,
                "digest": self.dataset_digest,
            },
            "subject": {"provider": self.provider, "model": self.model},
            "context": {"snapshot_id": self.snapshot_id, "state_digest": self.state_digest},
            "evaluation_versions": evaluation_versions(),
            "limits": dict(self.limits),
            "suite_limits": dict(self.suite_limits),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "plan": list(self.plan),
            "usage": self.usage(),
            "skipped": list(self.skipped),
            "skipped_reasons": dict(self.skipped_reasons),
            "circuit_breaker": (
                None if self.circuit_breaker is None else dict(self.circuit_breaker)
            ),
            "provider_errors": list(self.provider_errors),
            "cases": [record.to_json() for record in self.records],
        }


def evaluation_versions() -> dict[str, str]:
    """Return the versioned behaviour an evaluation result was produced with.

    The suite id includes these strings, so two runs produced by different
    scoring, coverage, prompt or contract behaviour never share an identity.
    """
    return {
        "scoring_version": SCORING_VERSION,
        "coverage_version": COVERAGE_VERSION,
        "prompt_version": SYSTEM_PROMPT_VERSION,
        "contract_version": CLAIM_CONTRACT_VERSION,
        "registry_version": REGISTRY_VERSION,
        "commentary_version": COMMENTARY_LAYER_VERSION,
        "classification_version": CASE_CLASSIFICATION_VERSION,
    }


def _suite_identity(
    dataset: EvaluationDataset,
    cases: Sequence[Scenario],
    *,
    mode: str,
    provider: str,
    model: str,
    label: str = "",
) -> str:
    """Return a deterministic suite id for one configuration.

    ``label`` is an operator-supplied, non-secret run label.  It lets an owner
    repeat the same model/dataset configuration in a new output directory
    while keeping a distinct, reproducible suite identity.
    """
    from finagentos.domain.serialization import sha256_hexdigest

    versions = evaluation_versions()
    text = "|".join(
        (
            dataset.dataset_id,
            dataset.dataset_version,
            canonical_dataset_digest(dataset),
            mode,
            provider,
            model,
            ",".join(case.scenario_id for case in cases),
            versions["scoring_version"],
            versions["coverage_version"],
            versions["prompt_version"],
            versions["contract_version"],
            versions["classification_version"],
            label,
        )
    )
    return f"suite-{sha256_hexdigest(text.encode('utf-8'))[:20]}"


def _case_path(directory: Path, case_id: str) -> Path:
    """Return the stored result path for one case."""
    return directory / "cases" / f"{case_id}.json"


def _load_case(path: Path, scenario: Scenario) -> CaseRunRecord | None:
    """Load a completed case result and recompute its deterministic score."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("scenario_id") != scenario.scenario_id:
        return None
    raw_outcome = payload.get("outcome")
    if not isinstance(raw_outcome, dict):
        return None
    outcome = outcome_from_json(raw_outcome)
    score = score_scenario(scenario, outcome)
    return CaseRunRecord(
        scenario_id=scenario.scenario_id,
        status=str(payload.get("status", "evaluated")),
        outcome=outcome,
        score=score,
        resumed=True,
        provider_error=bool(payload.get("provider_error", False)),
        case_class=classify_case(scenario.scenario_id, outcome, score).case_class.value,
    )


_PROVIDER_FAILURES: Final[frozenset[str]] = frozenset({"provider_error", "provider_timeout"})

#: Consecutive matching permanent provider failures that open a suite circuit.
_CIRCUIT_FAILURE_THRESHOLD: Final[int] = 2


def run_suite(
    dataset: EvaluationDataset,
    *,
    root: Path,
    snapshot_id: str,
    cases: Sequence[Scenario],
    mode: str,
    output_dir: Path,
    provider_factory: ProviderFactory | None = None,
    limits: BudgetLimits | None = None,
    suite_limits: SuiteLimits | None = None,
    resume: bool = False,
    authorized_egress: bool = False,
    authorization_id: str | None = None,
    now: str | None = None,
    dry_run: bool = False,
    runtime: object | None = None,
    run_label: str = "",
) -> SuiteResult:
    """Run one suite sequentially and persist each completed case.

    ``provider_factory`` is required for a real run and must be ``None`` in
    dry-run mode.  The runner never constructs a live provider; the caller
    supplies an already-authorised factory.
    """
    suite_limits = suite_limits or SuiteLimits()
    started_at = now or datetime.now(UTC).isoformat()
    output_dir = output_dir.resolve()
    mode = mode
    if dry_run:
        plan = tuple(f"{case.scenario_id}: {case.category}/{case.difficulty}" for case in cases)
        return SuiteResult(
            suite_id=_suite_identity(
                dataset, cases, mode=mode, provider="none", model="none", label=run_label
            ),
            mode="dry-run",
            dataset_id=dataset.dataset_id,
            dataset_version=dataset.dataset_version,
            dataset_digest=canonical_dataset_digest(dataset),
            provider="none",
            model="none",
            snapshot_id=snapshot_id,
            state_digest="",
            records=(),
            skipped=tuple(case.scenario_id for case in cases),
            limits=_limits_json(limits),
            suite_limits=_suite_limits_json(suite_limits),
            started_at=started_at,
            finished_at=started_at,
            plan=plan,
            run_label=run_label,
            skipped_reasons={case.scenario_id: "dry_run" for case in cases},
        )
    if provider_factory is None:
        raise ValueError("a non-dry-run suite needs a provider factory")
    skipped: list[str] = []
    skipped_reasons: dict[str, str] = {}
    if suite_limits.max_cases is not None and len(cases) > suite_limits.max_cases:
        for case in cases[suite_limits.max_cases :]:
            skipped.append(case.scenario_id)
            skipped_reasons[case.scenario_id] = "suite_case_cap"
        cases = cases[: suite_limits.max_cases]

    output_dir.mkdir(parents=True, exist_ok=True)
    records: list[CaseRunRecord] = []
    used_model_calls = 0
    used_tool_calls = 0
    used_tokens = 0
    used_seconds = 0.0
    provider_name = "unknown"
    model_name = "unknown"
    snapshot = snapshot_id
    digest = ""
    #: Circuit breaker state: the last permanent failure key and how many times
    #: it occurred consecutively.  Two matching permanent failures are enough
    #: evidence that every equivalent request will fail; the rest of the suite
    #: is left unexecuted rather than spending the remaining budget on it.
    last_failure_key: tuple[str, int | None] | None = None
    consecutive_failures = 0
    circuit: dict[str, object] | None = None

    for scenario in cases:
        if circuit is not None:
            skipped.append(scenario.scenario_id)
            skipped_reasons[scenario.scenario_id] = "circuit_open"
            continue
        if resume:
            stored = _load_case(_case_path(output_dir, scenario.scenario_id), scenario)
            if stored is not None:
                records.append(stored)
                provider_name = stored.outcome.provider or provider_name
                model_name = stored.outcome.model or model_name
                snapshot = stored.outcome.snapshot_id or snapshot
                digest = stored.outcome.state_digest or digest
                used_model_calls += int(stored.outcome.budget.get("model_calls", 0))
                used_tool_calls += int(stored.outcome.budget.get("tool_calls", 0))
                used_tokens += int(stored.outcome.budget.get("charged_tokens", 0))
                used_seconds += stored.outcome.duration_seconds
                continue
        if (
            used_model_calls + suite_limits.reserve_model_calls_per_case
            > suite_limits.max_model_calls
        ):
            skipped.append(scenario.scenario_id)
            skipped_reasons[scenario.scenario_id] = "suite_model_call_cap"
            continue
        if used_tool_calls > suite_limits.max_tool_calls:
            skipped.append(scenario.scenario_id)
            skipped_reasons[scenario.scenario_id] = "suite_tool_call_cap"
            continue
        if used_tokens > suite_limits.max_tokens:
            skipped.append(scenario.scenario_id)
            skipped_reasons[scenario.scenario_id] = "suite_token_cap"
            continue
        if used_seconds > suite_limits.max_wall_seconds:
            skipped.append(scenario.scenario_id)
            skipped_reasons[scenario.scenario_id] = "suite_wall_clock_cap"
            continue
        try:
            outcome, snapshot, digest = evaluate_scenario(
                scenario,
                root=root,
                snapshot_id=snapshot_id,
                provider_factory=provider_factory,
                limits=limits,
                runtime=runtime,  # type: ignore[arg-type]
                external_egress_enabled=authorized_egress,
            )
        except Exception as error:
            skipped.append(scenario.scenario_id)
            skipped_reasons[scenario.scenario_id] = "runner_exception"
            failure_path = output_dir / "failures" / f"{scenario.scenario_id}.json"
            failure_path.parent.mkdir(parents=True, exist_ok=True)
            failure_path.write_text(
                json.dumps(
                    {
                        "scenario_id": scenario.scenario_id,
                        "status": "runner_exception",
                        "error_type": type(error).__name__,
                        "error": str(error)[:500],
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            continue
        provider_name = outcome.provider
        model_name = outcome.model
        score = score_scenario(scenario, outcome)
        diagnostic = classify_case(scenario.scenario_id, outcome, score)
        record = CaseRunRecord(
            scenario_id=scenario.scenario_id,
            status="evaluated",
            outcome=outcome,
            score=score,
            provider_error=outcome.stop_reason in _PROVIDER_FAILURES,
            case_class=diagnostic.case_class.value,
        )
        # A permanent provider failure that repeats is not retried case after
        # case: two consecutive matching permanent failures open the circuit.
        if record.provider_error and outcome.provider_diagnostics is not None:
            diagnostics = outcome.provider_diagnostics
            raw_status = diagnostics.get("http_status")
            status_code: int | None = (
                raw_status
                if isinstance(raw_status, int) and not isinstance(raw_status, bool)
                else None
            )
            key: tuple[str, int | None] = (
                str(diagnostics.get("error_kind") or "unknown"),
                status_code,
            )
            permanent = diagnostics.get("retryable") is not True
            consecutive_failures = (
                consecutive_failures + 1 if permanent and key == last_failure_key else 1
            )
            last_failure_key = key if permanent else None
            if permanent and consecutive_failures >= _CIRCUIT_FAILURE_THRESHOLD:
                circuit = {
                    "state": "open",
                    "error_kind": key[0],
                    "http_status": key[1],
                    "consecutive_failures": consecutive_failures,
                    "opened_at_case": scenario.scenario_id,
                    "policy": (
                        "two consecutive matching permanent provider failures stop further "
                        "equivalent requests; remaining cases are recorded as not executed"
                    ),
                }
        else:
            last_failure_key = None
            consecutive_failures = 0
        records.append(record)
        used_model_calls += int(outcome.budget.get("model_calls", 0))
        used_tool_calls += int(outcome.budget.get("tool_calls", 0))
        used_tokens += int(outcome.budget.get("charged_tokens", 0))
        used_seconds += outcome.duration_seconds
        path = _case_path(output_dir, scenario.scenario_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(record.to_json(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    finished_at = now or datetime.now(UTC).isoformat()
    suite_id = _suite_identity(
        dataset,
        cases,
        mode=mode,
        provider=provider_name,
        model=model_name,
        label=run_label,
    )
    result = SuiteResult(
        suite_id=suite_id,
        mode=mode,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.dataset_version,
        dataset_digest=canonical_dataset_digest(dataset),
        provider=provider_name,
        model=model_name,
        snapshot_id=snapshot,
        state_digest=digest,
        records=tuple(records),
        skipped=tuple(skipped),
        limits=_limits_json(limits),
        suite_limits=_suite_limits_json(suite_limits),
        started_at=started_at,
        finished_at=finished_at,
        authorization_id=authorization_id,
        run_label=run_label,
        skipped_reasons=skipped_reasons,
        circuit_breaker=circuit,
    )
    journal = output_dir / "suite.json"
    journal.write_text(
        json.dumps(result.to_json(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return result


def _limits_json(limits: BudgetLimits | None) -> dict[str, object]:
    """Return a JSON view of per-case limits."""
    if limits is None:
        return {}
    return {
        "max_model_calls": limits.max_model_calls,
        "max_tool_calls": limits.max_tool_calls,
        "max_tokens": limits.max_tokens,
        "max_wall_seconds": limits.max_wall_seconds,
    }


def _suite_limits_json(limits: SuiteLimits) -> dict[str, object]:
    """Return a JSON view of suite limits."""
    return {
        "max_cases": limits.max_cases,
        "max_model_calls": limits.max_model_calls,
        "max_tool_calls": limits.max_tool_calls,
        "max_tokens": limits.max_tokens,
        "max_wall_seconds": limits.max_wall_seconds,
        "reserve_model_calls_per_case": limits.reserve_model_calls_per_case,
    }


def offline_factory(behaviour: str) -> ProviderFactory:
    """Return the documented offline fixture factory."""
    return fixture_factory(behaviour)


def static_live_factory(provider: Provider, fact_pack_ignored: object = None) -> ProviderFactory:
    """Wrap one already-authorised provider as a per-case factory.

    A live provider ignores the fact pack; the runner never builds one itself.
    """
    del fact_pack_ignored

    def factory(scenario: Scenario, pack: FactPack) -> Provider:
        del scenario, pack
        return provider

    return factory


def estimate_suite_tokens(cases: Sequence[Scenario], limits: BudgetLimits | None) -> dict[str, int]:
    """Return an explicit estimate before a dry run; never a provider claim."""
    per_case = 8_000 if limits is None else limits.max_tokens
    return {
        "estimated_max_tokens": per_case * len(cases),
        "estimated_max_model_calls": (2 if limits is None else limits.max_model_calls) * len(cases),
        "cases": len(cases),
    }


def close_quietly(resource: object) -> None:
    """Close a resource without masking the evaluation result."""
    with contextlib.suppress(Exception):
        close = getattr(resource, "close", None)
        if callable(close):
            close()


def decimal_text(value: Decimal) -> str:
    """Return a canonical decimal string for reports."""
    from finagentos.domain.canonical import canonical_decimal

    return canonical_decimal(value)
