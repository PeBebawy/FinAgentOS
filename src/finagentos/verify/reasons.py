"""The closed reason-code vocabulary of the verification engine.

Every reason code is copied verbatim from PRD AC-6.2/AC-6.3/AC-6.8 and
ARCHITECTURE.md §9.3.  The set is closed: a new reason code is a change to
the documented verification policy, not an implementation detail.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = ["ReasonCode"]


class ReasonCode(StrEnum):
    """Why a claim was not verified, using the documented vocabulary."""

    INCOMPLETE_CLAIM = "incomplete_claim"
    UNKNOWN_CLAIM_TYPE = "unknown_claim_type"
    NOT_MACHINE_VERIFIABLE = "not_machine_verifiable"
    UNKNOWN_CELL_ID = "unknown_cell_id"
    UNKNOWN_ROW_ID = "unknown_row_id"
    METRIC_MISMATCH = "metric_mismatch"
    ACCOUNT_MISMATCH = "account_mismatch"
    PERIOD_MISMATCH = "period_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    BASIS_MISMATCH = "basis_mismatch"
    DIRECTION_MISMATCH = "direction_mismatch"
    VALUE_MISMATCH = "value_mismatch"
    UNCITED_NUMBER = "uncited_number"

    def __str__(self) -> str:
        """Return the wire value of the reason code."""
        return self.value
