"""Read-side service helpers shared by the API routes.

Everything here copies kernel output.  Money and ratios cross the wire as
canonical decimal strings; the module never computes a financial value except
the small exact aggregation the kernel exposes through ``revenue_total`` and
``revenue_variance``.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from finagentos.api.errors import ApiError, NotFoundError
from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord, SnapshotHeader
from finagentos.data.workspace import Workspace
from finagentos.domain.accounts import SignRule
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.money import Money
from finagentos.kernel.contributions import Contribution, ContributionRanking, contributions
from finagentos.kernel.decomposition import Decomposition, decompose
from finagentos.kernel.margins import MarginLine, margin_lines
from finagentos.kernel.pnl import (
    PnlLine,
    PnlStatement,
    pnl_lines,
    revenue_total,
)
from finagentos.kernel.snapshot import Snapshot, snapshot_from_reader
from finagentos.kernel.variance import (
    AggregateVariance,
    VarianceLine,
    aggregate_variance,
    variance_lines,
)
from finagentos.report.quality import data_quality_from_reader

__all__ = [
    "SnapshotView",
    "account_names",
    "claims_payload",
    "contribution_evidence_payload",
    "contributions_payload",
    "data_quality_payload",
    "decomposition_payload",
    "evidence_payload",
    "load_snapshot_view",
    "margins_payload",
    "overview_payload",
    "pnl_payload",
    "snapshot_metadata",
    "snapshot_periods",
    "variance_payload",
    "verification_counts",
    "workspace_summary",
]


@dataclass(frozen=True, slots=True)
class SnapshotView:
    """A verified snapshot plus its recorded dataset selection."""

    header: SnapshotHeader
    snapshot: Snapshot
    datasets: dict[str, str]


def _money(value: Money | None) -> str | None:
    """Return a canonical decimal string for Money, or ``None``."""
    return None if value is None else canonical_decimal(value.amount)


def _decimal(value: Decimal | None) -> str | None:
    """Return a canonical decimal string, or ``None``."""
    return None if value is None else canonical_decimal(value)


def _missing(value: str | None) -> str | None:
    """Return a missing-value reason, preserving ``None``."""
    return value


def _datasets_from_manifest(header: SnapshotHeader) -> dict[str, str]:
    """Read the recorded dataset selection from a snapshot manifest."""
    try:
        manifest = json.loads(header.manifest_json)
    except json.JSONDecodeError as error:
        raise ApiError(
            message="the snapshot manifest is malformed",
            code="E_SNAPSHOT_MANIFEST",
            status_code=500,
        ) from error
    recorded = manifest.get("input") if isinstance(manifest, dict) else None
    datasets = recorded.get("datasets") if isinstance(recorded, dict) else None
    if not isinstance(datasets, dict) or not datasets:
        raise ApiError(
            message="the snapshot does not record its selected datasets",
            code="E_SNAPSHOT_MANIFEST",
            status_code=409,
        )
    if not all(isinstance(key, str) and isinstance(value, str) for key, value in datasets.items()):
        raise ApiError(
            message="the snapshot dataset selection is malformed",
            code="E_SNAPSHOT_MANIFEST",
            status_code=500,
        )
    return {str(key): str(value) for key, value in datasets.items()}


def load_snapshot_view(reader: WorkspaceReader, snapshot_id: str) -> SnapshotView:
    """Open and independently verify one persisted snapshot."""
    header = reader.snapshot(snapshot_id)
    if header is None:
        raise NotFoundError(f"snapshot {snapshot_id!r} does not exist", code="E_UNKNOWN_SNAPSHOT")
    try:
        reader.verify_snapshot(snapshot_id)
    except DataError as error:
        raise ApiError(
            message=f"snapshot {snapshot_id!r} failed integrity verification: {error}",
            code="E_SNAPSHOT_INTEGRITY",
            status_code=409,
        ) from error
    datasets = _datasets_from_manifest(header)
    snapshot = snapshot_from_reader(reader, dataset_batches=datasets)
    return SnapshotView(header=header, snapshot=snapshot, datasets=datasets)


def workspace_summary(workspace: Workspace) -> dict[str, Any]:
    """Return bounded workspace metadata without any filesystem path."""
    reader = WorkspaceReader(workspace)
    config = reader.workspace_config()
    snaphots = []
    for header in reader.snapshots():
        periods: list[str] = []
        with contextlib.suppress(Exception):
            manifest = json.loads(header.manifest_json)
            recorded = manifest.get("input") if isinstance(manifest, dict) else None
            period = recorded.get("period") if isinstance(recorded, dict) else None
            if isinstance(period, str):
                periods = [period]
        snaphots.append(
            {
                "snapshot_id": header.id,
                "model_version": header.model_version,
                "state_digest": header.state_digest,
                "created_at": header.created_at,
                "periods": periods,
            }
        )
    batches = [
        {
            "batch_id": batch.id,
            "kind": batch.kind,
            "format": batch.format,
            "rows": batch.row_count,
            "source_sha256": batch.source_sha256,
            "mapping_digest": batch.mapping_digest,
            "imported_at": batch.imported_at,
            "status": batch.status,
        }
        for batch in reader.import_batches()
    ]
    accounts = [
        {
            "code": account.code,
            "name": account.name,
            "type": account.account_type.value,
            "category": None if account.category is None else account.category.value,
            "sign_rule": account.effective_sign_rule.value,
            "ordinal": account.ordinal,
            "derived": account.derived,
        }
        for account in reader.accounts()
    ]
    return {
        "workspace_id": workspace.root.name,
        "name": config.name,
        "currency": config.currency.code,
        "currency_exponent": config.currency.exponent,
        "fiscal_year_start_month": config.fiscal_year_start_month,
        "model_version": config.model_version,
        "created_at": config.created_at,
        "accounts": accounts,
        "periods": [period.id for period in reader.periods()],
        "datasets": batches,
        "snapshots": snaphots,
    }


def snapshot_metadata(view: SnapshotView) -> dict[str, Any]:
    """Return the identity and compatibility fields of a snapshot."""
    return {
        "snapshot_id": view.header.id,
        "model_version": view.header.model_version,
        "state_digest": view.header.state_digest,
        "input_digest": view.header.input_digest,
        "mapping_digest": view.header.mapping_digest,
        "created_at": view.header.created_at,
        "datasets": dict(view.datasets),
        "currency": view.snapshot.currency.code,
        "comparison_basis": f"actual_vs_{view.snapshot.comparison_basis}",
    }


def snapshot_periods(view: SnapshotView) -> tuple[str, ...]:
    """Return the sorted financial periods the snapshot supports."""
    periods: set[str] = set()
    for dataset in view.snapshot.datasets:
        for row in dataset.rows:
            periods.add(row.period_id)
    return tuple(sorted(periods))


def account_names(reader: WorkspaceReader) -> dict[str, str]:
    """Return account code -> human name for the workspace chart."""
    return {account.code: account.name for account in reader.accounts()}


def verification_counts(entries: tuple[Any, ...], snapshot_id: str) -> dict[str, int]:
    """Count effective claim statuses for one snapshot (measured, not guessed)."""
    counts = {
        "verified": 0,
        "unsupported": 0,
        "unverifiable": 0,
        "human_annotated": 0,
        "rejected": 0,
    }
    for entry in entries:
        if entry.original_verdict.snapshot_id != snapshot_id:
            continue
        status = entry.effective_status.value
        counts[status] = counts.get(status, 0) + 1
    counts["total"] = sum(
        counts[key]
        for key in (
            "verified",
            "unsupported",
            "unverifiable",
            "human_annotated",
            "rejected",
        )
    )
    return counts


def _pnl_line(line: PnlLine) -> dict[str, Any]:
    """Serialise one authoritative P&L line."""
    return {
        "cell_key": line.cell_key,
        "metric_identity": line.metric_identity,
        "account_id": line.account_id,
        "account_code": line.account_code,
        "account_name": line.account_name,
        "account_type": line.account_type,
        "sign_rule": line.sign_rule,
        "kind": line.kind.value,
        "period": line.period_id,
        "currency": line.currency,
        "actual": _money(line.actual),
        "budget": _money(line.budget),
        "missing_reason": None if line.missing_reason is None else line.missing_reason.value,
        "formula": line.formula,
        "evidence": {
            "batch_ids": list(line.lineage_batch_ids),
            "row_ids": list(line.lineage_row_ids),
            "source_sha256s": list(line.lineage_source_sha256s),
        },
    }


def pnl_payload(view: SnapshotView, period: str) -> dict[str, Any]:
    """Return the P&L statement of one period."""
    statement = pnl_lines(view.snapshot, period)
    return {
        "snapshot_id": view.header.id,
        "period": period,
        "currency": view.snapshot.currency.code,
        "comparison_basis": f"actual_vs_{view.snapshot.comparison_basis}",
        "lines": [_pnl_line(line) for line in statement.lines],
        "articulation": {
            "actual": _decimal(_articulation(view.snapshot, statement, "actual")),
            "budget": _decimal(_articulation(view.snapshot, statement, "budget")),
        },
    }


def _articulation(snapshot: Snapshot, statement: PnlStatement, side: str) -> Decimal | None:
    """Return the kernel articulation residual of one side."""
    from finagentos.kernel.pnl import articulation_residual

    return articulation_residual(statement, side)


def _variance_line(line: VarianceLine) -> dict[str, Any]:
    """Serialise one authoritative variance line."""
    return {
        "cell_key": line.cell_key,
        "metric_identity": line.metric_identity,
        "account_code": line.account_code,
        "account_name": line.account_name,
        "account_type": line.account_type,
        "sign_rule": line.sign_rule,
        "kind": line.kind.value,
        "period": line.period_id,
        "currency": line.currency,
        "actual": _money(line.actual),
        "budget": _money(line.budget),
        "variance": _money(line.variance),
        "variance_pct": _decimal(line.variance_pct),
        "variance_pct_presented": _decimal(line.variance_pct_presented),
        "favourability": None if line.favourability is None else line.favourability.value,
        "missing_reason": line.missing_reason,
        "zero_budget": line.zero_budget,
        "comparison_basis": line.comparison_basis,
        "formula": line.formula,
        "evidence": {
            "batch_ids": list(line.lineage_batch_ids),
            "row_ids": list(line.lineage_row_ids),
            "source_sha256s": list(line.lineage_source_sha256s),
        },
    }


def variance_payload(view: SnapshotView, period: str) -> dict[str, Any]:
    """Return the budget-vs-actual variance table of one period."""
    statement = pnl_lines(view.snapshot, period)
    lines = variance_lines(view.snapshot, period, statement)
    return {
        "snapshot_id": view.header.id,
        "period": period,
        "currency": view.snapshot.currency.code,
        "comparison_basis": f"actual_vs_{view.snapshot.comparison_basis}",
        "lines": [_variance_line(line) for line in lines],
        "favorability_rule": "profit-type: positive favourable; cost-type: positive "
        "unfavourable; zero neutral",
        "percentage_rule": "variance_pct is an exact ratio (1 = 100%); "
        "variance_pct_presented is rounded for display at four decimals",
    }


def _margin_line(line: MarginLine) -> dict[str, Any]:
    """Serialise one authoritative margin line."""
    return {
        "cell_key": line.cell_key,
        "metric_identity": line.metric_identity,
        "kind": line.kind.value,
        "period": line.period_id,
        "currency": line.currency,
        "comparison_basis": line.comparison_basis,
        "actual": _decimal(line.margin_actual),
        "budget": _decimal(line.margin_budget),
        "difference": _decimal(line.difference),
        "difference_presented": _decimal(line.difference_presented),
        "reason_actual": line.reason_actual,
        "reason_budget": line.reason_budget,
        "favourability": None if line.favourability is None else line.favourability.value,
        "profit_actual": _money(line.profit_actual),
        "profit_budget": _money(line.profit_budget),
        "revenue_actual": _money(line.revenue_actual),
        "revenue_budget": _money(line.revenue_budget),
        "formula": line.formula,
        "evidence": {
            "batch_ids": list(line.lineage_batch_ids),
            "row_ids": list(line.lineage_row_ids),
            "source_sha256s": list(line.lineage_source_sha256s),
        },
    }


def margins_payload(view: SnapshotView, period: str) -> dict[str, Any]:
    """Return the gross and operating margins of one period."""
    statement = pnl_lines(view.snapshot, period)
    lines = margin_lines(view.snapshot, period, statement)
    return {
        "snapshot_id": view.header.id,
        "period": period,
        "currency": view.snapshot.currency.code,
        "lines": [_margin_line(line) for line in lines],
        "units": "ratios (1 = 100%); differences are percentage points when presented",
    }


def _contribution(row: Contribution) -> dict[str, Any]:
    """Serialise one ranked contribution."""
    return {
        "contribution_id": row.contribution_id,
        "rank": row.rank,
        "is_other": row.is_other,
        "account_id": row.account_id,
        "account_code": row.account_code,
        "account_name": row.account_name,
        "account_type": row.account_type,
        "period": row.period_id,
        "currency": row.currency,
        "impact_sign": row.impact_sign,
        "actual": _money(row.actual),
        "budget": _money(row.budget),
        "variance": _money(row.variance),
        "signed_contribution": _money(row.signed_contribution),
        "favourability": row.favourability.value,
        "evidence_status": row.evidence_status,
        "reason": row.reason,
        "evidence_row_ids": [item.row_id for item in row.evidence],
    }


def contributions_payload(
    view: SnapshotView,
    period: str,
    *,
    account: str = "operating_result",
    top_n: int | None = None,
    materiality: str | None = None,
) -> dict[str, Any]:
    """Return the deterministic contribution ranking."""
    threshold: Money | None = None
    if materiality is not None:
        with contextlib.suppress(Exception):
            threshold = Money(Decimal(materiality), view.snapshot.currency)
    ranking = contributions(
        view.snapshot,
        period,
        account,
        top_n=top_n,
        materiality_threshold=threshold,
    )
    return _ranking_payload(ranking)


def _ranking_payload(ranking: ContributionRanking) -> dict[str, Any]:
    """Serialise a contribution ranking with its reconciliation fields."""
    return {
        "period": ranking.period_id,
        "selected_account": ranking.selected_account_id,
        "selected_account_name": ranking.selected_account_name,
        "currency": ranking.currency,
        "comparison_basis": ranking.comparison_basis,
        "status": ranking.status.value,
        "missing_reason": ranking.missing_reason,
        "materiality_threshold": _money(ranking.materiality_threshold),
        "materiality_rate": _decimal(ranking.materiality_rate),
        "materiality_basis": _money(ranking.materiality_basis),
        "top_n": ranking.top_n,
        "total_variance": _money(ranking.total_variance),
        "total_presented": _money(ranking.total_presented),
        "sum_presented": _money(ranking.sum_presented),
        "rounding_residual": _money(ranking.rounding_residual),
        "residual_bound_minor_units": _decimal(ranking.residual_bound_minor_units),
        "neutral_count": ranking.neutral_count,
        "items": [_contribution(row) for row in ranking.rows],
        "interpretation_warning": "Ranked contributions are account-level variance "
        "decompositions, not proven causal relationships.",
    }


def _decomposition(result: Decomposition) -> dict[str, Any]:
    """Serialise one rate/volume decomposition."""
    return {
        "period": result.period_id,
        "account_id": result.account_id,
        "account_code": result.account_code,
        "account_name": result.account_name,
        "currency": result.currency,
        "unit": result.unit,
        "comparison_basis": result.comparison_basis,
        "has_drivers": result.has_drivers,
        "missing_reason": result.missing_reason,
        "actual_amount": _money(result.actual_amount),
        "budget_amount": _money(result.budget_amount),
        "total_variance": _money(result.total_variance),
        "actual_quantity": _decimal(result.actual_quantity),
        "budget_quantity": _decimal(result.budget_quantity),
        "actual_rate": _money(result.actual_rate),
        "budget_rate": _money(result.budget_rate),
        "rate_variance": _money(result.rate_variance),
        "volume_variance": _money(result.volume_variance),
        "unexplained": _money(result.unexplained),
        "rounding_residual": _money(result.rounding_residual),
        "residual_bound_minor_units": _decimal(result.residual_bound_minor_units),
        "favourability": None if result.favourability is None else result.favourability.value,
        "assumption_ids": list(result.assumption_ids),
        "evidence_row_ids": list(result.lineage_row_ids),
        "formula": result.formula,
    }


def decomposition_payload(view: SnapshotView, period: str, account: str) -> dict[str, Any]:
    """Return the rate/volume decomposition of one leaf account."""
    return _decomposition(decompose(view.snapshot, period, account))


def contribution_evidence_payload(
    view: SnapshotView,
    *,
    period: str,
    account: str,
    contribution_id: str,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    """Return bounded drill-through evidence for one ranked contribution."""
    ranking = contributions(view.snapshot, period, account)
    try:
        row = ranking.drill_through(contribution_id)
    except KeyError as error:
        raise NotFoundError(
            f"contribution {contribution_id!r} is not in this snapshot's ranking",
            code="E_UNKNOWN_CONTRIBUTION",
        ) from error
    items = [
        {
            "row_id": item.row_id,
            "dataset": item.dataset_label,
            "batch_id": item.batch_id,
            "account_id": item.account_id,
            "period": item.period_id,
            "currency": item.amount.currency.code,
            "amount": canonical_decimal(item.amount.amount),
            "source_sha256": item.source_sha256,
            "dimensions": item.dimension_map,
        }
        for item in row.evidence
    ]
    start = (page - 1) * page_size
    return {
        "kind": "contribution",
        "snapshot_id": view.header.id,
        "contribution_id": row.contribution_id,
        "account": row.account_id,
        "account_code": row.account_code,
        "account_name": row.account_name,
        "period": row.period_id,
        "currency": row.currency,
        "signed_contribution": _money(row.signed_contribution),
        "actual": _money(row.actual),
        "budget": _money(row.budget),
        "variance": _money(row.variance),
        "favourability": row.favourability.value,
        "evidence_status": row.evidence_status,
        "reason": row.reason,
        "row_count": len(items),
        "rows": items[start : start + page_size],
        "page": page,
        "page_size": page_size,
        "has_more": start + page_size < len(items),
        "interpretation_warning": "A contribution is an account variance, not a proven cause.",
    }


def data_quality_payload(
    reader: WorkspaceReader, datasets: dict[str, str], period: str
) -> dict[str, Any]:
    """Return recorded data-quality findings, distinguishing unavailable from zero."""
    rows = data_quality_from_reader(reader, datasets, period=period)
    totals = {"rows_read": 0, "accepted": 0, "warning": 0, "blocked": 0}
    any_unavailable = False
    for row in rows:
        if row.rows_read is None:
            any_unavailable = True
            continue
        totals["rows_read"] += row.rows_read
        totals["accepted"] += row.accepted or 0
        totals["warning"] += row.warning or 0
        totals["blocked"] += row.blocked or 0
    return {
        "period": period,
        "datasets": [
            {
                "dataset": row.dataset_label,
                "rows_read": row.rows_read,
                "accepted": row.accepted,
                "warning": row.warning,
                "blocked": row.blocked,
                "status": row.status,
                "available": row.available,
                "source_counts_available": row.source_counts_available,
                "missing_dimensions": row.missing_dimensions,
                "missing_periods": list(row.missing_periods),
                "findings": [[code, count] for code, count in row.finding_counts],
                "notes": list(row.notes),
            }
            for row in rows
        ],
        "counts": totals,
        "counts_complete": not any_unavailable,
        "zero_is_measured": True,
    }


def _cell_record(record: ModelCellRecord) -> dict[str, Any]:
    """Serialise one stored model cell."""
    return {
        "cell_key": record.cell_key,
        "metric_identity": record.metric_identity,
        "account_id": record.account_id,
        "period": record.period_id,
        "currency": record.currency,
        "unit": {"kind": record.unit_kind, "scale": record.unit_scale},
        "comparison_basis": record.comparison_basis,
        "direction": record.direction,
        "value": record.value_text or None,
        "value_reason": record.value_reason,
        "formula": record.formula,
    }


def evidence_payload(
    reader: WorkspaceReader,
    snapshot_id: str,
    cell_key: str,
    *,
    page: int,
    page_size: int,
    datasets: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return bounded source evidence for one authorised model cell.

    A P&L line exposes the aggregate identity ``period:kind:account``; the
    stored evidence cells append ``:actual``, ``:budget`` or ``:variance``.
    The exact key is preferred, then the actual side, then the budget side, so
    a statement row drills through to a real stored cell without exposing an
    arbitrary fallback.
    """
    dataset_by_batch = {batch: label for label, batch in (datasets or {}).items()}
    resolved_key = cell_key
    record = reader.cell(snapshot_id, resolved_key)
    if (
        record is None
        and ":" in cell_key
        and not cell_key.endswith((":actual", ":budget", ":variance", ":impact"))
    ):
        for suffix in (":actual", ":budget", ":variance"):
            record = reader.cell(snapshot_id, f"{cell_key}{suffix}")
            if record is not None:
                resolved_key = f"{cell_key}{suffix}"
                break
    if record is None:
        raise NotFoundError(
            f"cell {cell_key!r} is not part of this snapshot", code="E_UNKNOWN_CELL"
        )
    lineage = reader.cell_lineage(snapshot_id, resolved_key)
    row_ids = () if lineage is None else tuple(lineage.row_ids)
    batch_ids = () if lineage is None else tuple(lineage.import_batch_ids)
    stored: dict[str, dict[str, Any]] = {}
    if batch_ids:
        wanted = set(row_ids)
        for batch_id in batch_ids:
            batch = reader.batch(batch_id)
            if batch is None:
                continue
            for row in reader.import_rows(batch_id):
                if row.row_id not in wanted:
                    continue
                stored[row.row_id] = {
                    "row_id": row.row_id,
                    "dataset": dataset_by_batch.get(batch_id),
                    "batch_id": batch_id,
                    "account_id": row.account_id,
                    "period": row.period_id,
                    "currency": row.currency,
                    "amount": canonical_decimal(
                        Decimal(row.amount_minor).scaleb(
                            -reader.workspace_config().currency.exponent
                        )
                    ),
                    "source_sha256": batch.source_sha256,
                    "row_status": row.row_status,
                    "dimensions": _dimensions(row.dimension_json),
                    "description": _description(row.dimension_json),
                }
    ordered = [stored[row_id] for row_id in row_ids if row_id in stored]
    start = (page - 1) * page_size
    window = ordered[start : start + page_size]
    missing = [row_id for row_id in row_ids if row_id not in stored]
    return {
        "snapshot_id": snapshot_id,
        "cell": _cell_record(record),
        "lineage": {
            "batch_ids": list(batch_ids),
            "source_sha256s": [] if lineage is None else list(lineage.source_sha256s),
            "row_ids": list(row_ids),
            "model_version": None if lineage is None else lineage.model_version,
            "available": lineage is not None and bool(row_ids),
        },
        "evidence_available": bool(row_ids) and not missing,
        "missing_row_ids": missing[:50],
        "missing_row_count": len(missing),
        "page": page,
        "page_size": page_size,
        "row_count": len(row_ids),
        "rows": window,
        "has_more": start + page_size < len(ordered),
    }


def _dimensions(text: str) -> dict[str, str]:
    """Decode stored dimensions without the reserved description key."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in parsed.items()
        if key != "description" and value is not None
    }


def _description(text: str) -> str | None:
    """Return the preserved source-row description, if recorded."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    value = parsed.get("description")
    return value if isinstance(value, str) else None


def overview_payload(
    view: SnapshotView,
    period: str,
    *,
    verification_counts: dict[str, int],
    quality_counts: dict[str, Any],
) -> dict[str, Any]:
    """Return the executive overview KPI set from kernel values.

    Every KPI is measured as one aggregate: the actual, the comparison
    amount, the signed variance and the percentage all describe the same
    metric.  A KPI never borrows one account line's percentage for an
    aggregate amount (the identity ``variance == actual - budget`` and
    ``variance_pct == variance / abs(budget)`` therefore holds for every
    card).
    """
    statement = pnl_lines(view.snapshot, period)
    margins = {line.kind.value: line for line in margin_lines(view.snapshot, period, statement)}
    comparison_basis = f"actual_vs_{view.snapshot.comparison_basis}"
    currency = view.snapshot.currency.code
    profit_rule = SignRule.PROFIT_TYPE

    revenue_actual = revenue_total(view.snapshot, statement, "actual")
    revenue_budget = revenue_total(view.snapshot, statement, "budget")
    gross_profit = statement.gross_profit()
    operating = statement.operating_result()

    revenue = aggregate_variance(
        metric_identity=f"revenue_total:{period}",
        period_id=period,
        currency=currency,
        actual=revenue_actual,
        budget=revenue_budget,
        sign_rule=profit_rule,
        comparison_basis=comparison_basis,
    )
    gross = aggregate_variance(
        metric_identity=f"gross_profit:{period}",
        period_id=period,
        currency=currency,
        actual=gross_profit.actual,
        budget=gross_profit.budget,
        sign_rule=profit_rule,
        comparison_basis=comparison_basis,
    )
    operating_kpi = aggregate_variance(
        metric_identity=f"operating_result:{period}",
        period_id=period,
        currency=currency,
        actual=operating.actual,
        budget=operating.budget,
        sign_rule=profit_rule,
        comparison_basis=comparison_basis,
    )
    ranking = contributions(view.snapshot, period, "operating_result")
    favourable = [row for row in ranking.rows if row.favourability.value == "favourable"][:3]
    unfavourable = [row for row in ranking.rows if row.favourability.value == "unfavourable"][:3]
    return {
        "snapshot_id": view.header.id,
        "period": period,
        "currency": currency,
        "comparison_basis": comparison_basis,
        "state_digest": view.header.state_digest,
        "revenue": _aggregate_kpi(revenue),
        "gross_profit": _aggregate_kpi(gross),
        "operating_result": _aggregate_kpi(operating_kpi),
        "margins": {
            kind: {
                "actual": _decimal(line.margin_actual),
                "budget": _decimal(line.margin_budget),
                "difference": _decimal(line.difference),
                "difference_presented": _decimal(line.difference_presented),
                "favourability": None if line.favourability is None else line.favourability.value,
                "reason_actual": line.reason_actual,
                "reason_budget": line.reason_budget,
            }
            for kind, line in margins.items()
        },
        "top_favourable": [_contribution(row) for row in favourable],
        "top_unfavourable": [_contribution(row) for row in unfavourable],
        "ranking_status": ranking.status.value,
        "ranking_missing_reason": ranking.missing_reason,
        "rounding_residual": _money(ranking.rounding_residual),
        "data_quality": {"counts": quality_counts},
        "verification": verification_counts,
    }


def _aggregate_kpi(measure: AggregateVariance) -> dict[str, Any]:
    """Serialise one aggregate KPI, keeping unavailable values explicit."""
    return {
        "actual": _money(measure.actual),
        "budget": _money(measure.budget),
        "variance": _money(measure.variance),
        "variance_pct": _decimal(measure.variance_pct),
        "variance_pct_presented": _decimal(measure.variance_pct_presented),
        "favourability": None if measure.favourability is None else measure.favourability.value,
        "zero_budget": measure.zero_budget,
        "missing_reason": measure.missing_reason,
        "metric_identity": measure.metric_identity,
        "comparison_basis": measure.comparison_basis,
    }


def claims_payload(entries: tuple[Any, ...], account_names: dict[str, str]) -> list[dict[str, Any]]:
    """Serialise durable claim-ledger entries with deterministic statements."""
    from finagentos.agent.response import render_verified_fact

    payload: list[dict[str, Any]] = []
    for entry in entries:
        claim = entry.claim
        original = entry.original_verdict.status.value
        fact = render_verified_fact(claim, account_names) if original == "verified" else None
        payload.append(
            {
                "claim_id": claim.claim_id,
                "claim_type": claim.claim_type.value,
                "text": claim.text,
                "typed": {
                    "value": claim.canonical_value,
                    "metric_identity": claim.identity.metric_identity,
                    "account": claim.identity.account_id,
                    "period": claim.identity.period,
                    "currency": claim.identity.currency,
                    "unit": {
                        "kind": claim.identity.unit.kind.value,
                        "scale": claim.identity.unit.scale,
                    },
                    "comparison_basis": claim.identity.comparison_basis.value,
                    "direction": claim.identity.direction.value,
                    "cell_ids": list(claim.evidence.cell_ids),
                    "row_ids": list(claim.evidence.row_ids),
                },
                "original_status": original,
                "effective_status": entry.effective_status.value,
                "reasons": [reason.value for reason in entry.original_verdict.reasons],
                "reason": (
                    None
                    if entry.original_verdict.reason is None
                    else entry.original_verdict.reason.value
                ),
                "snapshot_id": entry.original_verdict.snapshot_id,
                "fact_pack_digest": entry.original_verdict.fact_pack_digest,
                "verification_version": entry.original_verdict.registry_version,
                "verified_statement": None if fact is None else fact.text,
                "verified_statement_exact": None if fact is None else fact.formatted_value,
                "reviews": [
                    {
                        "review_id": review.review_id,
                        "reviewer": review.reviewer,
                        "decision": review.decision.value,
                        "reason": review.reason,
                        "created_at": review.created_at,
                    }
                    for review in entry.reviews
                ],
                "created_at": entry.created_at,
                "model_id": entry.model_id,
                "prompt_version": entry.prompt_version,
            }
        )
    return payload
