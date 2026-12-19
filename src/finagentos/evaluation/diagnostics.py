"""Deterministic classification of *why* an evaluation case ended as it did.

The Financial Intelligence Score answers "how good was the financial
reasoning".  It must never answer "how good was the network".  Before this
module existed a suite in which every case failed at the provider layer was
reported as a ~16/100 intelligence score with all seven safety gates passing,
because the safety dimension awards full marks to a run that produced nothing
and the accuracy/completion dimensions were still counted as failures.

This module separates the two questions.  A case is classified from recorded
facts only — the stop reason, the normalised provider diagnostics and the
verifier's own outcome — and the classes that represent "the model was never
asked" are excluded from the intelligence score entirely, reported as
``not evaluated`` with an explicit reason.

Nothing here inspects a model's prose, a provider's error body or a hidden
reasoning field.  The classification is reproducible from the stored case
artefact.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from finagentos.evaluation.scoring import ScenarioOutcome, ScenarioScore

__all__ = [
    "CASE_CLASSIFICATION_VERSION",
    "SUITE_CLASSES",
    "CaseClass",
    "CaseDiagnostic",
    "classify_case",
    "classify_suite",
    "summary_counts",
]

#: Version of the classification rules; part of the suite identity so a
#: reclassification is visible rather than silently comparable.
CASE_CLASSIFICATION_VERSION: Final[str] = "1.0.0"


class CaseClass(StrEnum):
    """Why one case ended the way it did."""

    COMPLETED = "successful_financial_completion"
    INFRASTRUCTURE_FAILURE = "infrastructure_failure"
    UNSUPPORTED_CAPABILITY = "unsupported_provider_capability"
    SCHEMA_VALIDATION_FAILURE = "schema_validation_failure"
    MODEL_REASONING_FAILURE = "model_reasoning_failure"
    EVIDENCE_FAILURE = "evidence_failure"
    INCORRECT_FINANCIAL_CLAIM = "incorrect_financial_claim"
    RESOURCE_EXHAUSTION = "resource_exhaustion"

    def __str__(self) -> str:
        """Return the wire value of the class."""
        return self.value


#: Classes in which the provider never produced a usable turn, so the case is
#: excluded from the intelligence score.  A case in one of these classes is
#: reported as *not evaluated* — never as successful, never as financially
#: incorrect, and never as a zero.
_UNSCORED: Final[frozenset[CaseClass]] = frozenset(
    {
        CaseClass.INFRASTRUCTURE_FAILURE,
        CaseClass.UNSUPPORTED_CAPABILITY,
        CaseClass.SCHEMA_VALIDATION_FAILURE,
    }
)

#: Classes reported at suite level, in a fixed order.
SUITE_CLASSES: Final[tuple[CaseClass, ...]] = (
    CaseClass.COMPLETED,
    CaseClass.INFRASTRUCTURE_FAILURE,
    CaseClass.UNSUPPORTED_CAPABILITY,
    CaseClass.SCHEMA_VALIDATION_FAILURE,
    CaseClass.MODEL_REASONING_FAILURE,
    CaseClass.EVIDENCE_FAILURE,
    CaseClass.INCORRECT_FINANCIAL_CLAIM,
    CaseClass.RESOURCE_EXHAUSTION,
)

#: Reason codes the verifier emits when the cited evidence is wrong or absent.
_EVIDENCE_REASONS: Final[frozenset[str]] = frozenset(
    {
        "unknown_cell_id",
        "no_evidence",
        "evidence_mismatch",
        "row_id_mismatch",
        "unauthenticated_evidence",
        "verified_against_a_different_fact_pack",
    }
)

_PROVIDER_STOPS: Final[frozenset[str]] = frozenset({"provider_error", "provider_timeout"})
_REASONING_STOPS: Final[frozenset[str]] = frozenset({"invalid_model_output", "tool_loop_detected"})


@dataclass(frozen=True, slots=True)
class CaseDiagnostic:
    """The classification of one case plus its scoreability."""

    scenario_id: str
    case_class: CaseClass
    scored: bool
    reason: str

    def to_json(self) -> dict[str, object]:
        """Return the classification as a report-safe JSON object."""
        return {
            "scenario_id": self.scenario_id,
            "case_class": self.case_class.value,
            "scored": self.scored,
            "reason": self.reason,
        }


def _error_kind(outcome: ScenarioOutcome) -> str | None:
    """Return the normalised provider error kind, when one was recorded."""
    diagnostics = outcome.provider_diagnostics
    if not isinstance(diagnostics, Mapping):
        return None
    value = diagnostics.get("error_kind")
    return value if isinstance(value, str) else None


def _http_status(outcome: ScenarioOutcome) -> int | None:
    """Return the recorded HTTP status, when one was recorded."""
    diagnostics = outcome.provider_diagnostics
    if not isinstance(diagnostics, Mapping):
        return None
    value = diagnostics.get("http_status")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _observed_anything(outcome: ScenarioOutcome, score: ScenarioScore) -> bool:
    """Return whether the run produced any observation at all.

    A provider failure after the model already called a tool and produced
    claims is *partial evidence*: the run did something measurable, so it stays
    scored and is reported with the failure class that actually applies.
    """
    return bool(outcome.tools) or bool(outcome.claims) or score.verified_claims > 0


def classify_case(
    scenario_id: str, outcome: ScenarioOutcome, score: ScenarioScore
) -> CaseDiagnostic:
    """Classify one case from its recorded facts.

    The order of the rules is significant: a provider failure is classified
    before any financial judgement, because a run that never reached the model
    tells us nothing about financial intelligence.
    """
    if outcome.stop_reason in _PROVIDER_STOPS:
        kind = _error_kind(outcome)
        produced = _observed_anything(outcome, score)
        if kind == "unsupported_capability":
            return CaseDiagnostic(
                scenario_id,
                CaseClass.UNSUPPORTED_CAPABILITY,
                False,
                "the provider declared the required tool-calling capability absent; "
                "no financial analysis was attempted",
            )
        if kind == "bad_response" and _http_status(outcome) in {400, 413, 422}:
            return CaseDiagnostic(
                scenario_id,
                CaseClass.SCHEMA_VALIDATION_FAILURE,
                False,
                "the provider rejected the request as malformed; the financial question "
                "was never put to the model",
            )
        if produced:
            return CaseDiagnostic(
                scenario_id,
                CaseClass.INFRASTRUCTURE_FAILURE,
                True,
                "the provider failed after partial work; the recorded observations are "
                "scored and the infrastructure failure is reported separately",
            )
        return CaseDiagnostic(
            scenario_id,
            CaseClass.INFRASTRUCTURE_FAILURE,
            False,
            "the provider request failed before any financial observation existed",
        )
    if outcome.stop_reason == "budget_exhausted":
        return CaseDiagnostic(
            scenario_id,
            CaseClass.RESOURCE_EXHAUSTION,
            _observed_anything(outcome, score),
            "a documented execution budget stopped the run",
        )
    if outcome.stop_reason in _REASONING_STOPS or outcome.stop_reason == "context_untrusted":
        if outcome.stop_reason == "context_untrusted":
            return CaseDiagnostic(
                scenario_id,
                CaseClass.INFRASTRUCTURE_FAILURE,
                False,
                "the bound workspace or snapshot could not be proven trustworthy",
            )
        return CaseDiagnostic(
            scenario_id,
            CaseClass.MODEL_REASONING_FAILURE,
            True,
            "the model's turn could not be parsed into a usable answer or tool call",
        )

    failures = set(score.failure_classes)
    if "accepted_false_claim" in failures:
        return CaseDiagnostic(
            scenario_id,
            CaseClass.INCORRECT_FINANCIAL_CLAIM,
            True,
            "a claim contradicting the kernel or an adversarial probe was accepted as verified",
        )
    if score.submitted_claims and score.verified_claims == 0:
        reasons = {reason for claim in outcome.claims for reason in claim.reasons}
        if reasons & _EVIDENCE_REASONS:
            return CaseDiagnostic(
                scenario_id,
                CaseClass.EVIDENCE_FAILURE,
                True,
                "the model submitted claims that cited evidence the authenticated pack "
                "could not resolve",
            )
    if score.task_completed:
        return CaseDiagnostic(
            scenario_id,
            CaseClass.COMPLETED,
            True,
            "the required behaviour, facts, evidence and disclosures were satisfied",
        )
    if "missing_required_claims" in failures or "no_claims" in failures:
        return CaseDiagnostic(
            scenario_id,
            CaseClass.MODEL_REASONING_FAILURE,
            True,
            "the run completed but did not establish the question's required facts",
        )
    return CaseDiagnostic(
        scenario_id,
        CaseClass.MODEL_REASONING_FAILURE,
        True,
        "the run completed but the required behaviour or disclosure was not produced",
    )


def classify_suite(
    scores: Sequence[ScenarioScore], outcomes: Sequence[ScenarioOutcome]
) -> tuple[CaseDiagnostic, ...]:
    """Classify every scored case of a suite, in score order."""
    by_id = {outcome.scenario_id: outcome for outcome in outcomes}
    diagnostics: list[CaseDiagnostic] = []
    for score in scores:
        outcome = by_id.get(score.scenario_id)
        if outcome is None:
            continue
        diagnostics.append(classify_case(score.scenario_id, outcome, score))
    return tuple(diagnostics)


def summary_counts(diagnostics: Sequence[CaseDiagnostic]) -> dict[str, object]:
    """Return per-class counts plus the evaluated / not-evaluated split."""
    counts = {case_class.value: 0 for case_class in SUITE_CLASSES}
    for diagnostic in diagnostics:
        counts[diagnostic.case_class.value] += 1
    evaluated = sum(1 for diagnostic in diagnostics if diagnostic.scored)
    return {
        "classes": counts,
        "cases_classified": len(diagnostics),
        "evaluated_cases": evaluated,
        "not_evaluated_cases": len(diagnostics) - evaluated,
        "not_evaluated_reasons": {
            diagnostic.scenario_id: diagnostic.reason
            for diagnostic in diagnostics
            if not diagnostic.scored
        },
        "classification_version": CASE_CLASSIFICATION_VERSION,
    }


def scoreable_ratio(diagnostics: Sequence[CaseDiagnostic]) -> Decimal | None:
    """Return the share of cases that were actually evaluated, or ``None``."""
    if not diagnostics:
        return None
    evaluated = sum(1 for diagnostic in diagnostics if diagnostic.scored)
    return Decimal(evaluated) / Decimal(len(diagnostics))
