"""Presentation dataclasses and the typed answer-kind vocabulary.

They live in their own module so the deterministic commentary can consume a
verified fact without importing the response builder (which imports the
commentary).  Nothing here decides trust: a ``VerifiedFact`` is only ever
constructed from a claim the independent verifier sealed.

``AnswerKind`` is the typed, user-facing outcome of a run.  It separates a
complete financial answer from a partial answer, a clarification request, an
unsupported request, an unavailable value, resource exhaustion and a provider
failure.  A run may end with no verified numeric claim and still be a correct,
complete response (for example a clarification or a refusal); the kind says so
explicitly instead of leaving the reader to infer it from an error string.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

__all__ = ["MODEL_RESPONSE_KINDS", "AnswerKind", "VerifiedFact"]


class AnswerKind(StrEnum):
    """The typed outcome of one agent run."""

    ANSWER = "answer"
    PARTIAL_ANSWER = "partial_answer"
    CLARIFICATION_REQUIRED = "clarification_required"
    UNSUPPORTED_REQUEST = "unsupported_request"
    UNAVAILABLE_VALUE = "unavailable_value"
    RESOURCE_EXHAUSTED = "resource_exhausted"
    PROVIDER_FAILURE = "provider_failure"

    def __str__(self) -> str:
        """Return the wire value of the kind."""
        return self.value


#: ``response_kind`` values a model may put in its structured final answer.
#: Everything else is the runtime's decision, never the model's.
MODEL_RESPONSE_KINDS: dict[str, AnswerKind] = {
    "answer": AnswerKind.ANSWER,
    "partial": AnswerKind.PARTIAL_ANSWER,
    "clarification": AnswerKind.CLARIFICATION_REQUIRED,
    "unsupported": AnswerKind.UNSUPPORTED_REQUEST,
    "unavailable": AnswerKind.UNAVAILABLE_VALUE,
}


@dataclass(frozen=True, slots=True)
class VerifiedFact:
    """A machine-verified numeric statement rendered from typed data."""

    claim_id: str
    metric_identity: str
    account_id: str | None
    period: str
    currency: str
    comparison_basis: str
    direction: str
    value: str
    unit: str
    text: str
    cell_ids: tuple[str, ...]
    account_name: str | None = None
    metric_label: str = ""
    formatted_value: str = ""
    evidence_note: str = ""

    def to_json(self) -> dict[str, object]:
        """Return the fact as a canonical JSON object."""
        return {
            "claim_id": self.claim_id,
            "metric_identity": self.metric_identity,
            "account": self.account_id,
            "account_name": self.account_name,
            "metric_label": self.metric_label,
            "period": self.period,
            "currency": self.currency,
            "comparison_basis": self.comparison_basis,
            "direction": self.direction,
            "value": self.value,
            "formatted_value": self.formatted_value,
            "unit": self.unit,
            "text": self.text,
            "cell_ids": list(self.cell_ids),
            "evidence_note": self.evidence_note,
        }
