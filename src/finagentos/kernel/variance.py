"""Budget vs actual variance with explicit favourability (PRD §7.3, M3).

Variance is always ``actual - budget`` on the natural sign of the metric,
and favourability derives from the account's sign rule — never from the raw
sign (PRD §7.3).  The labelling itself lives in
:mod:`finagentos.domain.variance`; this module only decides *which* values
feed it and reports the unavailability reasons explicitly:

* a line with actual **and** budget present has a signed variance, a
  percentage and a label;
* a line with a **zero budget** still gets its absolute variance, but the
  percentage is ``None`` with reason ``zero_budget`` — a budget of 0 never
  produces a division error and never silently reports 0 % (AC-3.3);
* a line with a **missing** side has no variance at all: the reason is
  ``missing_actual`` / ``missing_budget`` / ``missing_both`` — missing data
  is never treated as a genuine zero.

Percentage convention (owner assumption, documented in
docs/FINANCIAL-MODEL.md §7): the percentage is ``variance / abs(budget)``,
so its sign always matches the sign of the absolute variance, and the
budget denominator cannot flip it when a budget is negative.  The ratio is
computed at the 28-digit working precision from unrounded amounts and is
rounded only for presentation.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.domain.accounts import SignRule
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability, classify_variance
from finagentos.kernel.pnl import LineKind, PnlStatement, pnl_lines
from finagentos.kernel.snapshot import Snapshot

__all__ = [
    "PERCENTAGE_DECIMALS",
    "AggregateVariance",
    "VarianceLine",
    "VarianceMeasure",
    "aggregate_variance",
    "measure_variance",
    "presented_percentage",
    "variance_lines",
]

#: Presentation decimals of a variance percentage (0.01 percentage points).
PERCENTAGE_DECIMALS: Final[int] = 4

#: Context for ratio arithmetic: the working precision, without the
#: ``Inexact`` trap — a ratio of minor-unit amounts is almost never exact,
#: and the PRD's tolerance for percentages (<= 0.1 percentage points) is
#: many orders of magnitude wider than one digit in the 28th place.
RATIO_CONTEXT: Final[decimal.Context] = decimal.Context(
    prec=28,
    rounding=decimal.ROUND_HALF_UP,
)


@dataclass(frozen=True, slots=True)
class VarianceLine:
    """One budget-vs-actual variance line."""

    cell_key: str
    metric_identity: str
    account_code: str | None
    account_name: str
    account_type: str
    sign_rule: str
    kind: LineKind
    period_id: str
    currency: str
    actual: Money | None
    budget: Money | None
    variance: Money | None
    variance_pct: Decimal | None
    variance_pct_presented: Decimal | None
    favourability: Favourability | None
    missing_reason: str | None
    zero_budget: bool
    comparison_basis: str
    formula: str
    lineage_batch_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


def presented_percentage(value: Decimal) -> Decimal:
    """Round a percentage for presentation: half-up, four decimals.

    The unrounded ratio is what comparisons and verification use (PRD
    §7.1); this rounding happens only at the presentation boundary.  The
    value is a *ratio* (1 == 100 %), so four decimals are 0.01 percentage
    points — well inside the 0.1-percentage-point comparison tolerance.
    """
    quantum = Decimal(1).scaleb(-PERCENTAGE_DECIMALS)
    with decimal.localcontext(RATIO_CONTEXT):
        rounded = value.quantize(quantum)
    if rounded.is_zero() and rounded.is_signed():
        rounded = -rounded
    return rounded


@dataclass(frozen=True, slots=True)
class VarianceMeasure:
    """The exact variance facts of one (actual, budget) pair.

    This is the single arithmetic path that turns two amounts and a sign
    rule into the absolute variance, the ratio (``variance / abs(budget)``),
    its presentation rounding and the favourability label.  Both a P&L line
    and an aggregate metric (total revenue, total gross profit, ...) use it,
    so a displayed KPI can never mix one metric's amount with another
    metric's percentage.
    """

    variance: Money | None
    variance_pct: Decimal | None
    variance_pct_presented: Decimal | None
    favourability: Favourability | None
    zero_budget: bool
    missing_reason: str | None


def measure_variance(
    actual: Money | None,
    budget: Money | None,
    sign_rule: SignRule,
    *,
    missing_budget_reason: str = "missing_budget",
) -> VarianceMeasure:
    """Measure the variance of one pair of amounts exactly.

    Args:
        actual: the actual amount, or ``None`` when unavailable.
        budget: the comparison amount, or ``None`` when unavailable.
        sign_rule: the metric's sign rule (the only favourability source).
        missing_budget_reason: the reason to report when the comparison side
            is missing (``missing_budget`` by default; the comparison
            dataset's label when the statement names it).

    Returns:
        A :class:`VarianceMeasure`.  A zero budget yields the absolute
        variance but no ratio (``zero_budget``); a missing side yields no
        variance at all and an explicit reason.
    """
    if actual is None and budget is None:
        return VarianceMeasure(None, None, None, None, False, "missing_both")
    if actual is None:
        return VarianceMeasure(None, None, None, None, False, "missing_actual")
    if budget is None:
        return VarianceMeasure(None, None, None, None, False, missing_budget_reason)
    variance = actual - budget
    favourability = classify_variance(variance.amount, sign_rule)
    if budget.is_zero():
        return VarianceMeasure(variance, None, None, favourability, True, None)
    with decimal.localcontext(RATIO_CONTEXT):
        ratio = variance.amount / abs(budget.amount)
    return VarianceMeasure(
        variance,
        ratio,
        presented_percentage(ratio),
        favourability,
        False,
        None,
    )


@dataclass(frozen=True, slots=True)
class AggregateVariance:
    """One aggregate KPI measured against its comparison side.

    ``actual``, ``budget``, ``variance`` and ``variance_pct`` all describe
    the *same* aggregate metric (for example total revenue across every
    revenue leaf), so the four values satisfy the variance identity exactly:
    ``variance == actual - budget`` and ``variance_pct == variance /
    abs(budget)`` at the working precision.
    """

    metric_identity: str
    period_id: str
    currency: str
    sign_rule: str
    comparison_basis: str
    actual: Money | None
    budget: Money | None
    variance: Money | None
    variance_pct: Decimal | None
    variance_pct_presented: Decimal | None
    favourability: Favourability | None
    zero_budget: bool
    missing_reason: str | None


def aggregate_variance(
    *,
    metric_identity: str,
    period_id: str,
    currency: str,
    actual: Money | None,
    budget: Money | None,
    sign_rule: SignRule,
    comparison_basis: str,
) -> AggregateVariance:
    """Measure an aggregate metric without borrowing any line's percentage.

    Raises:
        ValueError: the two amounts do not share one currency.
    """
    if actual is not None and budget is not None and actual.currency != budget.currency:
        raise ValueError("aggregate variance operands must share one currency")
    measure = measure_variance(actual, budget, sign_rule)
    return AggregateVariance(
        metric_identity=metric_identity,
        period_id=period_id,
        currency=currency,
        sign_rule=sign_rule.value,
        comparison_basis=comparison_basis,
        actual=actual,
        budget=budget,
        variance=measure.variance,
        variance_pct=measure.variance_pct,
        variance_pct_presented=measure.variance_pct_presented,
        favourability=measure.favourability,
        zero_budget=measure.zero_budget,
        missing_reason=measure.missing_reason,
    )


def variance_lines(
    snapshot: Snapshot,
    period: str,
    statement: PnlStatement | None = None,
) -> list[VarianceLine]:
    """Compute budget-vs-actual variance lines for one period.

    Args:
        snapshot: the kernel snapshot.
        period: the ``YYYY-MM`` period.
        statement: a precomputed P&L statement; computed when omitted.

    Returns:
        One :class:`VarianceLine` per P&L line (leaf and derived), with the
        variance, its percentage (or ``None`` for a zero budget or a missing
        side) and the favourability label from the account's sign rule.
    """
    if statement is None:
        statement = pnl_lines(snapshot, period)
    actual_dataset = snapshot.basis(snapshot.actual_label)
    comparison_dataset = snapshot.basis(snapshot.comparison_basis)
    comparison_basis = f"actual_vs_{comparison_dataset.label}"

    lines: list[VarianceLine] = []
    for line in statement.lines:
        actual = line.actual
        budget = line.budget
        measure = measure_variance(
            actual,
            budget,
            _sign_rule(line.sign_rule),
            missing_budget_reason=f"missing_{comparison_dataset.label}",
        )
        variance = measure.variance
        variance_pct = measure.variance_pct
        variance_pct_presented = measure.variance_pct_presented
        favourability = measure.favourability
        zero_budget = measure.zero_budget
        missing_reason = measure.missing_reason

        batches = line.lineage_batch_ids
        rows = line.lineage_row_ids
        sha256s = line.lineage_source_sha256s
        lines.append(
            VarianceLine(
                cell_key=line.cell_key,
                metric_identity=line.metric_identity,
                account_code=line.account_code,
                account_name=line.account_name,
                account_type=line.account_type,
                sign_rule=line.sign_rule,
                kind=line.kind,
                period_id=line.period_id,
                currency=line.currency,
                actual=actual,
                budget=budget,
                variance=variance,
                variance_pct=variance_pct,
                variance_pct_presented=variance_pct_presented,
                favourability=favourability,
                missing_reason=missing_reason,
                zero_budget=zero_budget,
                comparison_basis=comparison_basis,
                formula=f"actual({actual_dataset.label}) - {comparison_dataset.label}",
                lineage_batch_ids=batches,
                lineage_row_ids=rows,
                lineage_source_sha256s=sha256s,
                model_version=line.model_version,
            )
        )
    return lines


def _sign_rule(value: str) -> SignRule:
    """Return the sign-rule enum the domain classifier expects."""
    return SignRule(value)
