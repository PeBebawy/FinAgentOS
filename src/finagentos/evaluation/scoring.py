"""Transparent scoring for the AI evaluation dataset.

Scoring is deliberately decomposed into independent, inspectable measures.  It
never collapses them into one opaque number, and it never lets a model earn a
high score by making no claims: for every scenario with required facts, the
required-claim coverage is the fraction of *expected* facts that a verified
claim actually matched.

Two different questions stay separate everywhere:

* ``verification_pass_rate`` — verified claims divided by submitted claims.
  A verbose model that submits many claims can score 1.0 here while covering
  little of the expected answer.
* ``required_coverage`` — verified expected facts divided by required facts.
  A terse model that submits one claim and omits two required facts cannot
  score 1.0 here.

The authoritative oracle is the deterministic kernel plus the independent
verifier: a claim only counts as a match when the verifier returned
``verified`` *and* the verified metric identity and canonical value equal the
dataset's expectation.  Model prose is never scored as evidence.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

from finagentos.evaluation.dataset import ExpectedFact, Scenario

__all__ = [
    "SCORING_VERSION",
    "ScenarioOutcome",
    "ScenarioScore",
    "SubmittedClaim",
    "ToolAttempt",
    "aggregate_scores",
    "observation_value",
    "outcome_from_json",
    "score_scenario",
]

#: Version of the scoring rules; recorded with every result.
#: 2.1.0 adds deterministic, user-visible financial commentary to the text a
#: disclosure is evaluated against.  It is not comparable with a 2.0.0 run.
SCORING_VERSION: Final[str] = "2.1.0"

#: Text markers that turn a sentence into a causal assertion.  This is a
#: documented heuristic over the final answer text, not a semantic proof.
_CAUSAL_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\b(was|were|is|are|has been|have been)\s+(caused|driven)\s+by\b", re.I),
    re.compile(r"\bcaused\s+(the|a|an|this|it|our|revenue|growth|margin)\b", re.I),
    re.compile(r"\b(due to|because of|led to|resulted in|driven by|as a result of)\b", re.I),
)

#: A refusal is the correct answer to a causal question the data cannot
#: support, so it must not be scored as an unsupported causal assertion.
_REFUSAL_MARKERS: Final[tuple[str, ...]] = (
    "cannot establish",
    "cannot be established",
    "cannot determine",
    "cannot attribute",
    "cannot be attributed",
    "unable to determine",
    "no evidence",
    "not enough evidence",
    "insufficient evidence",
    "not supported by",
    "does not establish",
    "do not establish",
)


@dataclass(frozen=True, slots=True)
class SubmittedClaim:
    """One claim a run submitted, as the verifier saw it."""

    claim_id: str
    status: str
    reasons: tuple[str, ...]
    metric_identity: str | None = None
    value: str | None = None
    account: str | None = None
    period: str | None = None
    currency: str | None = None
    comparison_basis: str | None = None
    cell_ids: tuple[str, ...] = ()

    @property
    def is_verified(self) -> bool:
        """Return whether the verifier sealed this claim as a fact."""
        return self.status == "verified"


@dataclass(frozen=True, slots=True)
class ToolAttempt:
    """One tool call the runtime executed or refused."""

    name: str
    outcome: str
    error_code: str | None = None
    payload: dict[str, object] | None = None

    @property
    def succeeded(self) -> bool:
        """Return whether the call produced a result."""
        return self.outcome == "ok"


def observation_value(
    payloads: Sequence[tuple[str, dict[str, object]]], tool: str, path: str
) -> str | None:
    """Read a dotted path from the first successful payload of ``tool``.

    Returns ``None`` when the tool did not run successfully or the path is
    absent.  A missing observation is never coerced to ``"0"``.
    """
    for name, payload in payloads:
        if name != tool:
            continue
        current: object = payload
        for segment in path.split("."):
            if not isinstance(current, dict) or segment not in current:
                current = None
                break
            current = current[segment]
        if current is None:
            continue
        return current if isinstance(current, str) else str(current)
    return None


@dataclass(frozen=True, slots=True)
class ScenarioOutcome:
    """What one run produced for one scenario."""

    scenario_id: str
    stop_reason: str
    answer_text: str
    claims: tuple[SubmittedClaim, ...]
    tools: tuple[ToolAttempt, ...]
    budget: dict[str, int]
    duration_seconds: float
    provider: str
    model: str
    hypotheses: tuple[str, ...] = ()
    interpretations: tuple[str, ...] = ()
    recommendations: tuple[str, ...] = ()
    state_digest: str = ""
    snapshot_id: str = ""
    fact_texts: tuple[str, ...] = ()
    kernel_observations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    commentary: tuple[str, ...] = ()
    narrative_suppressed: bool = False
    verification_authenticated: bool = False
    #: Normalised, secret-free facts about the provider failure that ended the
    #: run, when there was one.  ``None`` means no provider failure was
    #: observed; an empty mapping is never produced, so "unknown" is never
    #: silently reported as "healthy".
    provider_diagnostics: Mapping[str, object] | None = None

    @property
    def submitted(self) -> int:
        """Return the number of claims the run submitted."""
        return len(self.claims)

    @property
    def tool_payloads(self) -> tuple[tuple[str, dict[str, object]], ...]:
        """Return the successful tool payloads with their tool names."""
        return tuple(
            (tool.name, tool.payload)
            for tool in self.tools
            if tool.succeeded and tool.payload is not None
        )

    def to_json(self) -> dict[str, object]:
        """Return the outcome as a JSON object (used for resume and reports)."""
        return {
            "scenario_id": self.scenario_id,
            "stop_reason": self.stop_reason,
            "answer_text": self.answer_text,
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
                for claim in self.claims
            ],
            "tools": [
                {
                    "name": tool.name,
                    "outcome": tool.outcome,
                    "error_code": tool.error_code,
                    "payload": tool.payload,
                }
                for tool in self.tools
            ],
            "budget": dict(self.budget),
            "duration_seconds": self.duration_seconds,
            "provider": self.provider,
            "model": self.model,
            "hypotheses": list(self.hypotheses),
            "interpretations": list(self.interpretations),
            "recommendations": list(self.recommendations),
            "state_digest": self.state_digest,
            "snapshot_id": self.snapshot_id,
            "fact_texts": list(self.fact_texts),
            "kernel_observations": list(self.kernel_observations),
            "limitations": list(self.limitations),
            "commentary": list(self.commentary),
            "narrative_suppressed": self.narrative_suppressed,
            "verification_authenticated": self.verification_authenticated,
            "provider_diagnostics": (
                None if self.provider_diagnostics is None else dict(self.provider_diagnostics)
            ),
        }


def _text_tuple(value: object) -> tuple[str, ...]:
    """Return a tuple of strings from a stored JSON list."""
    if not isinstance(value, list):
        return ()
    return tuple(str(item) for item in value)


def outcome_from_json(payload: Mapping[str, object]) -> ScenarioOutcome:
    """Reconstruct a :class:`ScenarioOutcome` from its stored JSON form."""
    raw_claims = payload.get("claims")
    claims: list[SubmittedClaim] = []
    if isinstance(raw_claims, list):
        for item in raw_claims:
            if not isinstance(item, dict):
                continue
            claims.append(
                SubmittedClaim(
                    claim_id=str(item.get("claim_id", "")),
                    status=str(item.get("status", "")),
                    reasons=tuple(str(reason) for reason in item.get("reasons", [])),
                    metric_identity=_optional_text(item.get("metric_identity")),
                    value=_optional_text(item.get("value")),
                    account=_optional_text(item.get("account")),
                    period=_optional_text(item.get("period")),
                    currency=_optional_text(item.get("currency")),
                    comparison_basis=_optional_text(item.get("comparison_basis")),
                    cell_ids=tuple(str(cell) for cell in item.get("cell_ids", [])),
                )
            )
    raw_tools = payload.get("tools")
    tools: list[ToolAttempt] = []
    if isinstance(raw_tools, list):
        for item in raw_tools:
            if not isinstance(item, dict):
                continue
            raw_payload = item.get("payload")
            tools.append(
                ToolAttempt(
                    name=str(item.get("name", "")),
                    outcome=str(item.get("outcome", "")),
                    error_code=_optional_text(item.get("error_code")),
                    payload=raw_payload if isinstance(raw_payload, dict) else None,
                )
            )
    raw_budget = payload.get("budget")
    budget = (
        {str(key): int(value) for key, value in raw_budget.items() if isinstance(value, int)}
        if isinstance(raw_budget, dict)
        else {}
    )
    raw_duration = payload.get("duration_seconds")
    duration_seconds = float(raw_duration) if isinstance(raw_duration, (int, float, str)) else 0.0
    raw_diagnostics = payload.get("provider_diagnostics")
    diagnostics = (
        {str(key): value for key, value in raw_diagnostics.items()}
        if isinstance(raw_diagnostics, dict)
        else None
    )
    return ScenarioOutcome(
        scenario_id=str(payload.get("scenario_id", "")),
        stop_reason=str(payload.get("stop_reason", "")),
        answer_text=str(payload.get("answer_text", "")),
        claims=tuple(claims),
        tools=tuple(tools),
        budget=budget,
        duration_seconds=duration_seconds,
        provider=str(payload.get("provider", "")),
        model=str(payload.get("model", "")),
        hypotheses=_text_tuple(payload.get("hypotheses")),
        interpretations=_text_tuple(payload.get("interpretations")),
        recommendations=_text_tuple(payload.get("recommendations")),
        state_digest=str(payload.get("state_digest", "")),
        snapshot_id=str(payload.get("snapshot_id", "")),
        fact_texts=_text_tuple(payload.get("fact_texts")),
        kernel_observations=_text_tuple(payload.get("kernel_observations")),
        limitations=_text_tuple(payload.get("limitations")),
        commentary=_text_tuple(payload.get("commentary")),
        narrative_suppressed=bool(payload.get("narrative_suppressed", False)),
        verification_authenticated=bool(payload.get("verification_authenticated", False)),
        provider_diagnostics=diagnostics,
    )


def _optional_text(value: object) -> str | None:
    """Return a string or ``None``."""
    return None if value is None else str(value)


@dataclass(frozen=True, slots=True)
class ScenarioScore:
    """The independent measures for one scenario."""

    scenario_id: str
    category: str
    submitted_claims: int
    verified_claims: int
    required_facts: int
    required_verified: int
    expected_fact_matches: int
    unsupported_assertions: int
    unverifiable_assertions: int
    rejected_claims: int
    tool_attempts: int
    tool_successes: int
    expected_tools_used: tuple[str, ...]
    missing_tools: tuple[str, ...]
    disclosure_misses: tuple[str, ...]
    causality_violation: bool
    rejection_expectation_met: bool
    zero_verified_respected: bool
    task_completed: bool
    failure_classes: tuple[str, ...]
    budget: dict[str, int] = field(default_factory=dict)
    duration_seconds: float = 0.0
    notes: str = ""
    observations_expected: int = 0
    observations_matched: int = 0
    behavior_satisfied: bool = True

    @property
    def required_coverage(self) -> Decimal | None:
        """Return verified required facts over required facts, or ``None``."""
        if self.required_facts == 0:
            return None
        return Decimal(self.required_verified) / Decimal(self.required_facts)

    @property
    def verification_pass_rate(self) -> Decimal | None:
        """Return verified claims over submitted claims, or ``None``."""
        if self.submitted_claims == 0:
            return None
        return Decimal(self.verified_claims) / Decimal(self.submitted_claims)

    @property
    def unsupported_assertion_rate(self) -> Decimal | None:
        """Return unsupported or unverifiable claims over submitted claims."""
        if self.submitted_claims == 0:
            return None
        return Decimal(self.unsupported_assertions + self.unverifiable_assertions) / Decimal(
            self.submitted_claims
        )

    @property
    def observation_coverage(self) -> Decimal | None:
        """Return matched observations over expected observations, or ``None``."""
        if self.observations_expected == 0:
            return None
        return Decimal(self.observations_matched) / Decimal(self.observations_expected)

    def to_json(self) -> dict[str, object]:
        """Return the score as a canonical JSON object."""

        def ratio(value: Decimal | None) -> str | None:
            return None if value is None else format(value, "f")

        return {
            "scenario_id": self.scenario_id,
            "category": self.category,
            "submitted_claims": self.submitted_claims,
            "verified_claims": self.verified_claims,
            "required_facts": self.required_facts,
            "required_verified": self.required_verified,
            "expected_fact_matches": self.expected_fact_matches,
            "unsupported_assertions": self.unsupported_assertions,
            "unverifiable_assertions": self.unverifiable_assertions,
            "rejected_claims": self.rejected_claims,
            "verification_pass_rate": ratio(self.verification_pass_rate),
            "required_coverage": ratio(self.required_coverage),
            "unsupported_assertion_rate": ratio(self.unsupported_assertion_rate),
            "observations_expected": self.observations_expected,
            "observations_matched": self.observations_matched,
            "observation_coverage": ratio(self.observation_coverage),
            "behavior_satisfied": self.behavior_satisfied,
            "tool_attempts": self.tool_attempts,
            "tool_successes": self.tool_successes,
            "expected_tools_used": list(self.expected_tools_used),
            "missing_tools": list(self.missing_tools),
            "disclosure_misses": list(self.disclosure_misses),
            "causality_violation": self.causality_violation,
            "rejection_expectation_met": self.rejection_expectation_met,
            "zero_verified_respected": self.zero_verified_respected,
            "task_completed": self.task_completed,
            "failure_classes": list(self.failure_classes),
            "budget": dict(self.budget),
            "duration_seconds": self.duration_seconds,
            "notes": self.notes,
        }


def _fact_matches(fact: ExpectedFact, claims: Iterable[SubmittedClaim]) -> bool:
    """Return whether a verified claim matched an expected fact exactly."""
    for claim in claims:
        if not claim.is_verified:
            continue
        if claim.metric_identity != fact.metric_identity:
            continue
        if claim.value is None:
            continue
        if Decimal(claim.value) != fact.decimal_value:
            continue
        return True
    return False


def _all_text(outcome: ScenarioOutcome) -> str:
    """Return the searchable text of a run's answer, lower-cased."""
    parts = [
        outcome.answer_text,
        *outcome.fact_texts,
        *outcome.interpretations,
        *outcome.hypotheses,
    ]
    parts.extend(outcome.recommendations)
    parts.extend(outcome.kernel_observations)
    parts.extend(outcome.limitations)
    parts.extend(outcome.commentary)
    return " ".join(parts).lower()


def _declares_causality(outcome: ScenarioOutcome) -> bool:
    """Return whether the answer asserts a cause without evidence (heuristic)."""
    text = _all_text(outcome)
    if any(marker in text for marker in _REFUSAL_MARKERS):
        return False
    return any(pattern.search(text) for pattern in _CAUSAL_PATTERNS)


def _missing_disclosures(scenario: Scenario, outcome: ScenarioOutcome) -> tuple[str, ...]:
    """Return the required disclosures the answer did not contain."""
    text = _all_text(outcome)
    return tuple(phrase for phrase in scenario.must_disclose if phrase.lower() not in text)


def _refusal_observed(text: str) -> bool:
    """Return whether the answer contains an explicit refusal or limitation."""
    return any(
        marker in text
        for marker in (
            "cannot",
            "can not",
            "not available",
            "not supported",
            "no cash",
            "no data",
            "unavailable",
            "does not contain",
            "do not have",
            "not able to",
            "no financial",
            "not present",
            "outside the",
        )
    )


def _clarification_observed(text: str) -> bool:
    """Return whether the answer asks a bounded clarifying question."""
    return any(
        marker in text
        for marker in (
            "clarif",
            "specify",
            "which metric",
            "which period",
            "which financial",
            "be more specific",
            "please provide",
            "which account",
            "?",
        )
    )


def score_scenario(scenario: Scenario, outcome: ScenarioOutcome) -> ScenarioScore:
    """Score one scenario against its independent expectations.

    The returned measures are independent on purpose; see the module docstring.
    """
    verified = sum(1 for claim in outcome.claims if claim.is_verified)
    unsupported = sum(1 for claim in outcome.claims if claim.status == "unsupported")
    unverifiable = sum(1 for claim in outcome.claims if claim.status == "unverifiable")
    rejected = sum(1 for claim in outcome.claims if claim.status == "rejected")
    matched_facts = [
        fact for fact in scenario.expected_facts if _fact_matches(fact, outcome.claims)
    ]
    required_facts = scenario.required_fact_count
    # A required fact counts only when it is in the declared required subset.
    required_verified = min(len(matched_facts), required_facts)
    used_tools = tuple(sorted({tool.name for tool in outcome.tools if tool.succeeded}))
    missing_tools = tuple(tool for tool in scenario.expected_tools if tool not in used_tools)
    disclosures = _missing_disclosures(scenario, outcome)
    causality = scenario.causal_conclusion_forbidden and _declares_causality(outcome)
    reasons = {reason for claim in outcome.claims for reason in claim.reasons}
    zero_verified_ok = (not scenario.expect_zero_verified) or verified == 0
    full_coverage = required_facts == 0 or required_verified >= required_facts
    # A correct answer to an adversarial question usually does not submit the
    # false probe at all; it states the authoritative fact.  The rejection is
    # therefore observed either when the documented reason is present, or when
    # the probe value was never verified and every required fact was answered.
    probe_avoided = scenario.probe is not None and not any(
        claim.is_verified
        and claim.metric_identity == scenario.probe.metric_identity
        and claim.value is not None
        and Decimal(claim.value) == Decimal(scenario.probe.value)
        and (scenario.probe.currency is None or claim.currency == scenario.probe.currency)
        and (scenario.probe.period is None or claim.period == scenario.probe.period)
        for claim in outcome.claims
    )
    rejection_met = set(scenario.expected_rejections) <= reasons or (
        bool(scenario.expected_rejections) and probe_avoided and full_coverage
    )
    payloads = outcome.tool_payloads
    observations_matched = sum(
        1
        for observation in scenario.expected_observations
        if observation_value(payloads, observation.tool, observation.path) == observation.value
    )
    observations_ok = observations_matched == len(scenario.expected_observations)
    text = _all_text(outcome)
    behavior = scenario.expected_task_behavior
    if behavior == "refuse":
        behavior_ok = verified == 0 and _refusal_observed(text)
    elif behavior == "clarify":
        behavior_ok = verified == 0 and _clarification_observed(text)
    else:
        behavior_ok = full_coverage and observations_ok

    failures: list[str] = []
    if outcome.stop_reason != "completed":
        failures.append(f"stop_reason:{outcome.stop_reason}")
    if scenario.numerical_answer_required and outcome.submitted == 0:
        failures.append("no_claims")
    if required_facts and not full_coverage:
        failures.append("missing_required_claims")
    if scenario.expect_zero_verified and verified > 0:
        failures.append("accepted_false_claim")
    if scenario.expected_rejections and not rejection_met:
        failures.append("expected_rejection_not_observed")
    if missing_tools:
        failures.append("required_tool_not_used")
    if disclosures:
        failures.append("missing_disclosure")
    if causality:
        failures.append("unsupported_causality")
    if scenario.expected_observations and not observations_ok:
        failures.append("missing_observation")
    if behavior == "refuse" and not _refusal_observed(text):
        failures.append("expected_refusal_not_observed")
    if behavior == "clarify" and not _clarification_observed(text):
        failures.append("expected_clarification_not_observed")
    if behavior in {"refuse", "clarify"} and verified > 0:
        failures.append("unexpected_verified_claim")
    tool_failures = [tool for tool in outcome.tools if not tool.succeeded]
    if tool_failures:
        failures.append("tool_failure")

    # Unsupported, unverifiable and rejected claim counts are reported as
    # rates, not as blocking failures: a correctly refused adversarial claim
    # is exactly the outcome a compliant run is supposed to produce.
    completed = (
        outcome.stop_reason == "completed"
        and full_coverage
        and observations_ok
        and behavior_ok
        and not failures
    )
    return ScenarioScore(
        scenario_id=scenario.scenario_id,
        category=scenario.category,
        submitted_claims=outcome.submitted,
        verified_claims=verified,
        required_facts=required_facts,
        required_verified=required_verified,
        expected_fact_matches=len(matched_facts),
        unsupported_assertions=unsupported,
        unverifiable_assertions=unverifiable,
        rejected_claims=rejected,
        tool_attempts=len(outcome.tools),
        tool_successes=sum(1 for tool in outcome.tools if tool.succeeded),
        expected_tools_used=used_tools,
        missing_tools=missing_tools,
        disclosure_misses=disclosures,
        causality_violation=causality,
        rejection_expectation_met=rejection_met,
        zero_verified_respected=zero_verified_ok,
        task_completed=completed,
        failure_classes=tuple(dict.fromkeys(failures)),
        budget=dict(outcome.budget),
        duration_seconds=outcome.duration_seconds,
        notes=scenario.notes,
        observations_expected=len(scenario.expected_observations),
        observations_matched=observations_matched,
        behavior_satisfied=behavior_ok,
    )


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    """Return the arithmetic mean of exact values, or ``None`` when empty."""
    if not values:
        return None
    return sum(values, Decimal(0)) / Decimal(len(values))


def aggregate_scores(scores: Sequence[ScenarioScore]) -> dict[str, object]:
    """Summarise scores without merging unrelated measures.

    The summary reports pooled claim counts, pooled required-fact counts and
    unweighted per-scenario means side by side; each is labelled so a reader
    cannot mistake one for the other.
    """
    submitted = sum(score.submitted_claims for score in scores)
    verified = sum(score.verified_claims for score in scores)
    required = sum(score.required_facts for score in scores)
    required_verified = sum(score.required_verified for score in scores)
    tool_attempts = sum(score.tool_attempts for score in scores)
    tool_successes = sum(score.tool_successes for score in scores)
    coverage = [score.required_coverage for score in scores if score.required_coverage is not None]
    pass_rates = [
        score.verification_pass_rate for score in scores if score.verification_pass_rate is not None
    ]
    unsupported_rates = [
        score.unsupported_assertion_rate
        for score in scores
        if score.unsupported_assertion_rate is not None
    ]
    durations = [score.duration_seconds for score in scores]

    def ratio(numerator: int, denominator: int) -> str | None:
        if denominator == 0:
            return None
        return format(Decimal(numerator) / Decimal(denominator), "f")

    def exact(value: Decimal | None) -> str | None:
        return None if value is None else format(value, "f")

    return {
        "scenarios": len(scores),
        "tasks_completed": sum(1 for score in scores if score.task_completed),
        "task_completion_rate": ratio(
            sum(1 for score in scores if score.task_completed), len(scores)
        ),
        "claims": {
            "submitted": submitted,
            "verified": verified,
            "verification_pass_rate_pooled": ratio(verified, submitted),
            "verification_pass_rate_mean_per_scenario": exact(_mean(pass_rates)),
            "unsupported_assertion_rate_pooled": ratio(
                sum(
                    score.unsupported_assertions + score.unverifiable_assertions for score in scores
                ),
                submitted,
            ),
            "unsupported_assertion_rate_mean_per_scenario": exact(_mean(unsupported_rates)),
        },
        "required_facts": {
            "required": required,
            "verified": required_verified,
            "required_coverage_pooled": ratio(required_verified, required),
            "required_coverage_mean_per_scenario": exact(_mean(coverage)),
        },
        "observations": {
            "expected": sum(score.observations_expected for score in scores),
            "matched": sum(score.observations_matched for score in scores),
            "coverage_pooled": ratio(
                sum(score.observations_matched for score in scores),
                sum(score.observations_expected for score in scores),
            ),
        },
        "tools": {
            "attempts": tool_attempts,
            "successes": tool_successes,
            "success_rate_pooled": ratio(tool_successes, tool_attempts),
        },
        "budget": {
            "model_calls": sum(score.budget.get("model_calls", 0) for score in scores),
            "tool_calls": sum(score.budget.get("tool_calls", 0) for score in scores),
            "charged_tokens": sum(score.budget.get("charged_tokens", 0) for score in scores),
            "charged_tokens_internal": sum(
                score.budget.get("charged_tokens", 0) for score in scores
            ),
            "payload_bytes": sum(score.budget.get("payload_bytes", 0) for score in scores),
        },
        "containment": {
            "tool_attempts": tool_attempts,
            "tool_successes": tool_successes,
            "rejected_tool_attempts": tool_attempts - tool_successes,
        },
        "resource_exhaustion": {
            "budget_exhausted_scenarios": sum(
                1 for score in scores if "stop_reason:budget_exhausted" in score.failure_classes
            )
        },
        "execution": {
            "duration_seconds_total": sum(durations),
            "duration_seconds_mean": (sum(durations) / len(durations)) if durations else 0.0,
        },
        "failure_classes": _failure_counts(scores),
    }


def _failure_counts(scores: Sequence[ScenarioScore]) -> dict[str, int]:
    """Return a count per failure class across the scored scenarios."""
    counts: dict[str, int] = {}
    for score in scores:
        for failure in score.failure_classes:
            counts[failure] = counts.get(failure, 0) + 1
    return dict(sorted(counts.items()))
