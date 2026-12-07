"""Deterministic CSV exports of report data (B7.2).

Documented schemas
------------------

``claim_ledger`` — one row per durable claim, sorted by ``claim_id``:

    claim_id, claim_type, status, original_status, reason_codes, text, value,
    unit_kind, unit_scale, metric_identity, account, period, currency,
    comparison_basis, direction, cell_ids, row_ids, snapshot_id,
    fact_pack_digest, verification_version, template_id, model_id,
    prompt_version, reviewer, review_decision, review_reason

``data_quality`` — one row per selected dataset:

    dataset_label, rows_read, accepted, warning, blocked, status

``variance`` — one row per P&L variance line:

    account_code, account_name, actual, budget, variance, variance_pct,
    favourability, reason

Text fields are neutralised against spreadsheet formula injection (AC-8.6).
Numeric fields are written as plain exact decimals; a negative number stays a
number, not an apostrophe-prefixed string.
"""

from __future__ import annotations

import csv
import decimal
import io
from collections.abc import Iterable, Sequence
from decimal import Decimal

from finagentos.domain.canonical import canonical_decimal
from finagentos.report.formatting import csv_number, neutralise_csv_cell
from finagentos.report.model import TEMPLATE_ID, ClaimView, ManagementReport

__all__ = [
    "CLAIM_LEDGER_COLUMNS",
    "DATA_QUALITY_COLUMNS",
    "VARIANCE_COLUMNS",
    "render_claim_ledger_csv",
    "render_data_quality_csv",
    "render_variance_csv",
]

CLAIM_LEDGER_COLUMNS: tuple[str, ...] = (
    "claim_id",
    "claim_type",
    "status",
    "original_status",
    "reason_codes",
    "text",
    "value",
    "unit_kind",
    "unit_scale",
    "metric_identity",
    "account",
    "period",
    "currency",
    "comparison_basis",
    "direction",
    "cell_ids",
    "row_ids",
    "snapshot_id",
    "fact_pack_digest",
    "verification_version",
    "template_id",
    "model_id",
    "prompt_version",
    "reviewer",
    "review_decision",
    "review_reason",
)

DATA_QUALITY_COLUMNS: tuple[str, ...] = (
    "dataset_label",
    "rows_read",
    "accepted",
    "warning",
    "blocked",
    "status",
)

VARIANCE_COLUMNS: tuple[str, ...] = (
    "account_code",
    "account_name",
    "actual",
    "budget",
    "variance",
    "variance_pct",
    "favourability",
    "reason",
)


def _write(columns: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """Serialise rows with canonical line endings and deterministic quoting."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue()


def _join(values: Iterable[str]) -> str:
    return "|".join(values)


def render_claim_ledger_csv(views: Sequence[ClaimView], *, template_id: str = TEMPLATE_ID) -> str:
    """Render the claim ledger CSV, sorted by claim id."""
    rows: list[tuple[str, ...]] = []
    for claim in sorted(views, key=lambda item: item.claim_id):
        rows.append(
            (
                neutralise_csv_cell(claim.claim_id),
                neutralise_csv_cell(claim.claim_type),
                neutralise_csv_cell(claim.status),
                neutralise_csv_cell(claim.original_status),
                neutralise_csv_cell(_join(claim.reasons)),
                neutralise_csv_cell(claim.text),
                canonical_decimal(claim.value),
                neutralise_csv_cell(claim.unit_kind),
                str(claim.unit_scale),
                neutralise_csv_cell(claim.metric_identity),
                neutralise_csv_cell(claim.account_id or ""),
                neutralise_csv_cell(claim.period),
                neutralise_csv_cell(claim.currency),
                neutralise_csv_cell(claim.comparison_basis),
                neutralise_csv_cell(claim.direction),
                neutralise_csv_cell(_join(claim.cell_ids)),
                neutralise_csv_cell(_join(claim.row_ids)),
                neutralise_csv_cell(claim.snapshot_id),
                neutralise_csv_cell(claim.fact_pack_digest),
                neutralise_csv_cell(claim.verification_version),
                neutralise_csv_cell(template_id),
                neutralise_csv_cell(claim.model_id or ""),
                neutralise_csv_cell(claim.prompt_version or ""),
                neutralise_csv_cell(claim.reviewer or ""),
                neutralise_csv_cell(claim.review_decision or ""),
                neutralise_csv_cell(claim.review_reason or ""),
            )
        )
    return _write(CLAIM_LEDGER_COLUMNS, rows)


def render_data_quality_csv(report: ManagementReport) -> str:
    """Render the data-quality summary CSV."""
    rows = [
        (
            neutralise_csv_cell(row.dataset_label),
            "" if row.rows_read is None else str(row.rows_read),
            "" if row.accepted is None else str(row.accepted),
            "" if row.warning is None else str(row.warning),
            "" if row.blocked is None else str(row.blocked),
            neutralise_csv_cell(row.status),
        )
        for row in report.data_quality
    ]
    return _write(DATA_QUALITY_COLUMNS, rows)


def render_variance_csv(report: ManagementReport) -> str:
    """Render the variance table CSV with exact decimal strings."""
    exponent = report.metadata.currency_exponent
    rows = [
        (
            neutralise_csv_cell(row.account_code or ""),
            neutralise_csv_cell(row.account_name),
            csv_number(row.actual, exponent),
            csv_number(row.budget, exponent),
            csv_number(row.variance, exponent),
            _percentage_csv(row.variance_pct),
            neutralise_csv_cell(row.direction),
            neutralise_csv_cell(row.reason or ""),
        )
        for row in report.variance_rows
    ]
    return _write(VARIANCE_COLUMNS, rows)


def _percentage_csv(value: Decimal | None) -> str:
    """Write a ratio as exact percentage points, or an empty field.

    The machine-readable export must not be presentation-rounded: the value
    is the unrounded ratio scaled by 100 and serialised as a canonical
    decimal string.  Human-readable HTML/Markdown keep their 2-decimal
    presentation.
    """
    if value is None:
        return ""
    with decimal.localcontext() as context:
        context.prec = 64
        context.rounding = decimal.ROUND_HALF_UP
        scaled = value * Decimal(100)
    return canonical_decimal(scaled)
