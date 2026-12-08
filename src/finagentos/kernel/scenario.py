"""Explicit side-by-side comparison of two model datasets (B14, v0.3; FR-20).

A scenario comparison asks "what does dataset A say against dataset B across
these periods?"  Both datasets are named explicitly — the kernel never treats
"the other one" as an implicit baseline.  The arithmetic is the same
``variance = left - right`` path as budget-vs-actual, reused rather than
reimplemented.

Every comparison line records its own dataset labels and period, so a claim
about one scenario/period cannot verify against another.  Missing values are
unavailable, never zero.  The module publishes no business meaning: a
difference is an accounting difference between two labelled datasets, not a
causal or predictive statement.
"""

from __future__ import annotations

import decimal
import itertools
from dataclasses import dataclass, replace
from enum import StrEnum

from finagentos.domain.money import Money
from finagentos.domain.periods import Period
from finagentos.kernel.pnl import LineKind
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import VarianceLine, variance_lines

__all__ = ["ScenarioComparison", "ScenarioLine", "ScenarioStatus", "compare_datasets"]


class ScenarioStatus(StrEnum):
    """Whether a scenario comparison window is complete."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class ScenarioLine:
    """One account's exact left-minus-right difference in one period."""

    cell_key: str
    metric_identity: str
    period_id: str
    account_code: str | None
    account_name: str
    account_type: str
    kind: str
    left: Money | None
    right: Money | None
    difference: Money | None
    difference_pct: str | None
    missing_reason: str | None
    lineage_row_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScenarioComparison:
    """Two datasets compared across an explicit period window."""

    left_label: str
    right_label: str
    left_kind: str
    right_kind: str
    currency: str
    periods: tuple[str, ...]
    status: ScenarioStatus
    lines: tuple[ScenarioLine, ...]
    total_left: Money | None
    total_right: Money | None
    total_difference: Money | None
    total_metric: str
    missing_periods: tuple[str, ...]
    formula: str
    model_version: str


def _status(complete: int, total: int) -> ScenarioStatus:
    """Classify a window by how many periods are complete."""
    if complete == total:
        return ScenarioStatus.COMPLETE
    if complete == 0:
        return ScenarioStatus.MISSING
    return ScenarioStatus.PARTIAL


def compare_datasets(
    snapshot: Snapshot,
    *,
    left_label: str,
    right_label: str,
    periods: tuple[str, ...],
) -> ScenarioComparison:
    """Compare two explicit datasets exactly, line by line and period by period.

    The comparison is computed through the existing statement path by binding
    the snapshot view to the two labels; no second articulation formula exists.

    Args:
        snapshot: the kernel snapshot.
        left_label: the dataset read as the left side.
        right_label: the dataset read as the right side.
        periods: the explicit contiguous window, ascending.

    Raises:
        ValueError: the labels are equal, a period is invalid, or the window is
            not contiguous and ascending.
    """
    left = snapshot.basis(left_label)
    right = snapshot.basis(right_label)
    if left.label == right.label:
        raise ValueError("a scenario comparison needs two distinct datasets")
    if not periods:
        raise ValueError("a scenario comparison needs at least one period")
    parsed = tuple(Period.from_key(key) for key in periods)
    for previous, current in itertools.pairwise(parsed):
        if current != previous.next_month:
            raise ValueError(
                "comparison periods must be contiguous and ascending: "
                f"{previous.key!r} is followed by {current.key!r}"
            )
    view = replace(snapshot, actual_label=left.label, comparison_basis=right.label)
    lines: list[ScenarioLine] = []
    complete_periods = 0
    missing: list[str] = []
    total_left = decimal.Decimal(0)
    total_right = decimal.Decimal(0)
    totals_available = True
    for key in periods:
        period_lines = variance_lines(view, key)
        complete = 0
        for line in period_lines:
            if line.actual is not None and line.budget is not None:
                complete += 1
        if complete:
            complete_periods += 1
        else:
            missing.append(key)
        for line in period_lines:
            lines.append(_line(line, left.label, right.label))
        operating = next(
            (line for line in period_lines if line.kind is LineKind.OPERATING_RESULT), None
        )
        if operating is None or operating.actual is None or operating.budget is None:
            totals_available = False
        else:
            total_left += operating.actual.amount
            total_right += operating.budget.amount
    currency = snapshot.currency
    return ScenarioComparison(
        left_label=left.label,
        right_label=right.label,
        left_kind=left.kind,
        right_kind=right.kind,
        currency=currency.code,
        periods=periods,
        status=_status(complete_periods, len(periods)),
        lines=tuple(lines),
        total_left=Money(total_left, currency) if totals_available else None,
        total_right=Money(total_right, currency) if totals_available else None,
        total_difference=Money(total_left - total_right, currency) if totals_available else None,
        total_metric="operating_result",
        missing_periods=tuple(missing),
        formula="difference = left - right",
        model_version=snapshot.model_version,
    )


def _line(line: VarianceLine, left_label: str, right_label: str) -> ScenarioLine:
    """Convert one authoritative variance line into a scenario line."""
    account = line.account_code if line.account_code is not None else "operating_result"
    return ScenarioLine(
        cell_key=f"{line.period_id}:scenario:{left_label}_vs_{right_label}:{account}",
        metric_identity=(f"scenario:{line.period_id}:{left_label}_vs_{right_label}:{account}"),
        period_id=line.period_id,
        account_code=line.account_code,
        account_name=line.account_name,
        account_type=line.account_type,
        kind=line.kind.value if isinstance(line.kind, LineKind) else str(line.kind),
        left=line.actual,
        right=line.budget,
        difference=line.variance,
        difference_pct=(
            str(line.variance_pct_presented) if line.variance_pct_presented is not None else None
        ),
        missing_reason=line.missing_reason,
        lineage_row_ids=line.lineage_row_ids,
    )
