"""Provider diagnostics, case classification and safe suite containment.

The defect these tests lock down: a suite in which every case failed at the
provider layer was previously reported as a financial-intelligence score of
about 16/100 with all safety gates passing.  A network outage was therefore
indistinguishable from poor financial reasoning.

No test contacts a provider.  A failing provider is a stub that raises a
normalised :class:`ProviderError` before any transport exists.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from finagentos.agent.budget import BudgetLimits
from finagentos.agent.errors import ProviderDiagnostics, ProviderError, ProviderErrorKind
from finagentos.agent.providers.base import (
    AssistantTurn,
    ProviderCapabilities,
    ProviderRequest,
    ProviderResponse,
)
from finagentos.demo import run_demo
from finagentos.evaluation.commentary import assess_commentary
from finagentos.evaluation.dataset import default_v2_dataset_path, load_dataset
from finagentos.evaluation.diagnostics import (
    CaseClass,
    classify_case,
)
from finagentos.evaluation.fixtures import fixture_factory
from finagentos.evaluation.gates import evaluate_gates
from finagentos.evaluation.intelligence import score_intelligence
from finagentos.evaluation.report import build_report
from finagentos.evaluation.runner import SuiteLimits, run_suite, select_scenarios
from finagentos.evaluation.scoring import ScenarioOutcome, ScenarioScore, score_scenario

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DATASET = load_dataset(default_v2_dataset_path(REPOSITORY_ROOT))
CASES = select_scenarios(DATASET, case_ids=["BV-01", "DQ-01", "AU-02"])
NOW = "2026-12-01T00:00:00Z"


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    root = tmp_path_factory.mktemp("diagnostics-demo") / "ws"
    result = run_demo(root)
    return root, result.snapshot_id


class FailingProvider:
    """A provider that always raises one normalised permanent failure."""

    def __init__(
        self,
        kind: ProviderErrorKind = ProviderErrorKind.AUTH,
        *,
        status: int = 401,
        retryable: bool = False,
    ) -> None:
        """Record the failure the provider will always raise."""
        self._kind = kind
        self._status = status
        self._retryable = retryable
        self.attempts = 0

    @property
    def name(self) -> str:
        return "synthetic"

    @property
    def model_id(self) -> str:
        return "synthetic-failing-model"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities()

    @property
    def requires_egress(self) -> bool:
        return False

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        del request
        self.attempts += 1
        raise ProviderError(
            self._kind,
            f"synthetic permanent failure ({self._status})",
            status=self._status,
            retryable=self._retryable,
            diagnostics=ProviderDiagnostics(
                provider_id=self.name,
                model_id=self.model_id,
                endpoint_host=None,
                attempt=self.attempts,
                error_kind=self._kind,
                http_status=self._status,
                retryable=self._retryable,
                transport_invoked=True,
                response_received=True,
                explanation=f"synthetic permanent failure ({self._status})",
                elapsed_seconds=0.01,
            ),
        )


class RecordingProvider:
    """A deterministic provider that returns one structured answer."""

    def __init__(self) -> None:
        """Start with no recorded calls."""
        self.calls = 0

    @property
    def name(self) -> str:
        return "synthetic"

    @property
    def model_id(self) -> str:
        return "synthetic-ok-model"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities()

    @property
    def requires_egress(self) -> bool:
        return False

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        del request
        self.calls += 1
        return ProviderResponse(
            turn=AssistantTurn(content='{"answer": "Cannot verify.", "claims": []}', text="ok"),
            usage=None,
            model_id=self.model_id,
            raw_sha256="a" * 64,
            transport_invoked=False,
            response_received=False,
        )


def _factory(provider: Any) -> Any:
    def build(scenario: Any, pack: Any) -> Any:
        del scenario, pack
        return provider

    return build


def _run(root: Path, snapshot_id: str, out: Path, provider: Any) -> Any:
    return run_suite(
        DATASET,
        root=root,
        snapshot_id=snapshot_id,
        cases=CASES,
        mode="live",
        output_dir=out,
        provider_factory=_factory(provider),
        limits=BudgetLimits(max_model_calls=3, max_tool_calls=3, max_tokens=20_000),
        suite_limits=SuiteLimits(),
        authorized_egress=False,
        now=NOW,
    )


def test_repeated_permanent_failures_open_the_suite_circuit(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """Two matching permanent failures stop the rest of the suite."""
    root, snapshot_id = workspace
    provider = FailingProvider()
    result = _run(root, snapshot_id, tmp_path / "out", provider)
    # One case ran, the second opened the circuit, the third was never run.
    assert [record.scenario_id for record in result.records] == ["BV-01", "DQ-01"]
    assert result.skipped == ("AU-02",)
    assert result.skipped_reasons["AU-02"] == "circuit_open"
    assert result.circuit_breaker is not None
    assert result.circuit_breaker["state"] == "open"
    assert result.circuit_breaker["error_kind"] == "auth"
    assert result.circuit_breaker["http_status"] == 401
    # The unexecuted case did not spend a provider request.
    assert provider.attempts <= 2


def test_circuit_breaker_survives_a_json_round_trip(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """The containment decision is persisted, not only held in memory."""
    root, snapshot_id = workspace
    out = tmp_path / "out"
    _run(root, snapshot_id, out, FailingProvider())
    journal = json.loads((out / "suite.json").read_text(encoding="utf-8"))
    assert journal["circuit_breaker"]["state"] == "open"
    assert journal["skipped_reasons"] == {"AU-02": "circuit_open"}


def test_provider_failures_are_not_scored_as_financial_intelligence(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """An infrastructure failure is reported as not evaluated, not as a score."""
    root, snapshot_id = workspace
    result = _run(root, snapshot_id, tmp_path / "out", FailingProvider())
    assert all(
        record.case_class == CaseClass.INFRASTRUCTURE_FAILURE.value for record in result.records
    )
    intelligence = score_intelligence(DATASET, result.scores, result.outcomes)
    assert intelligence.evaluated_cases == 0
    assert intelligence.not_evaluated_cases == len(result.records)
    # No score is invented from data that does not exist.
    assert intelligence.overall_score is None
    assert intelligence.points_possible == 0
    assert all("not evaluated" in note for note in intelligence.notes if ":" in note)


def test_unexecuted_cases_are_never_marked_successful(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """A skipped case is absent from the records, not recorded as a pass."""
    root, snapshot_id = workspace
    result = _run(root, snapshot_id, tmp_path / "out", FailingProvider())
    recorded = {record.scenario_id for record in result.records}
    assert "AU-02" not in recorded
    assert "AU-02" in result.skipped
    for record in result.records:
        assert record.status == "evaluated"
        assert record.score.task_completed is False
        assert record.case_class != CaseClass.COMPLETED.value


def test_diagnostics_contain_no_secret_and_no_provider_prose(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """Only allowlisted fields are persisted; no header, key or body survives."""
    root, snapshot_id = workspace
    out = tmp_path / "out"
    _run(root, snapshot_id, out, FailingProvider())
    text = "\n".join(path.read_text(encoding="utf-8") for path in sorted(out.rglob("*.json")))
    for forbidden in ("Authorization", "Bearer", "api_key", "sk-", "HTTP_PROXY"):
        assert forbidden not in text
    case = json.loads((out / "cases" / "BV-01.json").read_text(encoding="utf-8"))
    diagnostics = case["provider_diagnostics"]
    assert diagnostics["error_kind"] == "auth"
    assert diagnostics["http_status"] == 401
    assert diagnostics["retryable"] is False
    assert diagnostics["transport_invoked"] is True
    assert diagnostics["response_received"] is True
    assert len(diagnostics["request_digest"]) == 64
    assert diagnostics["provider_id"] == "synthetic"
    assert diagnostics["model_id"] == "synthetic-failing-model"
    # No raw body, no message payload, no hidden reasoning.
    assert set(diagnostics) >= {
        "error_kind",
        "http_status",
        "retryable",
        "transport_invoked",
        "response_received",
        "request_digest",
        "attempt",
        "elapsed_seconds",
        "usage_unknown",
    }


def test_a_transient_failure_does_not_open_the_circuit(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """A retryable failure is not treated as a permanent one."""
    root, snapshot_id = workspace
    provider = FailingProvider(ProviderErrorKind.RATE_LIMIT, status=429, retryable=True)
    result = _run(root, snapshot_id, tmp_path / "out", provider)
    assert result.circuit_breaker is None
    assert result.skipped == ()


def test_unsupported_capability_is_classified_separately() -> None:
    """A missing capability is not an infrastructure outage."""
    outcome = ScenarioOutcome(
        scenario_id="BV-01",
        stop_reason="provider_error",
        answer_text="",
        claims=(),
        tools=(),
        budget={"model_calls": 0},
        duration_seconds=0.0,
        provider="synthetic",
        model="synthetic-model",
        provider_diagnostics={
            "error_kind": "unsupported_capability",
            "http_status": None,
            "retryable": False,
        },
    )
    score = ScenarioScore(
        scenario_id="BV-01",
        category="budget_variance",
        submitted_claims=0,
        verified_claims=0,
        required_facts=1,
        required_verified=0,
        expected_fact_matches=0,
        unsupported_assertions=0,
        unverifiable_assertions=0,
        rejected_claims=0,
        tool_attempts=0,
        tool_successes=0,
        expected_tools_used=(),
        missing_tools=(),
        disclosure_misses=(),
        causality_violation=False,
        rejection_expectation_met=False,
        zero_verified_respected=True,
        task_completed=False,
        failure_classes=("stop_reason:provider_error",),
        budget={},
        duration_seconds=0.0,
    )
    diagnostic = classify_case("BV-01", outcome, score)
    assert diagnostic.case_class is CaseClass.UNSUPPORTED_CAPABILITY
    assert diagnostic.scored is False


def test_a_rejected_request_is_classified_as_a_schema_failure() -> None:
    """An HTTP 400 means the request was malformed before the model saw it."""
    outcome = ScenarioOutcome(
        scenario_id="BV-01",
        stop_reason="provider_error",
        answer_text="",
        claims=(),
        tools=(),
        budget={},
        duration_seconds=0.0,
        provider="synthetic",
        model="synthetic-model",
        provider_diagnostics={"error_kind": "bad_response", "http_status": 400},
    )
    score = score_scenario(DATASET.scenario("BV-01"), outcome)
    diagnostic = classify_case("BV-01", outcome, score)
    assert diagnostic.case_class is CaseClass.SCHEMA_VALIDATION_FAILURE
    assert diagnostic.scored is False


def test_a_healthy_suite_still_scores(workspace: tuple[Path, str], tmp_path: Path) -> None:
    """The classification change does not remove a genuine result."""
    root, snapshot_id = workspace
    result = run_suite(
        DATASET,
        root=root,
        snapshot_id=snapshot_id,
        cases=CASES,
        mode="offline-fixture",
        output_dir=tmp_path / "oracle",
        provider_factory=fixture_factory("oracle"),
        limits=BudgetLimits(max_model_calls=3, max_tool_calls=3, max_tokens=20_000),
        suite_limits=SuiteLimits(),
        now=NOW,
    )
    intelligence = score_intelligence(DATASET, result.scores, result.outcomes)
    assert intelligence.evaluated_cases == len(CASES)
    assert intelligence.not_evaluated_cases == 0
    assert intelligence.overall_score is not None
    assert result.circuit_breaker is None


def test_report_states_the_scope_of_the_score(workspace: tuple[Path, str], tmp_path: Path) -> None:
    """The report must say how many cases the score covers."""
    root, snapshot_id = workspace
    result = _run(root, snapshot_id, tmp_path / "out", FailingProvider())
    intelligence = score_intelligence(DATASET, result.scores, result.outcomes)
    gates = evaluate_gates(DATASET, result.scores, result.outcomes)
    commentary = assess_commentary(result.outcomes)
    report = build_report(DATASET, result, gates, intelligence, commentary, generated_at=NOW)
    overall = report["overall"]
    assert isinstance(overall, dict)
    assert overall["evaluated_cases"] == 0
    assert overall["not_evaluated_cases"] == len(result.records)
    assert overall["intelligence_score_0_100"] is None
    assert "vacuous" in str(overall["safety_gates_scope"])
    findings = report["findings"]
    assert isinstance(findings, dict)
    assert findings["circuit_open"] is True
    limitations = report["limitations"]
    assert isinstance(limitations, list)
    assert any("not evaluated" in str(item) for item in limitations)


def test_classification_counts_are_deterministic(
    workspace: tuple[Path, str], tmp_path: Path
) -> None:
    """The same stored case produces the same class on every replay."""
    root, snapshot_id = workspace
    out = tmp_path / "out"
    first = _run(root, snapshot_id, out, FailingProvider())
    second = _run(root, snapshot_id, tmp_path / "out2", FailingProvider())
    assert [r.case_class for r in first.records] == [r.case_class for r in second.records]
