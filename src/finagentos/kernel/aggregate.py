"""Multi-period aggregation of authoritative P&L metrics (B14, v0.3).

The kernel already computes one *monthly* statement.  A management report also
asks for a *window*: quarter to date, year to date, a rolling range.  This
module sums the authoritative monthly values exactly and derives window ratios
from the summed numerator and denominator.

Rules (docs/FINANCIAL-MODEL.md §9):

* A window is an explicit, contiguous, ascending list of ``YYYY-MM`` periods.
  The kernel never infers a window from the clock.
* A side is aggregated only when **every** requested period carries a value on
  that side.  A partial window is unavailable (``status = partial``); the
  missing periods are listed and no subtotal is published, because a subtotal
  that silently omits a month is indistinguishable from a complete one.
* A genuine zero is a value; a missing month is not.  Neither is substituted
  for the other.
* A window ratio (margin) is ``summed numerator / summed denominator``.  Monthly
  margins are never averaged.
* A window percentage variance is ``variance / abs(summed comparison)``, never
  an average of monthly percentages.
* The comparison basis is explicit and travels into the metric identity, so a
  window claim cannot verify against a monthly cell of another basis.
"""

from __future__ import annotations

import decimal
import itertools
from dataclasses import dataclass, replace
from enum import StrEnum

from finagentos.domain.accounts import AccountType, SignRule
from finagentos.domain.money import Money
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.domain.variance import classify_variance
from finagentos.kernel.errors import UnknownAccountError
from finagentos.kernel.pnl import (
    LineKind,
    PnlLine,
    PnlStatement,
    cost_of_goods_total,
    operating_expenses_total,
    pnl_lines,
    revenue_total,
)
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import (
    RATIO_CONTEXT,
    aggregate_variance,
    presented_percentage,
)

__all__ = [
    "AggregateMargin",
    "AggregateMetric",
    "AggregateStatus",
    "aggregate_margin",
    "aggregate_metric",
    "period_window",
    "quarter_to_date",
    "year_to_date",
]

_PROFIT_TYPE = SignRule.PROFIT_TYPE
_MAX_WINDOW = 120

#: Canonical aggregate metrics that are a *sum of leaf lines* rather than a
#: single P&L line.  Each maps to ``(display name, account type, sign rule)``.
_SECTION_METRICS: dict[str, tuple[str, AccountType, SignRule]] = {
    "revenue": ("Revenue", AccountType.REVENUE, SignRule.PROFIT_TYPE),
    "cogs": ("Cost of goods sold", AccountType.COGS, SignRule.COST_TYPE),
    "opex": ("Operating expenses", AccountType.OPEX, SignRule.COST_TYPE),
}


class AggregateStatus(StrEnum):
    """Whether a requested window is complete, partial or wholly missing."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class AggregateMetric:
    """One exact metric aggregated over an explicit reporting window."""

    metric: str
    metric_identity: str
    account_code: str | None
    account_name: str
    account_type: str
    sign_rule: str
    window_start: str
    window_end: str
    periods: tuple[str, ...]
    currency: str
    actual_label: str
    comparison_label: str
    comparison_basis: str
    status: AggregateStatus
    actual: Money | None
    comparison: Money | None
    variance: Money | None
    variance_pct: decimal.Decimal | None
    variance_pct_presented: decimal.Decimal | None
    favourability: str | None
    zero_budget: bool
    missing_reason: str | None
    missing_actual_periods: tuple[str, ...]
    missing_comparison_periods: tuple[str, ...]
    actual_periods_present: tuple[str, ...]
    comparison_periods_present: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    lineage_batch_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


@dataclass(frozen=True, slots=True)
class AggregateMargin:
    """A window margin computed from summed numerator and denominator."""

    kind: str
    metric_identity: str
    window_start: str
    window_end: str
    periods: tuple[str, ...]
    currency: str
    actual_label: str
    comparison_label: str
    status: AggregateStatus
    actual_ratio: decimal.Decimal | None
    comparison_ratio: decimal.Decimal | None
    difference: decimal.Decimal | None
    difference_presented: decimal.Decimal | None
    favourability: str | None
    missing_actual_periods: tuple[str, ...]
    missing_comparison_periods: tuple[str, ...]
    missing_reason: str | None
    numerator_actual: Money | None
    numerator_comparison: Money | None
    denominator_actual: Money | None
    denominator_comparison: Money | None
    lineage_row_ids: tuple[str, ...]
    lineage_batch_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


def _parse_period(key: str) -> Period:
    """Return a validated :class:`Period`."""
    if not isinstance(key, str):
        raise ValueError(f"period must be a string, got {type(key).__name__}")
    return Period.from_key(key)


def period_window(start: str, end: str) -> tuple[str, ...]:
    """Return the contiguous ascending window ``start..end`` inclusive.

    Raises:
        ValueError: a key is invalid, the order is reversed, or the window is
            longer than 120 months (ten years — beyond the documented model
            horizon and certainly an input error).
    """
    first = _parse_period(start)
    last = _parse_period(end)
    if last < first:
        raise ValueError(f"window end {end!r} precedes start {start!r}")
    months = first.months_until(last)
    if months + 1 > _MAX_WINDOW:
        raise ValueError(f"a window may span at most {_MAX_WINDOW} months, got {months + 1}")
    return tuple(first.shift(index).key for index in range(months + 1))


def year_to_date(period: str, *, calendar: FiscalCalendar | None = None) -> tuple[str, ...]:
    """Return the fiscal year-to-date window ending at ``period``."""
    calendar = calendar or FiscalCalendar(1)
    current = _parse_period(period)
    start = calendar.fiscal_year_start(current)
    return period_window(start.key, current.key)


def quarter_to_date(period: str, *, calendar: FiscalCalendar | None = None) -> tuple[str, ...]:
    """Return the fiscal quarter-to-date window ending at ``period``.

    Quarters are aligned to the fiscal year start, not to the calendar month
    when the fiscal year begins in another month.
    """
    calendar = calendar or FiscalCalendar(1)
    current = _parse_period(period)
    fiscal_start = calendar.fiscal_year_start(current)
    offset = fiscal_start.months_until(current)
    quarter_start = fiscal_start.shift((offset // 3) * 3)
    return period_window(quarter_start.key, current.key)


def _validate_periods(periods: tuple[str, ...]) -> tuple[str, ...]:
    """Validate an explicit window and return its ascending tuple."""
    if not isinstance(periods, tuple) or not periods:
        raise ValueError("an aggregation needs at least one explicit period")
    parsed = tuple(_parse_period(key) for key in periods)
    for previous, current in itertools.pairwise(parsed):
        if current != previous.next_month:
            raise ValueError(
                "aggregation periods must be contiguous and ascending: "
                f"{previous.key!r} is followed by {current.key!r}"
            )
    if len(parsed) > _MAX_WINDOW:
        raise ValueError(f"a window may span at most {_MAX_WINDOW} months, got {len(parsed)}")
    return tuple(item.key for item in parsed)


def _metric_line(statement: PnlStatement, metric: str) -> PnlLine | None:
    """Resolve a metric to a P&L line, or ``None`` for a section total.

    ``revenue``, ``cogs`` and ``opex`` are sums of leaf lines, so they have no
    single line.  ``gross_profit`` and ``operating_result`` are the kernel's
    derived lines.  Any other token must be a declared *leaf* account code; a
    derived account code is refused because it is already represented by its
    canonical metric.
    """
    if metric in _SECTION_METRICS:
        return None
    if metric == "gross_profit":
        return statement.gross_profit()
    if metric == "operating_result":
        return statement.operating_result()
    line = statement.line(metric)
    if line is None or line.kind is not LineKind.LEAF:
        raise UnknownAccountError(
            f"metric {metric!r} is not a declared P&L leaf account in period "
            f"{statement.period_id}; supported metrics are 'revenue', 'cogs', "
            "'gross_profit', 'opex', 'operating_result' and declared leaf account codes"
        )
    return line


def _value(statement: PnlStatement, metric: str, side: str, snapshot: Snapshot) -> Money | None:
    """Return one side's exact value of the selected metric, or ``None``."""
    selected = "actual" if side == "actual" else "budget"
    if metric == "revenue":
        return revenue_total(snapshot, statement, selected)
    if metric == "cogs":
        return cost_of_goods_total(snapshot, statement, selected)
    if metric == "opex":
        return operating_expenses_total(snapshot, statement, selected)
    line = _metric_line(statement, metric)
    assert line is not None
    return line.actual if side == "actual" else line.budget


def _labels(
    snapshot: Snapshot, actual_label: str | None, comparison_label: str | None
) -> tuple[str, str]:
    """Resolve explicit dataset labels and validate their kinds are distinct."""
    actual = snapshot.basis(actual_label or snapshot.actual_label)
    comparison = snapshot.basis(comparison_label or snapshot.comparison_basis)
    if actual.label == comparison.label:
        raise ValueError(
            f"actual and comparison datasets resolve to the same label {actual.label!r}; "
            "a comparison needs two distinct datasets"
        )
    if actual.kind == "actual" and comparison.kind == "actual":
        raise ValueError("an actual-vs-actual window requires an explicit comparison intent")
    return actual.label, comparison.label


def _view(snapshot: Snapshot, actual_label: str, comparison_label: str) -> Snapshot:
    """Return the same snapshot with an explicit actual/comparison selection.

    ``pnl_lines`` already resolves the snapshot's labels; overriding them here
    reuses the single authoritative statement path instead of recomputing
    articulation in this module.  No stored value or digest changes.
    """
    return replace(snapshot, actual_label=actual_label, comparison_basis=comparison_label)


def _line_identity(metric: str, account_code: str | None, start: str, end: str) -> str:
    """Return the window metric identity of one aggregated metric."""
    name = account_code if account_code is not None else metric
    return f"aggregate:pnl:{name}:{start}..{end}"


def _combine(
    snapshot: Snapshot,
    metric: str,
    periods: tuple[str, ...],
    actual_label: str,
    comparison_label: str,
) -> AggregateMetric:
    """Aggregate one metric over a validated window."""
    view = _view(snapshot, actual_label, comparison_label)
    actual_parts: list[Money | None] = []
    comparison_parts: list[Money | None] = []
    rows: set[str] = set()
    batches: set[str] = set()
    sha256s: set[str] = set()
    sign_rule = _PROFIT_TYPE
    account_code: str | None = None
    account_name = "Revenue"
    account_type = AccountType.REVENUE.value
    section = _SECTION_METRICS.get(metric)
    if section is not None:
        account_name, account_type_enum, sign_rule = section
        account_type = account_type_enum.value

    for key in periods:
        statement = pnl_lines(view, key)
        actual_parts.append(_value(statement, metric, "actual", view))
        comparison_parts.append(_value(statement, metric, "comparison", view))
        line = _metric_line(statement, metric)
        if line is not None:
            account_code = line.account_code
            account_name = line.account_name
            account_type = line.account_type
            sign_rule = SignRule(line.sign_rule)
            rows.update(line.lineage_row_ids)
            batches.update(line.lineage_batch_ids)
            sha256s.update(line.lineage_source_sha256s)
        else:
            for candidate in statement.lines:
                if (
                    candidate.kind is LineKind.LEAF
                    and candidate.account_type == AccountType.REVENUE.value
                ):
                    rows.update(candidate.lineage_row_ids)
                    batches.update(candidate.lineage_batch_ids)
                    sha256s.update(candidate.lineage_source_sha256s)

    actual_missing = tuple(
        key for key, value in zip(periods, actual_parts, strict=True) if value is None
    )
    comparison_missing = tuple(
        key for key, value in zip(periods, comparison_parts, strict=True) if value is None
    )
    actual_present = tuple(
        key for key, value in zip(periods, actual_parts, strict=True) if value is not None
    )
    comparison_present = tuple(
        key for key, value in zip(periods, comparison_parts, strict=True) if value is not None
    )

    actual_total: Money | None = None
    comparison_total: Money | None = None
    if not actual_missing:
        actual_total = Money(
            sum((value.amount for value in actual_parts if value is not None), decimal.Decimal(0)),
            snapshot.currency,
        )
    if not comparison_missing:
        comparison_total = Money(
            sum(
                (value.amount for value in comparison_parts if value is not None),
                decimal.Decimal(0),
            ),
            snapshot.currency,
        )

    if not actual_missing and not comparison_missing:
        status = AggregateStatus.COMPLETE
    elif actual_present or comparison_present:
        status = AggregateStatus.PARTIAL
    else:
        status = AggregateStatus.MISSING

    identity = _line_identity(metric, account_code, periods[0], periods[-1])
    if status is AggregateStatus.COMPLETE:
        missing_reason = None
    elif status is AggregateStatus.MISSING:
        missing_reason = "no_periods_available"
    else:
        missing_reason = "incomplete_window"

    aggregate = aggregate_variance(
        metric_identity=f"{identity}:{actual_label}_vs_{comparison_label}",
        period_id=f"{periods[0]}..{periods[-1]}",
        currency=snapshot.currency.code,
        actual=actual_total,
        budget=comparison_total,
        sign_rule=sign_rule,
        comparison_basis=f"{actual_label}_vs_{comparison_label}",
    )
    # ``aggregate_variance`` is the single arithmetic path for the variance
    # and its ratio; its missing reason already names the missing side.
    return AggregateMetric(
        metric=metric,
        metric_identity=aggregate.metric_identity,
        account_code=account_code,
        account_name=account_name,
        account_type=account_type,
        sign_rule=sign_rule.value,
        window_start=periods[0],
        window_end=periods[-1],
        periods=periods,
        currency=snapshot.currency.code,
        actual_label=actual_label,
        comparison_label=comparison_label,
        comparison_basis=aggregate.comparison_basis,
        status=status,
        actual=aggregate.actual,
        comparison=aggregate.budget,
        variance=aggregate.variance,
        variance_pct=aggregate.variance_pct,
        variance_pct_presented=aggregate.variance_pct_presented,
        favourability=aggregate.favourability.value if aggregate.favourability else None,
        zero_budget=aggregate.zero_budget,
        missing_reason=missing_reason,
        missing_actual_periods=actual_missing,
        missing_comparison_periods=comparison_missing,
        actual_periods_present=actual_present,
        comparison_periods_present=comparison_present,
        lineage_row_ids=tuple(sorted(rows)),
        lineage_batch_ids=tuple(sorted(batches)),
        lineage_source_sha256s=tuple(sorted(sha256s)),
        model_version=snapshot.model_version,
    )


def aggregate_metric(
    snapshot: Snapshot,
    *,
    metric: str,
    periods: tuple[str, ...],
    actual_label: str | None = None,
    comparison_label: str | None = None,
) -> AggregateMetric:
    """Aggregate one P&L metric over an explicit window, exactly.

    Args:
        snapshot: the kernel snapshot.
        metric: an account code, ``"revenue"``, ``"gross_profit"`` or
            ``"operating_result"``.
        periods: the explicit contiguous window, ascending.
        actual_label: the dataset read as the actual side (default: the
            snapshot's actual label).
        comparison_label: the dataset read as the comparison side (default:
            the snapshot's comparison basis).
    """
    if not isinstance(metric, str) or not metric:
        raise ValueError("metric must be a non-empty string")
    validated = _validate_periods(periods)
    actual_label, comparison_label = _labels(snapshot, actual_label, comparison_label)
    return _combine(snapshot, metric, validated, actual_label, comparison_label)


def _margin_value(
    statement: PnlStatement, side: str, snapshot: Snapshot, kind: str
) -> tuple[Money | None, Money | None]:
    """Return ``(numerator, denominator)`` of one window margin on one side."""
    if kind == "gross_margin":
        line = statement.gross_profit()
    elif kind == "operating_margin":
        line = statement.operating_result()
    else:
        raise ValueError(f"unsupported margin {kind!r}")
    numerator = line.actual if side == "actual" else line.budget
    denominator = revenue_total(snapshot, statement, "actual" if side == "actual" else "budget")
    return numerator, denominator


def aggregate_margin(
    snapshot: Snapshot,
    *,
    kind: str,
    periods: tuple[str, ...],
    actual_label: str | None = None,
    comparison_label: str | None = None,
) -> AggregateMargin:
    """Compute a window margin from summed numerator and denominator.

    The ratio is defined only when both sides are complete and the revenue
    denominator is strictly positive on that side (the same owner assumption as
    the monthly margin).  A partial window publishes no ratio.
    """
    if kind not in ("gross_margin", "operating_margin"):
        raise ValueError(f"unsupported margin {kind!r}")
    validated = _validate_periods(periods)
    actual_label, comparison_label = _labels(snapshot, actual_label, comparison_label)
    view = _view(snapshot, actual_label, comparison_label)

    numerator_actual = decimal.Decimal(0)
    numerator_comparison = decimal.Decimal(0)
    denominator_actual = decimal.Decimal(0)
    denominator_comparison = decimal.Decimal(0)
    actual_missing: list[str] = []
    comparison_missing: list[str] = []
    rows: set[str] = set()
    batches: set[str] = set()
    sha256s: set[str] = set()
    any_actual = False
    any_comparison = False

    for key in validated:
        statement = pnl_lines(view, key)
        num_a, den_a = _margin_value(statement, "actual", view, kind)
        num_c, den_c = _margin_value(statement, "comparison", view, kind)
        if num_a is None or den_a is None:
            actual_missing.append(key)
        else:
            any_actual = True
            numerator_actual += num_a.amount
            denominator_actual += den_a.amount
        if num_c is None or den_c is None:
            comparison_missing.append(key)
        else:
            any_comparison = True
            numerator_comparison += num_c.amount
            denominator_comparison += den_c.amount
        for line in statement.lines:
            if line.kind is LineKind.LEAF and line.account_type in (
                AccountType.REVENUE.value,
                AccountType.COGS.value,
                AccountType.OPEX.value,
            ):
                rows.update(line.lineage_row_ids)
                batches.update(line.lineage_batch_ids)
                sha256s.update(line.lineage_source_sha256s)

    actual_ratio: decimal.Decimal | None = None
    comparison_ratio: decimal.Decimal | None = None
    missing_reason: str | None = None
    if actual_missing and comparison_missing:
        status = (
            AggregateStatus.MISSING
            if not (any_actual or any_comparison)
            else AggregateStatus.PARTIAL
        )
        missing_reason = "incomplete_window"
    elif actual_missing:
        status = AggregateStatus.PARTIAL
        missing_reason = "missing_actual_periods"
    elif comparison_missing:
        status = AggregateStatus.PARTIAL
        missing_reason = f"missing_{comparison_label}"
    else:
        status = AggregateStatus.COMPLETE
        if denominator_actual <= 0:
            missing_reason = "zero_revenue" if denominator_actual == 0 else "negative_revenue"
        else:
            with decimal.localcontext(RATIO_CONTEXT):
                actual_ratio = numerator_actual / denominator_actual
        if denominator_comparison <= 0:
            if missing_reason is None:
                missing_reason = (
                    "zero_revenue" if denominator_comparison == 0 else "negative_revenue"
                )
        else:
            with decimal.localcontext(RATIO_CONTEXT):
                comparison_ratio = numerator_comparison / denominator_comparison

    difference: decimal.Decimal | None = None
    difference_presented: decimal.Decimal | None = None
    favourability: str | None = None
    if actual_ratio is not None and comparison_ratio is not None:
        difference = actual_ratio - comparison_ratio
        difference_presented = presented_percentage(difference)
        favourability = classify_variance(difference, SignRule.PROFIT_TYPE).value

    currency = snapshot.currency
    return AggregateMargin(
        kind=kind,
        metric_identity=(
            f"aggregate:margin:{kind}:{validated[0]}..{validated[-1]}:"
            f"{actual_label}_vs_{comparison_label}"
        ),
        window_start=validated[0],
        window_end=validated[-1],
        periods=validated,
        currency=currency.code,
        actual_label=actual_label,
        comparison_label=comparison_label,
        status=status,
        actual_ratio=actual_ratio,
        comparison_ratio=comparison_ratio,
        difference=difference,
        difference_presented=difference_presented,
        favourability=favourability,
        missing_actual_periods=tuple(actual_missing),
        missing_comparison_periods=tuple(comparison_missing),
        missing_reason=missing_reason,
        numerator_actual=Money(numerator_actual, currency) if not actual_missing else None,
        numerator_comparison=(
            Money(numerator_comparison, currency) if not comparison_missing else None
        ),
        denominator_actual=Money(denominator_actual, currency) if not actual_missing else None,
        denominator_comparison=(
            Money(denominator_comparison, currency) if not comparison_missing else None
        ),
        lineage_row_ids=tuple(sorted(rows)),
        lineage_batch_ids=tuple(sorted(batches)),
        lineage_source_sha256s=tuple(sorted(sha256s)),
        model_version=snapshot.model_version,
    )
