"""Authenticated advanced (reporting-window) fact cells and recomputation.

B14 computes multi-period aggregates, margins, mix, scenarios and forecasts,
but those results were *not* part of the FactPack vocabulary: an AI claim about
a year-to-date result could not be verified.  This module closes that gap for
the highest-priority families:

* multi-period monetary amounts (actual and comparison),
* multi-period budget variances (absolute and percentage),
* multi-period margins (actual, comparison and difference).

Every cell is derived from the authenticated kernel snapshot by the same
``aggregate_metric`` / ``aggregate_margin`` functions the API uses — the caller
supplies a period and a window type, never a value.  The window token
(``YYYY-MM..YYYY-MM``) is part of both the cell key and the metric identity, so
a monthly cell and a year-to-date cell can never share an identity, and a
claim about one window cannot verify as another.

A metric family whose comparison basis cannot be expressed in the documented
claim vocabulary is refused with :class:`FactPackError` instead of being
silently omitted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.periods import FiscalCalendar
from finagentos.domain.serialization import canonical_json, sha256_hexdigest
from finagentos.domain.variance import Favourability
from finagentos.domain.windows import ReportWindow, WindowType, window_for
from finagentos.kernel.aggregate import (
    AggregateMargin,
    AggregateMetric,
    AggregateStatus,
    aggregate_margin,
    aggregate_metric,
)
from finagentos.kernel.digest import state_digest as kernel_state_digest
from finagentos.kernel.pnl import pnl_lines
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import variance_lines
from finagentos.verify.claims import ComparisonBasis, Direction, Unit, UnitKind
from finagentos.verify.errors import FactPackError
from finagentos.verify.fact_pack import FactCell, FactPack, FactPackProvenance
from finagentos.verify.fact_pack_builder import _cell_from_record, _pnl_cells, _variance_cells

__all__ = [
    "ADVANCED_METRICS",
    "ADVANCED_WINDOW_TYPES",
    "MARGIN_KINDS",
    "MONTHLY_MARGIN_KINDS",
    "MONTHLY_METRICS",
    "UnsupportedWindowError",
    "advanced_cells",
    "advanced_fact_pack",
    "advanced_identity",
    "fact_pack_from_snapshot_with_advanced",
    "monthly_identity",
    "monthly_margin_identity",
    "monthly_metric_cells",
    "recompute_margin_window",
    "recompute_metric_window",
    "window_result_digest",
    "window_summary_payload",
]


class UnsupportedWindowError(ValueError):
    """The authenticated fact pack cannot verify the requested window."""


#: Monetary metrics exposed as advanced, verifiable window facts.
ADVANCED_METRICS: tuple[str, ...] = (
    "revenue",
    "cogs",
    "gross_profit",
    "opex",
    "operating_result",
)
#: Margin families exposed as advanced, verifiable window facts.
MARGIN_KINDS: tuple[str, ...] = ("gross_margin", "operating_margin")
#: Canonical metrics exposed as a *single-month* aggregate fact.  These are
#: the compact identities ``get_financial_metric`` returns; they are separate
#: from the P&L line identities so a total can never be mistaken for one leaf.
MONTHLY_METRICS: tuple[str, ...] = (
    "revenue",
    "cogs",
    "gross_profit",
    "opex",
    "operating_result",
)
#: Single-month margin families.
MONTHLY_MARGIN_KINDS: tuple[str, ...] = ("gross_margin", "operating_margin")
#: Window types exposed.  ``month`` is deliberately excluded: the monthly
#: cells already exist and would duplicate an authenticated identity.
ADVANCED_WINDOW_TYPES: tuple[WindowType, ...] = (
    WindowType.YTD,
    WindowType.QTD,
    WindowType.ROLLING_3,
    WindowType.ROLLING_6,
    WindowType.ROLLING_12,
)

_DIRECTION_BY_LABEL: dict[str, Direction] = {
    Favourability.FAVOURABLE.value: Direction.FAVOURABLE,
    Favourability.UNFAVOURABLE.value: Direction.UNFAVOURABLE,
    Favourability.NEUTRAL.value: Direction.NEUTRAL,
}


def _basis(token: str, label: str) -> ComparisonBasis:
    """Return the documented claim basis of an aggregate comparison."""
    try:
        return ComparisonBasis.from_wire(token)
    except ValueError as error:
        raise FactPackError(
            f"advanced result {label!r} compares on {token!r}, which is not a "
            "documented claim comparison basis; the metric is not exposed as a "
            "verifiable window fact"
        ) from error


def _direction(favourability: str | None) -> Direction:
    """Return the claim direction of a kernel favourability label."""
    if favourability is None:
        return Direction.NA
    return _DIRECTION_BY_LABEL[favourability]


def _reason(status: AggregateStatus, missing_reason: str | None) -> str | None:
    """Return the value reason of an unavailable aggregate side."""
    if status is AggregateStatus.COMPLETE:
        return None
    return missing_reason or "incomplete_window"


def advanced_identity(result: AggregateMetric | AggregateMargin, window: ReportWindow) -> str:
    """Return the window metric identity of one advanced result."""
    if isinstance(result, AggregateMetric):
        name = result.account_code if result.account_code is not None else result.metric
        return (
            f"aggregate:pnl:{window.kind.value}:{name}:{window.token}:"
            f"{result.actual_label}_vs_{result.comparison_label}"
        )
    return (
        f"aggregate:margin:{window.kind.value}:{result.kind}:{window.token}:"
        f"{result.actual_label}_vs_{result.comparison_label}"
    )


def _amount_cells(
    result: AggregateMetric,
    window: ReportWindow,
    *,
    snapshot_id: str,
    identity: str | None = None,
) -> tuple[FactCell, ...]:
    """Return the authenticated cells of one aggregated monetary metric."""
    identity = identity or advanced_identity(result, window)
    basis = _basis(result.comparison_basis, identity)
    evidence = result.lineage_row_ids
    batches = result.lineage_batch_ids
    shas = result.lineage_source_sha256s

    def cell(
        suffix: str,
        value: Decimal | None,
        *,
        unit: Unit,
        direction: Direction,
        dataset_id: str,
        basis_value: ComparisonBasis,
        reason: str | None,
    ) -> FactCell:
        return FactCell(
            snapshot_id=snapshot_id,
            cell_key=f"{identity}:{suffix}",
            metric_identity=f"{identity}:{suffix}",
            account_id=result.account_code,
            period=window.token,
            currency=result.currency,
            unit=unit,
            comparison_basis=basis_value,
            direction=direction,
            value=value,
            dataset_id=dataset_id,
            value_reason=reason,
            evidence_row_ids=evidence,
            lineage_batch_ids=batches,
            lineage_source_sha256s=shas,
        )

    actual_reason = (
        None if result.actual is not None else (result.missing_reason or "incomplete_window")
    )
    comparison_reason = (
        None if result.comparison is not None else (result.missing_reason or "incomplete_window")
    )
    variance_reason = (
        None if result.variance is not None else (result.missing_reason or "incomplete_window")
    )
    return (
        cell(
            "actual",
            None if result.actual is None else result.actual.amount,
            unit=Unit(UnitKind.CURRENCY, 0),
            direction=Direction.NA,
            dataset_id=result.actual_label,
            basis_value=ComparisonBasis.NONE,
            reason=actual_reason,
        ),
        cell(
            "comparison",
            None if result.comparison is None else result.comparison.amount,
            unit=Unit(UnitKind.CURRENCY, 0),
            direction=Direction.NA,
            dataset_id=result.comparison_label,
            basis_value=ComparisonBasis.NONE,
            reason=comparison_reason,
        ),
        cell(
            "variance",
            None if result.variance is None else result.variance.amount,
            unit=Unit(UnitKind.CURRENCY, 0),
            direction=_direction(result.favourability),
            dataset_id=result.comparison_basis,
            basis_value=basis,
            reason=variance_reason,
        ),
        cell(
            "variance_pct",
            result.variance_pct,
            unit=Unit(UnitKind.PERCENT, 0),
            direction=_direction(result.favourability),
            dataset_id=result.comparison_basis,
            basis_value=basis,
            reason=("zero_budget" if result.zero_budget else (variance_reason or "missing_value"))
            if result.variance_pct is None
            else None,
        ),
    )


def _margin_cells(
    result: AggregateMargin,
    window: ReportWindow,
    *,
    snapshot_id: str,
    identity: str | None = None,
    difference_direction: Direction | None = None,
) -> tuple[FactCell, ...]:
    """Return the authenticated cells of one aggregated margin."""
    identity = identity or advanced_identity(result, window)
    basis = _basis(f"{result.actual_label}_vs_{result.comparison_label}", identity)
    reason = _reason(result.status, result.missing_reason)

    def cell(
        suffix: str,
        value: Decimal | None,
        *,
        dataset_id: str,
        basis_value: ComparisonBasis,
        cell_reason: str | None,
        direction: Direction = Direction.NA,
    ) -> FactCell:
        return FactCell(
            snapshot_id=snapshot_id,
            cell_key=f"{identity}:{suffix}",
            metric_identity=f"{identity}:{suffix}",
            account_id=None,
            period=window.token,
            currency=result.currency,
            unit=Unit(UnitKind.RATIO, 0),
            comparison_basis=basis_value,
            direction=direction,
            value=value,
            dataset_id=dataset_id,
            value_reason=cell_reason,
            evidence_row_ids=result.lineage_row_ids,
            lineage_batch_ids=result.lineage_batch_ids,
            lineage_source_sha256s=result.lineage_source_sha256s,
        )

    return (
        cell(
            "actual",
            result.actual_ratio,
            dataset_id=result.actual_label,
            basis_value=ComparisonBasis.NONE,
            cell_reason=None if result.actual_ratio is not None else reason,
        ),
        cell(
            "comparison",
            result.comparison_ratio,
            dataset_id=result.comparison_label,
            basis_value=ComparisonBasis.NONE,
            cell_reason=None if result.comparison_ratio is not None else reason,
        ),
        cell(
            "difference",
            result.difference,
            dataset_id=f"{result.actual_label}_vs_{result.comparison_label}",
            basis_value=basis,
            cell_reason=None if result.difference is not None else reason,
            direction=difference_direction or Direction.NA,
        ),
    )


def monthly_identity(
    metric: str, period: str, *, actual_label: str = "actual", comparison_label: str = "budget"
) -> str:
    """Return the canonical single-month aggregate identity of one metric.

    The identity includes the literal ``month`` window kind, the canonical
    metric name, the single ``YYYY-MM`` period and both dataset labels.  It can
    therefore never collide with a P&L leaf identity, a YTD/rolling identity or
    a differently-based comparison.
    """
    return f"aggregate:pnl:month:{metric}:{period}:{actual_label}_vs_{comparison_label}"


def monthly_margin_identity(
    kind: str, period: str, *, actual_label: str = "actual", comparison_label: str = "budget"
) -> str:
    """Return the canonical single-month aggregate identity of one margin."""
    return f"aggregate:margin:month:{kind}:{period}:{actual_label}_vs_{comparison_label}"


def monthly_metric_cells(
    snapshot: Snapshot,
    *,
    periods: Sequence[str],
    snapshot_id: str,
    metrics: Sequence[str] = MONTHLY_METRICS,
    margin_kinds: Sequence[str] = MONTHLY_MARGIN_KINDS,
    actual_label: str | None = None,
    comparison_label: str | None = None,
) -> tuple[FactCell, ...]:
    """Build the authenticated single-month aggregate cells for each period.

    Every cell is recomputed from the already-verified kernel snapshot with
    ``aggregate_metric``/``aggregate_margin``; the caller names periods, never
    a value.  The cells exist so an aggregate claim ("total revenue was ...")
    can cite an exact identity instead of a leaf account or an unverified sum.
    """
    actual = actual_label or snapshot.actual_label
    comparison = comparison_label or snapshot.comparison_basis
    cells: list[FactCell] = []
    for period in periods:
        window = ReportWindow(WindowType.MONTH, (period,))
        for metric in metrics:
            result = aggregate_metric(
                snapshot,
                metric=metric,
                periods=(period,),
                actual_label=actual,
                comparison_label=comparison,
            )
            cells.extend(
                _amount_cells(
                    result,
                    window,
                    snapshot_id=snapshot_id,
                    identity=monthly_identity(
                        metric, period, actual_label=actual, comparison_label=comparison
                    ),
                )
            )
        for margin_kind in margin_kinds:
            margin = aggregate_margin(
                snapshot,
                kind=margin_kind,
                periods=(period,),
                actual_label=actual,
                comparison_label=comparison,
            )
            cells.extend(
                _margin_cells(
                    margin,
                    window,
                    snapshot_id=snapshot_id,
                    identity=monthly_margin_identity(
                        margin_kind, period, actual_label=actual, comparison_label=comparison
                    ),
                    difference_direction=_direction(margin.favourability),
                )
            )
    return tuple(cells)


def advanced_cells(
    snapshot: Snapshot,
    *,
    period: str,
    snapshot_id: str,
    window_types: Sequence[WindowType] = ADVANCED_WINDOW_TYPES,
    metrics: Sequence[str] = ADVANCED_METRICS,
    margin_kinds: Sequence[str] = MARGIN_KINDS,
    actual_label: str | None = None,
    comparison_label: str | None = None,
    calendar: FiscalCalendar | None = None,
) -> tuple[FactCell, ...]:
    """Build the advanced fact cells of one anchor period, deterministically.

    Args:
        snapshot: the authenticated kernel snapshot.
        period: the last period of every window (``YYYY-MM``).
        snapshot_id: the snapshot the cells belong to.
        window_types: the window families to materialise.
        metrics: monetary metrics to materialise.
        margin_kinds: margin families to materialise.
        actual_label: explicit actual dataset label (default: snapshot).
        comparison_label: explicit comparison dataset label (default:
            snapshot comparison basis).

    Raises:
        FactPackError: a window or metric is unsupported, or its comparison
            basis is outside the documented claim vocabulary.
    """
    calendar = calendar or FiscalCalendar(1)
    cells: list[FactCell] = []
    for kind in window_types:
        window = window_for(period, kind, calendar=calendar)
        for metric in metrics:
            result = aggregate_metric(
                snapshot,
                metric=metric,
                periods=window.periods,
                actual_label=actual_label,
                comparison_label=comparison_label,
            )
            cells.extend(_amount_cells(result, window, snapshot_id=snapshot_id))
        for margin_kind in margin_kinds:
            margin = aggregate_margin(
                snapshot,
                kind=margin_kind,
                periods=window.periods,
                actual_label=actual_label,
                comparison_label=comparison_label,
            )
            cells.extend(_margin_cells(margin, window, snapshot_id=snapshot_id))
    return tuple(cells)


def window_summary_payload(
    snapshot: Snapshot,
    *,
    period: str,
    metric: str,
    window: str,
    fact_pack: FactPack,
    calendar: FiscalCalendar | None = None,
) -> dict[str, object]:
    """Return a bounded, authenticated window summary payload.

    The exact cells a claim would cite must exist in ``fact_pack``; otherwise
    :class:`UnsupportedWindowError` is raised and no value is returned.
    """
    report_window = window_for(period, window, calendar=calendar)
    if metric in MARGIN_KINDS:
        margin = aggregate_margin(snapshot, kind=metric, periods=report_window.periods)
        identity = advanced_identity(margin, report_window)
        _require_cell(fact_pack, f"{identity}:actual")
        _require_cell(fact_pack, f"{identity}:difference")
        return {
            "kind": "margin",
            "metric": metric,
            "window": report_window.kind.value,
            "window_token": report_window.token,
            "periods": list(report_window.periods),
            "metric_identity": identity,
            "status": margin.status.value,
            "complete": margin.status is AggregateStatus.COMPLETE,
            "currency": margin.currency,
            "actual": _string(margin.actual_ratio),
            "comparison": _string(margin.comparison_ratio),
            "difference": _string(margin.difference),
            "missing_reason": margin.missing_reason,
            "missing_actual_periods": list(margin.missing_actual_periods),
            "missing_comparison_periods": list(margin.missing_comparison_periods),
            "evidence_row_ids": list(margin.lineage_row_ids),
            "cell_keys": {
                "actual": f"{identity}:actual",
                "comparison": f"{identity}:comparison",
                "difference": f"{identity}:difference",
            },
            "note": (
                "Copied from the authenticated kernel window. A financial claim is "
                "verified only when it cites these cells and this identity."
            ),
        }
    if metric not in ADVANCED_METRICS:
        raise UnsupportedWindowError(f"unsupported window metric {metric!r}")
    result = aggregate_metric(snapshot, metric=metric, periods=report_window.periods)
    identity = advanced_identity(result, report_window)
    _require_cell(fact_pack, f"{identity}:actual")
    _require_cell(fact_pack, f"{identity}:variance")
    return {
        "kind": "amount",
        "metric": metric,
        "window": report_window.kind.value,
        "window_token": report_window.token,
        "periods": list(report_window.periods),
        "metric_identity": identity,
        "status": result.status.value,
        "complete": result.status is AggregateStatus.COMPLETE,
        "currency": result.currency,
        "actual": _money_string(result.actual),
        "comparison": _money_string(result.comparison),
        "variance": _money_string(result.variance),
        "variance_pct": _string(result.variance_pct),
        "favourability": result.favourability,
        "missing_reason": result.missing_reason,
        "missing_actual_periods": list(result.missing_actual_periods),
        "missing_comparison_periods": list(result.missing_comparison_periods),
        "evidence_row_ids": list(result.lineage_row_ids),
        "cell_keys": {
            "actual": f"{identity}:actual",
            "comparison": f"{identity}:comparison",
            "variance": f"{identity}:variance",
            "variance_pct": f"{identity}:variance_pct",
        },
        "note": (
            "Copied from the authenticated kernel window. A financial claim is "
            "verified only when it cites these cells and this identity."
        ),
    }


def _require_cell(fact_pack: FactPack, cell_key: str) -> None:
    """Refuse a window the authenticated pack cannot verify."""
    if fact_pack.cell(cell_key) is None:
        raise UnsupportedWindowError(
            "this reporting window is not part of the authenticated fact pack; no value is exposed"
        )


def _string(value: Decimal | None) -> str | None:
    """Return a canonical decimal string or ``None``."""
    return None if value is None else canonical_decimal(value)


def _money_string(value: object) -> str | None:
    """Return the canonical amount of a Money value or ``None``."""
    if value is None:
        return None
    amount = getattr(value, "amount", None)
    return None if amount is None else canonical_decimal(amount)


def advanced_fact_pack(
    snapshot: Snapshot,
    *,
    period: str,
    snapshot_id: str,
    window_types: Sequence[WindowType] = ADVANCED_WINDOW_TYPES,
    calendar: FiscalCalendar | None = None,
) -> FactPack:
    """Build a kernel-derived pack consisting only of advanced window cells."""
    cells = advanced_cells(
        snapshot,
        period=period,
        snapshot_id=snapshot_id,
        window_types=window_types,
        calendar=calendar,
    )
    return FactPack._trusted(
        provenance=FactPackProvenance.KERNEL_DERIVED,
        snapshot_id=snapshot_id,
        state_digest=kernel_state_digest(snapshot),
        model_version=snapshot.model_version,
        cells=cells,
    )


def _snapshot_periods(snapshot: Snapshot) -> tuple[str, ...]:
    """Return the sorted periods present in a kernel snapshot."""
    periods: set[str] = set()
    for dataset in snapshot.datasets:
        for row in dataset.rows:
            periods.add(row.period_id)
    return tuple(sorted(periods))


def fact_pack_from_snapshot_with_advanced(
    reader: WorkspaceReader,
    snapshot: Snapshot,
    snapshot_id: str,
    *,
    period: str | Sequence[str],
    window_types: Sequence[WindowType] = ADVANCED_WINDOW_TYPES,
    calendar: FiscalCalendar | None = None,
) -> FactPack:
    """Return the persisted monthly cells plus authenticated advanced cells.

    The stored cells are read through the same checks as
    :func:`fact_pack_from_snapshot`; the advanced cells are recomputed from the
    already-verified kernel snapshot.  Both sets belong to ``snapshot_id`` and
    the pack keeps the recorded storage digest, so its authenticity anchor is
    unchanged.  Callers name a snapshot and a period, never a value.
    """
    header = reader.snapshot(snapshot_id)
    if header is None:
        raise FactPackError(f"unknown snapshot {snapshot_id!r}")
    try:
        reader.verify_snapshot(snapshot_id)
    except DataError as error:
        raise FactPackError(f"snapshot {snapshot_id!r} failed authentication: {error}") from error
    cells: list[FactCell] = []
    id_to_code = reader.account_id_codes()
    for record in reader.cells(snapshot_id):
        cell = _cell_from_record(record, header, period=None, id_to_code=id_to_code)
        if cell is not None:
            cells.append(cell)
    if not cells:
        raise FactPackError(f"snapshot {snapshot_id!r} produced an empty fact pack")
    cells.extend(
        cell
        for anchor in ([period] if isinstance(period, str) else list(period))
        for cell in advanced_cells(
            snapshot,
            period=anchor,
            snapshot_id=snapshot_id,
            window_types=window_types,
            calendar=calendar,
        )
    )
    # Single-month aggregate cells are materialised for *every* period in the
    # snapshot, not only the anchor.  A bound session may legitimately ask
    # about another supported period, and the tool must be able to return an
    # identity the verifier can authenticate.
    existing_keys = {cell.cell_key for cell in cells}
    for cell in monthly_metric_cells(
        snapshot,
        periods=_snapshot_periods(snapshot),
        snapshot_id=snapshot_id,
    ):
        if cell.cell_key not in existing_keys:
            cells.append(cell)
            existing_keys.add(cell.cell_key)
    # P&L line cells are persisted for the reporting period only.  A
    # cross-period tool must cite the *other* period's line cell, so the same
    # kernel recomputation that produced the persisted cells is repeated here
    # for every other period.  Keys are identical in shape and are added only
    # when the stored snapshot does not already carry them.
    for other_period in _snapshot_periods(snapshot):
        statement = pnl_lines(snapshot, other_period)
        for line in statement.lines:
            for cell in _pnl_cells(line, snapshot, snapshot_id):
                if cell.cell_key not in existing_keys:
                    cells.append(cell)
                    existing_keys.add(cell.cell_key)
        for variance in variance_lines(snapshot, other_period, statement):
            for cell in _variance_cells(variance, snapshot_id):
                if cell.cell_key not in existing_keys:
                    cells.append(cell)
                    existing_keys.add(cell.cell_key)
    return FactPack._trusted(
        provenance=FactPackProvenance.SNAPSHOT_VERIFIED,
        snapshot_id=header.id,
        state_digest=header.state_digest,
        model_version=header.model_version,
        cells=cells,
    )


@dataclass(frozen=True, slots=True)
class RecomputedWindow:
    """An independently recomputed advanced window result and its digest."""

    identity: str
    window: ReportWindow
    status: AggregateStatus
    value: Decimal | None
    comparison_value: Decimal | None
    variation: Decimal | None
    ratio: Decimal | None
    currency: str
    model_version: str
    source_digest: str
    result_digest: str

    @property
    def complete(self) -> bool:
        """Return whether the window was complete."""
        return self.status is AggregateStatus.COMPLETE


def _digest(
    *,
    identity: str,
    window: ReportWindow,
    status: AggregateStatus,
    value: Decimal | None,
    comparison_value: Decimal | None,
    variation: Decimal | None,
    ratio: Decimal | None,
    currency: str,
    model_version: str,
    source_digest: str,
) -> str:
    """Return the canonical digest of one recomputed result."""
    return sha256_hexdigest(
        canonical_json(
            {
                "identity": identity,
                "window_type": window.kind.value,
                "window": window.token,
                "status": status.value,
                "value": None if value is None else canonical_decimal(value),
                "comparison": (
                    None if comparison_value is None else canonical_decimal(comparison_value)
                ),
                "variation": None if variation is None else canonical_decimal(variation),
                "ratio": None if ratio is None else canonical_decimal(ratio),
                "currency": currency,
                "model_version": model_version,
                "source_digest": source_digest,
            }
        ).encode("utf-8")
    )


def recompute_metric_window(
    snapshot: Snapshot,
    *,
    period: str,
    window_type: WindowType | str,
    metric: str,
    actual_label: str | None = None,
    comparison_label: str | None = None,
    calendar: FiscalCalendar | None = None,
) -> RecomputedWindow:
    """Recompute one aggregated monetary window from its source inputs."""
    window = window_for(period, window_type, calendar=calendar)
    result = aggregate_metric(
        snapshot,
        metric=metric,
        periods=window.periods,
        actual_label=actual_label,
        comparison_label=comparison_label,
    )
    identity = advanced_identity(result, window)
    source = kernel_state_digest(snapshot)
    value = None if result.actual is None else result.actual.amount
    comparison_value = None if result.comparison is None else result.comparison.amount
    variation = None if result.variance is None else result.variance.amount
    ratio = result.variance_pct
    return RecomputedWindow(
        identity=identity,
        window=window,
        status=result.status,
        value=value,
        comparison_value=comparison_value,
        variation=variation,
        ratio=ratio,
        currency=result.currency,
        model_version=result.model_version,
        source_digest=source,
        result_digest=_digest(
            identity=identity,
            window=window,
            status=result.status,
            value=value,
            comparison_value=comparison_value,
            variation=variation,
            ratio=ratio,
            currency=result.currency,
            model_version=result.model_version,
            source_digest=source,
        ),
    )


def recompute_margin_window(
    snapshot: Snapshot,
    *,
    period: str,
    window_type: WindowType | str,
    kind: str,
    actual_label: str | None = None,
    comparison_label: str | None = None,
    calendar: FiscalCalendar | None = None,
) -> RecomputedWindow:
    """Recompute one aggregated margin window from its source inputs."""
    window = window_for(period, window_type, calendar=calendar)
    result = aggregate_margin(
        snapshot,
        kind=kind,
        periods=window.periods,
        actual_label=actual_label,
        comparison_label=comparison_label,
    )
    identity = advanced_identity(result, window)
    source = kernel_state_digest(snapshot)
    return RecomputedWindow(
        identity=identity,
        window=window,
        status=result.status,
        value=result.actual_ratio,
        comparison_value=result.comparison_ratio,
        variation=result.difference,
        ratio=result.difference_presented,
        currency=result.currency,
        model_version=result.model_version,
        source_digest=source,
        result_digest=_digest(
            identity=identity,
            window=window,
            status=result.status,
            value=result.actual_ratio,
            comparison_value=result.comparison_ratio,
            variation=result.difference,
            ratio=result.difference_presented,
            currency=result.currency,
            model_version=result.model_version,
            source_digest=source,
        ),
    )


def window_result_digest(
    *,
    identity: str,
    window: ReportWindow,
    status: str,
    value: str | None,
    comparison: str | None,
    variation: str | None,
    ratio: str | None,
    currency: str,
    model_version: str,
    source_digest: str,
) -> str:
    """Return the canonical digest of a stored or recomputed window result.

    Values are canonical decimal strings (or ``None``); the digest is
    independent of JSON key order and of the storage layer.
    """
    return sha256_hexdigest(
        canonical_json(
            {
                "identity": identity,
                "window_type": window.kind.value,
                "window": window.token,
                "status": status,
                "value": value,
                "comparison": comparison,
                "variation": variation,
                "ratio": ratio,
                "currency": currency,
                "model_version": model_version,
                "source_digest": source_digest,
            }
        ).encode("utf-8")
    )
