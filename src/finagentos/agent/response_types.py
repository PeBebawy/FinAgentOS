"""Presentation dataclasses shared by the response and commentary layers.

They live in their own module so the deterministic commentary can consume a
verified fact without importing the response builder (which imports the
commentary).  Nothing here decides trust: a ``VerifiedFact`` is only ever
constructed from a claim the independent verifier sealed.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["VerifiedFact"]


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
