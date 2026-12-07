"""Explicit cross-period comparison of one P&L metric.

``compare_periods`` is a kernel operation, not an agent calculation: the
difference of two authoritative actual values is produced here so the agent
and every other consumer copy the same exact number.  Only actual-vs-prior
comparison of a *declared* metric is supported; a budget comparison across
periods or an unknown metric is refused rather than approximated.
"""

from __future__ import annotations

from dataclasses import dataclass

from finagentos.domain.money import Money
from finagentos.kernel.errors import UnknownAccountError
from finagentos.kernel.pnl import LineKind, PnlLine, PnlStatement, pnl_lines
from finagentos.kernel.snapshot import Snapshot

__all__ = ["PeriodComparison", "compare_actual"]


@dataclass(frozen=True, slots=True)
class PeriodComparison:
    """One exact actual-vs-prior comparison for a declared metric."""

    metric: str
    account_id: str | None
    account_code: str | None
    metric_identity: str
    period: str
    prior_period: str
    currency: str
    comparison_basis: str
    current: Money | None
    prior: Money | None
    difference: Money | None
    missing_reason: str | None
    cell_key_current: str
    cell_key_prior: str
    lineage_row_ids: tuple[str, ...]


def _select_line(statement: PnlStatement, metric: str) -> PnlLine:
    """Resolve a metric to one declared P&L line, or refuse it."""
    if metric == "gross_profit":
        return statement.gross_profit()
    if metric == "operating_result":
        return statement.operating_result()
    for line in statement.lines:
        if line.account_code == metric and line.kind is LineKind.LEAF:
            return line
    raise UnknownAccountError(
        f"metric {metric!r} is not a declared P&L line in period "
        f"{statement.period_id}; supported metrics are account codes, "
        "'gross_profit' and 'operating_result'"
    )


def compare_actual(
    snapshot: Snapshot, *, metric: str, period: str, prior_period: str
) -> PeriodComparison:
    """Compare one metric's actual value between two explicit periods.

    Raises:
        UnknownAccountError: the metric is not a declared P&L line.
        ValueError: the periods are identical.
    """
    if period == prior_period:
        raise ValueError("a comparison needs two distinct periods")
    current_statement = pnl_lines(snapshot, period)
    prior_statement = pnl_lines(snapshot, prior_period)
    current_line = _select_line(current_statement, metric)
    prior_line = _select_line(prior_statement, metric)

    current = current_line.actual
    prior = prior_line.actual
    difference: Money | None = None
    missing_reason: str | None = None
    if current is None and prior is None:
        missing_reason = "missing_both_periods"
    elif current is None:
        missing_reason = "missing_current_period"
    elif prior is None:
        missing_reason = "missing_prior_period"
    else:
        difference = current - prior

    row_ids = tuple(sorted(set(current_line.lineage_row_ids) | set(prior_line.lineage_row_ids)))
    return PeriodComparison(
        metric=metric,
        account_id=current_line.account_id,
        account_code=current_line.account_code,
        metric_identity=current_line.metric_identity,
        period=period,
        prior_period=prior_period,
        currency=snapshot.currency.code,
        comparison_basis="prior_vs_actual",
        current=current,
        prior=prior,
        difference=difference,
        missing_reason=missing_reason,
        cell_key_current=current_line.cell_key,
        cell_key_prior=prior_line.cell_key,
        lineage_row_ids=row_ids,
    )
