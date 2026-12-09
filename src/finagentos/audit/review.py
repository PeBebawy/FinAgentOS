"""Human review of deterministic audit findings (B15; FR-26).

A finding is a deterministic control result.  A review is a separate,
append-only human action: it can acknowledge an exception, mark it under
investigation, resolve it with an explanation, or record that an exception
remains.  A review **never** changes the control outcome and never converts a
failed control into a passed one.

The reviewer name is a local label supplied to the trusted local application;
it is not an authenticated multi-user identity.  Authorisation is the local API
token / CLI access, and the limitation is recorded on every review.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "ALLOWED_TRANSITIONS",
    "ReviewState",
    "ReviewTransitionError",
    "next_state",
    "validate_transition",
]


class ReviewState(StrEnum):
    """The documented human review states of an audit finding."""

    UNREVIEWED = "unreviewed"
    ACKNOWLEDGED = "acknowledged"
    UNDER_INVESTIGATION = "under_investigation"
    RESOLVED = "resolved"
    EXCEPTION_REMAINING = "exception_remaining"

    def __str__(self) -> str:
        """Return the wire value of the state."""
        return self.value

    @classmethod
    def from_wire(cls, value: object) -> ReviewState:
        """Parse a review state.

        Raises:
            ValueError: the token is not a documented state.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"review state must be a string, got {type(value).__name__}")
        try:
            return cls(value)
        except ValueError as error:
            raise ValueError(f"unknown review state {value!r}") from error


#: Allowed review transitions.  ``resolved`` and ``exception_remaining`` are
#: terminal for this minimal workflow; reopening would be a new, separately
#: authorised action, not an implicit side effect.
ALLOWED_TRANSITIONS: dict[ReviewState, frozenset[ReviewState]] = {
    ReviewState.UNREVIEWED: frozenset(
        {
            ReviewState.ACKNOWLEDGED,
            ReviewState.UNDER_INVESTIGATION,
            ReviewState.RESOLVED,
            ReviewState.EXCEPTION_REMAINING,
        }
    ),
    ReviewState.ACKNOWLEDGED: frozenset(
        {
            ReviewState.UNDER_INVESTIGATION,
            ReviewState.RESOLVED,
            ReviewState.EXCEPTION_REMAINING,
        }
    ),
    ReviewState.UNDER_INVESTIGATION: frozenset(
        {ReviewState.RESOLVED, ReviewState.EXCEPTION_REMAINING}
    ),
    ReviewState.RESOLVED: frozenset(),
    ReviewState.EXCEPTION_REMAINING: frozenset(),
}


class ReviewTransitionError(ValueError):
    """The requested review transition is not allowed."""


def validate_transition(current: ReviewState, next_state: ReviewState) -> None:
    """Raise :class:`ReviewTransitionError` when a transition is invalid."""
    if not isinstance(current, ReviewState) or not isinstance(next_state, ReviewState):
        raise ReviewTransitionError("review states must be ReviewState values")
    if next_state not in ALLOWED_TRANSITIONS[current]:
        raise ReviewTransitionError(
            f"a finding in state {current.value!r} cannot move to {next_state.value!r}"
        )


def next_state(current: ReviewState, decision: ReviewState) -> ReviewState:
    """Return the state after an authorised decision.

    Raises:
        ReviewTransitionError: the transition is invalid.
    """
    validate_transition(current, decision)
    return decision
