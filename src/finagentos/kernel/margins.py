"""Gross and operating margins (PRD §7.3, docs/FINANCIAL-MODEL.md §7).

A margin is the *relevant profit divided by revenue*:

    gross margin      = gross profit      / revenue
    operating margin  = operating result  / revenue

Margins are **ratios** (``1 == 100 %``), never percentages; a difference of
two margins is a difference of ratios, presented in percentage points only at
the presentation boundary (the same rule as the variance percentage).

A margin is computed **only when it is defined** (the owner assumption
documented in docs/FINANCIAL-MODEL.md §7):

* the profit input (gross profit / operating result) of the side must be
  available — otherwise the reason is ``missing_input``;
* the revenue of the side must be present — otherwise the reason is
  ``missing_input`` as well (missing data is never treated as a zero);
* the revenue of the side must be **strictly positive**.  A zero revenue
  gives reason ``zero_revenue`` and a negative revenue gives reason
  ``negative_revenue``; neither invents a ratio and neither raises.

Like every kernel value, a margin carries the merged lineage of its inputs
(the profit line and the revenue leaf lines), the comparison basis it was
computed under and the model version.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from finagentos.domain.accounts import AccountType, SignRule
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability, classify_variance
from finagentos.kernel.pnl import (
    LineKind,
    PnlStatement,
    _merge_lineage,
    pnl_lines,
)
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import RATIO_CONTEXT, presented_percentage

__all__ = [
    "MarginKind",
    "MarginLine",
    "margin_lines",
]

#: Context for ratio arithmetic, shared with the variance percentages: the
#: 28-digit working precision, half-up, without the ``Inexact`` trap.
_MARGIN_CONTEXT: Final[decimal.Context] = RATIO_CONTEXT

LineageTriple = tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]


class MarginKind(StrEnum):
    """Which profit a margin is taken over."""

    GROSS_MARGIN = "gross_margin"
    OPERATING_MARGIN = "operating_margin"

    def __str__(self) -> str:
        """Return the wire value of the kind."""
        return self.value


@dataclass(frozen=True, slots=True)
class MarginLine:
    """One margin line: the ratio, its sides and their difference.

    ``margin_actual`` and ``margin_budget`` are unrounded ratios
    (``1 == 100 %``) or ``None`` when the margin is undefined on that side;
    ``reason_actual`` / ``reason_budget`` state why (``missing_input``,
    ``zero_revenue`` or ``negative_revenue``).  ``difference`` is the
    actual-minus-budget difference of the two ratios — a *percentage-point*
    difference once presented — and is ``None`` when either side is
    undefined.  A positive difference is Favourable: margins are profit-type
    metrics (PRD §7.3).
    """

    cell_key: str
    metric_identity: str
    kind: MarginKind
    period_id: str
    currency: str
    comparison_basis: str
    formula: str
    profit_actual: Money | None
    profit_budget: Money | None
    revenue_actual: Money | None
    revenue_budget: Money | None
    margin_actual: Decimal | None
    margin_budget: Decimal | None
    reason_actual: str | None
    reason_budget: str | None
    difference: Decimal | None
    difference_presented: Decimal | None
    favourability: Favourability | None
    lineage_batch_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


def _margin_of(
    profit: Money | None,
    revenue: Money | None,
) -> tuple[Decimal | None, str | None]:
    """Return the margin ratio of one side, or ``None`` with its reason.

    The ratio is computed at the 28-digit working precision from unrounded
    amounts and is never rounded here: rounding happens only at the
    presentation boundary.
    """
    if profit is None:
        return None, "missing_input"
    if revenue is None:
        return None, "missing_input"
    if revenue.is_zero():
        return None, "zero_revenue"
    if revenue.amount < 0:
        return None, "negative_revenue"
    with decimal.localcontext(_MARGIN_CONTEXT):
        return profit.amount / revenue.amount, None


def _revenue_of_statement(
    statement: PnlStatement,
) -> tuple[Money | None, Money | None, LineageTriple]:
    """Return the summed revenue per side and its merged lineage.

    Revenue is the sum of the leaf revenue lines; a side is available only
    when every revenue leaf line is available on that side.
    """
    revenue_actual: Money | None = None
    revenue_budget: Money | None = None
    lineage: LineageTriple = (), (), ()
    revenue_complete_actual = True
    revenue_complete_budget = True
    for line in statement.lines:
        if line.kind is not LineKind.LEAF or line.account_type != AccountType.REVENUE.value:
            continue
        lineage = _merge_lineage(
            lineage,
            (line.lineage_batch_ids, line.lineage_row_ids, line.lineage_source_sha256s),
        )
        if line.actual is None:
            revenue_complete_actual = False
        else:
            revenue_actual = line.actual if revenue_actual is None else revenue_actual + line.actual
        if line.budget is None:
            revenue_complete_budget = False
        else:
            revenue_budget = line.budget if revenue_budget is None else revenue_budget + line.budget
    if not revenue_complete_actual:
        revenue_actual = None
    if not revenue_complete_budget:
        revenue_budget = None
    return revenue_actual, revenue_budget, lineage


def margin_lines(
    snapshot: Snapshot,
    period: str,
    statement: PnlStatement | None = None,
) -> tuple[MarginLine, MarginLine]:
    """Compute the gross and operating margins of one period.

    Args:
        snapshot: the kernel snapshot.
        period: the ``YYYY-MM`` period.
        statement: a precomputed P&L statement; computed when omitted.

    Returns:
        ``(gross margin, operating margin)``.  Each line carries the exact
        profit and revenue inputs it was computed from, the unrounded ratios
        (or the explicit reason they are undefined) and the actual-vs-budget
        difference of the ratios with its favourability label.
    """
    if statement is None:
        statement = pnl_lines(snapshot, period)
    comparison_dataset = snapshot.basis(snapshot.comparison_basis)
    comparison_basis = f"actual_vs_{comparison_dataset.label}"

    revenue_actual, revenue_budget, revenue_lineage = _revenue_of_statement(statement)

    gross_profit = statement.gross_profit()
    operating_result = statement.operating_result()
    profit_lineage = _merge_lineage(
        (
            gross_profit.lineage_batch_ids,
            gross_profit.lineage_row_ids,
            gross_profit.lineage_source_sha256s,
        ),
        (
            operating_result.lineage_batch_ids,
            operating_result.lineage_row_ids,
            operating_result.lineage_source_sha256s,
        ),
    )
    lineage = _merge_lineage(revenue_lineage, profit_lineage)

    gross_margin, gross_reason_actual = _margin_of(gross_profit.actual, revenue_actual)
    gross_budget_margin, gross_reason_budget = _margin_of(gross_profit.budget, revenue_budget)
    operating_margin, operating_reason_actual = _margin_of(operating_result.actual, revenue_actual)
    operating_budget_margin, operating_reason_budget = _margin_of(
        operating_result.budget, revenue_budget
    )

    lines: list[MarginLine] = []
    for (
        kind,
        formula,
        profit_line,
        margin_actual,
        margin_budget,
        reason_actual,
        reason_budget,
    ) in (
        (
            MarginKind.GROSS_MARGIN,
            "gross_profit / revenue",
            gross_profit,
            gross_margin,
            gross_budget_margin,
            gross_reason_actual,
            gross_reason_budget,
        ),
        (
            MarginKind.OPERATING_MARGIN,
            "operating_result / revenue",
            operating_result,
            operating_margin,
            operating_budget_margin,
            operating_reason_actual,
            operating_reason_budget,
        ),
    ):
        difference: Decimal | None = None
        difference_presented: Decimal | None = None
        favourability: Favourability | None = None
        if margin_actual is not None and margin_budget is not None:
            with decimal.localcontext(_MARGIN_CONTEXT):
                difference = margin_actual - margin_budget
            difference_presented = presented_percentage(difference)
            favourability = classify_variance(difference, SignRule.PROFIT_TYPE)
        lines.append(
            MarginLine(
                cell_key=f"{period}:{kind.value}",
                metric_identity=f"margin:{kind.value}:{period}",
                kind=kind,
                period_id=period,
                currency=snapshot.currency.code,
                comparison_basis=comparison_basis,
                formula=formula,
                profit_actual=profit_line.actual,
                profit_budget=profit_line.budget,
                revenue_actual=revenue_actual,
                revenue_budget=revenue_budget,
                margin_actual=margin_actual,
                margin_budget=margin_budget,
                reason_actual=reason_actual,
                reason_budget=reason_budget,
                difference=difference,
                difference_presented=difference_presented,
                favourability=favourability,
                lineage_batch_ids=lineage[0],
                lineage_row_ids=lineage[1],
                lineage_source_sha256s=lineage[2],
                model_version=snapshot.model_version,
            )
        )
    gross, operating = lines
    return gross, operating
