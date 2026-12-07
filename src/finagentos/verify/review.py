"""Reviewer actions and the closed status set.

Review is annotation, not verification (FR-35, AC-6.11, AC-18.6).  A
reviewer may move a claim to ``human-annotated`` or ``rejected`` only; no
reviewer input and no code path in this module can produce ``verified``.
The verified-claim count therefore never changes because of a review.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import StrEnum

from finagentos.verify.errors import ReviewError
from finagentos.verify.verifier import ClaimStatus, Verdict

__all__ = ["ReviewDecision", "ReviewOutcome", "apply_review"]


class ReviewDecision(StrEnum):
    """The two actions a reviewer may take (PRD W3, AC-6.11)."""

    ANNOTATE = "annotate"
    REJECT = "reject"

    def __str__(self) -> str:
        """Return the wire value of the decision."""
        return self.value


@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    """The verdict after a reviewer action, with its recorded reason."""

    verdict: Verdict
    decision: ReviewDecision
    reason: str

    @property
    def status(self) -> ClaimStatus:
        """Return the status after the review."""
        return self.verdict.status


def apply_review(verdict: Verdict, decision: ReviewDecision, reason: str) -> ReviewOutcome:
    """Apply one reviewer action to a verdict (AC-6.11).

    ``annotate`` accepts an ``unsupported`` or ``unverifiable`` claim for
    inclusion as ``human-annotated``; it never promotes it to ``verified``.
    ``reject`` removes a claim from the narrative and leaves it in the
    ledger.  A verified claim cannot be annotated (that would reduce the
    verified count without a verification failure) and a rejected claim is
    terminal.

    Raises:
        ReviewError: the decision is illegal for the current status, or the
            reason is empty.
    """
    if not isinstance(decision, ReviewDecision):
        raise ReviewError("review decision must be a ReviewDecision")
    if not isinstance(reason, str) or not reason.strip():
        raise ReviewError("a reviewer action requires a non-empty reason")

    if decision is ReviewDecision.REJECT:
        if verdict.status is ClaimStatus.REJECTED:
            raise ReviewError("a rejected claim cannot be rejected again")
        updated = dataclasses.replace(
            verdict,
            status=ClaimStatus.REJECTED,
            review_reason=reason,
        )
        return ReviewOutcome(verdict=updated, decision=decision, reason=reason)

    if verdict.status is ClaimStatus.VERIFIED:
        raise ReviewError("a verified claim is not annotated; it has no verification failure")
    if verdict.status is ClaimStatus.REJECTED:
        raise ReviewError("a rejected claim cannot be annotated")
    updated = dataclasses.replace(
        verdict,
        status=ClaimStatus.HUMAN_ANNOTATED,
        review_reason=reason,
    )
    return ReviewOutcome(verdict=updated, decision=decision, reason=reason)
