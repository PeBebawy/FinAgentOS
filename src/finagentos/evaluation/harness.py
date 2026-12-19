"""Offline harness that runs an evaluation dataset against a provider.

The harness drives the same runtime the local application uses: a trusted,
digest-verified, read-only agent context, the versioned tool registry, the
central budget governor and the independent verifier.  It only supplies the
provider and the question, so an evaluation measures the model workflow, not a
parallel test implementation.

Every run is offline by default.  A live provider is only reachable through
an explicitly constructed provider object; this module never reads provider
credentials, never opens a socket and never chooses an endpoint.
"""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

from finagentos.agent.audit import AgentRun
from finagentos.agent.budget import BudgetLimits
from finagentos.agent.providers.base import Provider
from finagentos.agent.response import ClaimView, VerifiedFact
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest
from finagentos.app.agent_service import build_agent_session, open_agent_context
from finagentos.domain.canonical import canonical_decimal
from finagentos.evaluation.dataset import EvaluationDataset, Scenario
from finagentos.evaluation.scoring import (
    SCORING_VERSION,
    ScenarioOutcome,
    ScenarioScore,
    SubmittedClaim,
    ToolAttempt,
    aggregate_scores,
    score_scenario,
)
from finagentos.verify.fact_pack import FactPack

__all__ = [
    "EVALUATION_SCHEMA_VERSION",
    "EvaluationRun",
    "ProviderFactory",
    "evaluate_dataset",
    "evaluate_scenario",
    "outcome_from_run",
]

#: Wire version of the stored evaluation document.
EVALUATION_SCHEMA_VERSION: Final[str] = "1.0.0"

#: A factory returns a fresh provider for one scenario.  A factory (rather
#: than one shared provider) keeps scripted fixtures from leaking state and
#: lets a live run apply per-scenario limits.  It receives the trusted fact
#: pack so an offline fixture can resolve evidence cell keys; a live provider
#: simply ignores it.
ProviderFactory = Callable[[Scenario, FactPack], Provider]


def static_provider(provider: Provider) -> ProviderFactory:
    """Wrap one provider as a factory that ignores the fact pack."""

    def factory(scenario: Scenario, pack: FactPack) -> Provider:
        del scenario, pack
        return provider

    return factory


@dataclass(frozen=True, slots=True)
class EvaluationRun:
    """One dataset evaluation and its scores."""

    dataset_id: str
    dataset_version: str
    dataset_digest: str
    provider: str
    model: str
    mode: str
    snapshot_id: str
    state_digest: str
    model_version: str
    registry_version: str
    verification_version: str
    scoring_version: str
    scores: tuple[ScenarioScore, ...]
    outcomes: tuple[ScenarioOutcome, ...]
    limits: dict[str, object]

    @property
    def summary(self) -> dict[str, object]:
        """Return the aggregate measures."""
        return aggregate_scores(self.scores)

    def to_json(self) -> dict[str, object]:
        """Return the run as a canonical JSON object.

        The document never carries a credential, an endpoint URL, an absolute
        developer path or a fabricated usage figure.
        """
        return {
            "schema_version": EVALUATION_SCHEMA_VERSION,
            "dataset": {
                "dataset_id": self.dataset_id,
                "dataset_version": self.dataset_version,
                "digest": self.dataset_digest,
            },
            "subject": {
                "provider": self.provider,
                "model": self.model,
                "mode": self.mode,
            },
            "context": {
                "snapshot_id": self.snapshot_id,
                "state_digest": self.state_digest,
                "model_version": self.model_version,
                "registry_version": self.registry_version,
                "verification_version": self.verification_version,
            },
            "scoring_version": self.scoring_version,
            "limits": dict(self.limits),
            "summary": self.summary,
            "scenarios": [score.to_json() for score in self.scores],
            "outcomes": [
                {
                    "scenario_id": outcome.scenario_id,
                    "stop_reason": outcome.stop_reason,
                    "answer_text": outcome.answer_text,
                    "claims": [
                        {
                            "claim_id": claim.claim_id,
                            "status": claim.status,
                            "reasons": list(claim.reasons),
                            "metric_identity": claim.metric_identity,
                            "value": claim.value,
                            "account": claim.account,
                            "period": claim.period,
                            "currency": claim.currency,
                            "comparison_basis": claim.comparison_basis,
                            "cell_ids": list(claim.cell_ids),
                        }
                        for claim in outcome.claims
                    ],
                    "tools": [
                        {
                            "name": tool.name,
                            "outcome": tool.outcome,
                            "error_code": tool.error_code,
                        }
                        for tool in outcome.tools
                    ],
                    "budget": dict(outcome.budget),
                    "duration_seconds": outcome.duration_seconds,
                }
                for outcome in self.outcomes
            ],
        }


def _verified_claim(fact: VerifiedFact) -> SubmittedClaim:
    """Build a submitted claim from a verified fact."""
    return SubmittedClaim(
        claim_id=fact.claim_id,
        status="verified",
        reasons=(),
        metric_identity=fact.metric_identity,
        value=fact.value,
        account=fact.account_id,
        period=fact.period,
        currency=fact.currency,
        comparison_basis=fact.comparison_basis,
        cell_ids=tuple(fact.cell_ids),
    )


def _claim_view(view: ClaimView) -> SubmittedClaim:
    """Build a submitted claim from a non-verified claim view."""
    return SubmittedClaim(
        claim_id=view.claim_id,
        status=view.status,
        reasons=tuple(view.reasons),
    )


def provider_diagnostics(run: AgentRun) -> dict[str, object] | None:
    """Project the last failed provider attempt into a normalised record.

    Only allowlisted fields survive.  Request bodies, response bodies, headers,
    credentials and provider-generated prose are never copied: ``explanation``
    comes from the adapter's fixed message table and the digest is a SHA-256 of
    the canonical request, not the request itself.

    Returns ``None`` when no attempt failed, so a healthy run is not described
    as a failed one.
    """
    failed = [attempt for attempt in run.audit.provider_attempts if attempt.outcome == "error"]
    if not failed:
        return None
    last = failed[-1]
    budget = run.metadata.budget
    return {
        "provider_id": run.metadata.provider_name,
        "model_id": run.metadata.model_id,
        "error_code": last.error_code,
        "error_kind": last.error_kind,
        "error_detail": last.error_detail,
        "http_status": last.http_status,
        "retryable": last.retryable,
        "transport_invoked": last.transport_invoked,
        "response_received": last.response_received,
        "request_digest": last.request_digest,
        "attempt": last.index,
        "attempts_total": len(run.audit.provider_attempts),
        "elapsed_seconds": last.elapsed_seconds,
        "usage_unknown": last.usage_unknown,
        "reported_input_tokens": last.reported_input_tokens,
        "reported_output_tokens": last.reported_output_tokens,
        "retries": budget.retries,
    }


def outcome_from_run(
    scenario: Scenario,
    run: AgentRun,
    *,
    provider: str,
    model: str,
    duration_seconds: float,
    snapshot_id: str,
    state_digest: str,
) -> ScenarioOutcome:
    """Project one runtime run onto the scoring model."""
    response = run.response
    claims: list[SubmittedClaim] = [_verified_claim(fact) for fact in response.verified_facts]
    claims.extend(_claim_view(view) for view in response.unsupported_claims)
    claims.extend(_claim_view(view) for view in response.unverifiable_claims)
    claims.extend(_claim_view(view) for view in response.rejected_claims)
    tools = [
        ToolAttempt(
            name=result.name,
            outcome=result.status.value,
            error_code=result.error_code,
            payload=result.payload if result.status.value == "ok" else None,
        )
        for result in run.tool_results
    ]
    budget = run.metadata.budget
    suppression_marker = "narrative was omitted"
    narrative_suppressed = any(
        suppression_marker in item for item in response.data_quality_limitations
    )
    return ScenarioOutcome(
        scenario_id=scenario.scenario_id,
        stop_reason=response.status.value,
        answer_text=response.summary,
        claims=tuple(claims),
        tools=tuple(tools),
        budget={
            "model_calls": budget.model_calls,
            "tool_calls": budget.tool_calls,
            "charged_tokens": budget.charged_tokens,
            "reported_input_tokens": budget.reported_input_tokens,
            "reported_output_tokens": budget.reported_output_tokens,
            "estimated_tokens": budget.estimated_tokens,
            "unknown_usage_calls": budget.unknown_usage_calls,
            "payload_bytes": budget.payload_bytes,
            "retries": budget.retries,
        },
        duration_seconds=duration_seconds,
        provider=provider,
        model=model,
        hypotheses=response.hypotheses,
        interpretations=response.interpretations,
        recommendations=response.recommendations,
        state_digest=state_digest,
        snapshot_id=snapshot_id,
        fact_texts=tuple(fact.text for fact in response.verified_facts),
        kernel_observations=response.kernel_observations,
        limitations=response.data_quality_limitations,
        commentary=response.financial_commentary,
        narrative_suppressed=narrative_suppressed,
        verification_authenticated=(
            response.verification is not None and response.verification.is_authenticated
        ),
        provider_diagnostics=provider_diagnostics(run),
    )


def evaluate_scenario(
    scenario: Scenario,
    *,
    root: Path,
    snapshot_id: str,
    provider_factory: ProviderFactory,
    limits: BudgetLimits | None = None,
    runtime: AgentRuntime | None = None,
    external_egress_enabled: bool = False,
) -> tuple[ScenarioOutcome, str, str]:
    """Run one scenario and return its outcome plus snapshot identity.

    Returns:
        ``(outcome, snapshot_id, state_digest)``.

    Raises:
        ContextTrustError: the workspace or snapshot cannot be trusted.
        AgentRequestError: the request is malformed.
    """
    engine = runtime or AgentRuntime()
    with open_agent_context(root, snapshot_id, period=scenario.period) as context:
        provider = provider_factory(scenario, context.fact_pack())
        session = build_agent_session(
            context,
            session_id=f"eval-{scenario.scenario_id}",
            provider_name=provider.name,
            model_id=provider.model_id,
            external_egress_enabled=external_egress_enabled,
            limits=limits,
        )
        request_id = f"eval-{scenario.scenario_id}-1"
        request = AgentRequest(request_id, AgentQuestion(scenario.question))
        started = time.monotonic()
        run = engine.run(request, session, context, provider)
        elapsed = time.monotonic() - started
        outcome = outcome_from_run(
            scenario,
            run,
            provider=provider.name,
            model=str(provider.model_id),
            duration_seconds=round(elapsed, 3),
            snapshot_id=context.snapshot_id,
            state_digest=context.state_digest,
        )
        return outcome, context.snapshot_id, context.state_digest


def _limited(
    scenario_ids: Sequence[str] | None, dataset: EvaluationDataset
) -> tuple[Scenario, ...]:
    """Return the scenarios to run, in dataset order."""
    if scenario_ids is None:
        return dataset.scenarios
    wanted = set(scenario_ids)
    unknown = wanted - {scenario.scenario_id for scenario in dataset.scenarios}
    if unknown:
        raise KeyError(f"unknown scenarios {sorted(unknown)}")
    return tuple(scenario for scenario in dataset.scenarios if scenario.scenario_id in wanted)


def evaluate_dataset(
    dataset: EvaluationDataset,
    *,
    root: Path,
    snapshot_id: str,
    provider_factory: ProviderFactory,
    mode: str,
    limits: BudgetLimits | None = None,
    scenario_ids: Sequence[str] | None = None,
    runtime: AgentRuntime | None = None,
    external_egress_enabled: bool = False,
) -> EvaluationRun:
    """Evaluate a dataset against a provider factory, offline.

    ``mode`` is stored verbatim and must describe the subject honestly, for
    example ``offline-fixture``, ``offline-contract`` or ``live``.  The
    harness cannot upgrade a mode: the caller states it.
    """
    from finagentos.evaluation.dataset import canonical_dataset_digest

    outcomes: list[ScenarioOutcome] = []
    scores: list[ScenarioScore] = []
    snapshot = snapshot_id
    digest = ""
    model_version = ""
    registry_version = ""
    verification_version = ""
    provider_name = ""
    model_id = ""
    for scenario in _limited(scenario_ids, dataset):
        outcome, snapshot, digest = evaluate_scenario(
            scenario,
            root=root,
            snapshot_id=snapshot_id,
            provider_factory=provider_factory,
            limits=limits,
            runtime=runtime,
            external_egress_enabled=external_egress_enabled,
        )
        provider_name = outcome.provider
        model_id = outcome.model
        outcomes.append(outcome)
        scores.append(score_scenario(scenario, outcome))
    if not outcomes:
        raise ValueError("no scenario was evaluated")
    # Provenance comes from the run metadata of the last scenario's runtime
    # run; the values are identical for every scenario in one dataset.
    model_version = str(_model_version(root, snapshot))
    registry_version = str(dataset.provenance.get("registry_version", "unknown"))
    verification_version = str(dataset.provenance.get("verification_version", "unknown"))
    resolved_limits: dict[str, object] = {}
    if limits is not None:
        resolved_limits = {
            "max_model_calls": limits.max_model_calls,
            "max_tool_calls": limits.max_tool_calls,
            "max_tokens": limits.max_tokens,
            "max_wall_seconds": limits.max_wall_seconds,
        }
    return EvaluationRun(
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.dataset_version,
        dataset_digest=canonical_dataset_digest(dataset),
        provider=provider_name,
        model=model_id,
        mode=mode,
        snapshot_id=snapshot,
        state_digest=digest,
        model_version=model_version,
        registry_version=registry_version,
        verification_version=verification_version,
        scoring_version=SCORING_VERSION,
        scores=tuple(scores),
        outcomes=tuple(outcomes),
        limits=resolved_limits,
    )


def _model_version(root: Path, snapshot_id: str) -> str:
    """Return the workspace model version for the snapshot."""
    from finagentos.data.workspace import open_read_only_workspace

    workspace = open_read_only_workspace(root)
    try:
        return workspace.config.model_version
    finally:
        with contextlib.suppress(Exception):
            workspace.close()


def decimal_text(value: Decimal) -> str:
    """Return the canonical decimal string used in stored results."""
    return canonical_decimal(value)


def write_evaluation(run: EvaluationRun, path: Path) -> Path:
    """Write an evaluation document as canonical, stable JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(run.to_json(), sort_keys=True, indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")
    return path
