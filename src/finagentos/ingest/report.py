"""The data-quality report (AC-2.4, AC-2.5, AC-2.6).

Every source row read by an import receives exactly one disposition —
``accepted``, ``warning`` or ``blocked`` — and the report's three counts
sum to the total number of rows read (AC-2.6).  Blocking findings carry a
machine-readable reason code (AC-2.4); recoverable anomalies such as an
extreme amount are accepted **with** a warning (AC-2.5).

The report is deterministic: the same rows always produce the same JSON
and CSV text, in row order, so two identical imports produce identical
reports.
"""

from __future__ import annotations

import csv
import dataclasses
import io
from enum import StrEnum
from typing import Final

from finagentos.domain.serialization import canonical_json

__all__ = ["Finding", "QualityReport", "ReasonCode", "RowStatus"]

_STATUS_ACCEPTED: Final[str] = "accepted"
_STATUS_WARNING: Final[str] = "warning"
_STATUS_BLOCKED: Final[str] = "blocked"


class RowStatus(StrEnum):
    """The disposition of one imported row."""

    ACCEPTED = _STATUS_ACCEPTED
    WARNING = _STATUS_WARNING
    BLOCKED = _STATUS_BLOCKED

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


class ReasonCode(StrEnum):
    """Machine-readable reason codes for data-quality findings (AC-2.4)."""

    UNKNOWN_ACCOUNT = "unknown_account"
    UNKNOWN_PERIOD = "unknown_period"
    CURRENCY_MISMATCH = "currency_mismatch"
    AMOUNT_UNPARSEABLE = "amount_unparseable"
    AMOUNT_PRECISION = "amount_precision"
    AMOUNT_MISSING = "amount_missing"
    REQUIRED_FIELD_MISSING = "required_field_missing"
    DERIVED_ACCOUNT = "derived_account_blocked"
    DUPLICATE_ROW_ID = "duplicate_row_id"
    FORMULA_CELL = "formula_cell"
    MACRO_WORKBOOK = "macro_workbook"
    EXTREME_AMOUNT = "extreme_amount"
    FLOAT_CELL = "float_cell"
    AMOUNT_OVERFLOW = "amount_overflow"
    DUPLICATE_DETAIL = "duplicate_detail"

    def __str__(self) -> str:
        """Return the wire value of the reason code."""
        return self.value


#: Reasons that block a row (and therefore the whole import).
BLOCKING_REASONS: Final[frozenset[ReasonCode]] = frozenset(
    {
        ReasonCode.UNKNOWN_ACCOUNT,
        ReasonCode.UNKNOWN_PERIOD,
        ReasonCode.CURRENCY_MISMATCH,
        ReasonCode.AMOUNT_UNPARSEABLE,
        ReasonCode.AMOUNT_PRECISION,
        ReasonCode.AMOUNT_MISSING,
        ReasonCode.REQUIRED_FIELD_MISSING,
        ReasonCode.DERIVED_ACCOUNT,
        ReasonCode.DUPLICATE_ROW_ID,
        ReasonCode.FORMULA_CELL,
        ReasonCode.MACRO_WORKBOOK,
        ReasonCode.AMOUNT_OVERFLOW,
        ReasonCode.DUPLICATE_DETAIL,
    }
)


@dataclasses.dataclass(frozen=True, slots=True)
class Finding:
    """One data-quality finding against one source row."""

    row_index: int
    row_id: str | None
    reason: ReasonCode
    blocking: bool
    message: str


@dataclasses.dataclass(frozen=True, slots=True)
class QualityReport:
    """The data-quality summary of one import.

    ``accepted + warning + blocked == rows_read`` always holds (AC-2.6).
    """

    rows_read: int
    accepted: int
    warning: int
    blocked: int
    findings: tuple[Finding, ...]

    def summary(self) -> dict[str, int | str]:
        """Return the counts and the report's blocking status."""
        return {
            "rows_read": self.rows_read,
            "accepted": self.accepted,
            "warning": self.warning,
            "blocked": self.blocked,
            "status": "blocked" if self.blocked else "ok",
        }

    def to_json(self) -> str:
        """Return the full report as canonical JSON."""
        return canonical_json(
            {
                "summary": self.summary(),
                "findings": [
                    {
                        "row_index": finding.row_index,
                        "row_id": finding.row_id,
                        "reason": finding.reason.value,
                        "blocking": finding.blocking,
                        "message": finding.message,
                    }
                    for finding in self.findings
                ],
            }
        )

    def to_csv(self) -> str:
        """Return the report's findings as RFC-4180-safe CSV text.

        Every field is quoted by :mod:`csv` with ``QUOTE_MINIMAL``, so a
        message that itself contains a comma, quote or newline cannot break
        the record structure (AC-8.6's export-safety rule, applied here to
        the report too).  The ``message`` field is prefixed with a single
        quote when it begins with ``=``, ``+``, ``-`` or ``@`` so the report
        itself is formula-injection safe.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["row_index", "row_id", "reason", "blocking", "message"])
        for finding in self.findings:
            message = finding.message
            if message.startswith(("=", "+", "-", "@")):
                message = "'" + message
            writer.writerow(
                [
                    finding.row_index,
                    finding.row_id or "",
                    finding.reason.value,
                    "true" if finding.blocking else "false",
                    message,
                ]
            )
        return buffer.getvalue()
