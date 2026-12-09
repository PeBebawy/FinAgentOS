"""B14/B15 API routes: multi-period, mix, scenario, forecast and audit controls.

Every value is computed by the kernel or the audit controls module; a route
only selects inputs and serialises exact decimals as canonical strings.  No
route accepts SQL, a filesystem path or a caller-supplied financial value.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from finagentos.api.config import API_PREFIX, API_SCHEMA_VERSION
from finagentos.api.deps import get_guard, get_registry
from finagentos.api.errors import ApiError
from finagentos.api.security import OperationGuard, WorkspaceRegistry
from finagentos.api.services import load_snapshot_view
from finagentos.app.audit_service import (
    control_set_version,
    current_state,
    finding_reviews,
    persist_report,
    record_review,
)
from finagentos.audit import evidence_pack, run_controls
from finagentos.audit.review import ReviewTransitionError
from finagentos.data.records import AuditFindingRecord, AuditReviewRecord
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.money import Money
from finagentos.kernel import (
    AggregateStatus,
    ForecastAssumption,
    aggregate_margin,
    aggregate_metric,
    compare_datasets,
    driver_forecast,
    mix_analysis,
    period_window,
)

__all__ = ["router"]

router = APIRouter(prefix=API_PREFIX)

_KEY = r"^\d{4}-\d{2}$"


def _money(value: Money | None) -> str | None:
    """Serialise an amount as a canonical decimal string."""
    return None if value is None else canonical_decimal(value.amount)


def _decimal(value: Decimal | None) -> str | None:
    """Serialise a ratio as a canonical decimal string."""
    return None if value is None else canonical_decimal(value)


def _window(start: str, end: str) -> tuple[str, ...]:
    """Validate an explicit window and map domain errors to the API envelope."""
    try:
        return period_window(start, end)
    except ValueError as error:
        raise ApiError(message=str(error), code="E_INVALID_WINDOW", status_code=422) from error


def _load(registry: WorkspaceRegistry, workspace_id: str, snapshot_id: str) -> tuple[Any, Any]:
    """Open a read-only workspace and verified snapshot."""
    workspace = registry.open(workspace_id, read_only=True)
    try:
        view = load_snapshot_view(_reader(workspace), snapshot_id)
    except Exception:
        workspace.close()
        raise
    return workspace, view


def _reader(workspace: Any) -> Any:
    """Return a reader for an open workspace."""
    from finagentos.data.reader import WorkspaceReader

    return WorkspaceReader(workspace)


def _aggregate_payload(result: Any) -> dict[str, Any]:
    """Serialise an aggregate metric."""
    return {
        "metric": result.metric,
        "metric_identity": result.metric_identity,
        "account_code": result.account_code,
        "account_name": result.account_name,
        "account_type": result.account_type,
        "sign_rule": result.sign_rule,
        "window_start": result.window_start,
        "window_end": result.window_end,
        "periods": list(result.periods),
        "currency": result.currency,
        "actual_label": result.actual_label,
        "comparison_label": result.comparison_label,
        "comparison_basis": result.comparison_basis,
        "status": result.status.value,
        "actual": _money(result.actual),
        "comparison": _money(result.comparison),
        "variance": _money(result.variance),
        "variance_pct": _decimal(result.variance_pct),
        "variance_pct_presented": _decimal(result.variance_pct_presented),
        "favourability": result.favourability,
        "zero_budget": result.zero_budget,
        "missing_reason": result.missing_reason,
        "missing_actual_periods": list(result.missing_actual_periods),
        "missing_comparison_periods": list(result.missing_comparison_periods),
        "actual_periods_present": list(result.actual_periods_present),
        "comparison_periods_present": list(result.comparison_periods_present),
        "lineage_row_ids": list(result.lineage_row_ids),
        "model_version": result.model_version,
        "complete": result.status is AggregateStatus.COMPLETE,
    }


def _margin_payload(result: Any) -> dict[str, Any]:
    """Serialise an aggregate margin."""
    return {
        "kind": result.kind,
        "metric_identity": result.metric_identity,
        "window_start": result.window_start,
        "window_end": result.window_end,
        "periods": list(result.periods),
        "currency": result.currency,
        "actual_label": result.actual_label,
        "comparison_label": result.comparison_label,
        "status": result.status.value,
        "actual_ratio": _decimal(result.actual_ratio),
        "comparison_ratio": _decimal(result.comparison_ratio),
        "difference": _decimal(result.difference),
        "difference_presented": _decimal(result.difference_presented),
        "missing_reason": result.missing_reason,
        "missing_actual_periods": list(result.missing_actual_periods),
        "missing_comparison_periods": list(result.missing_comparison_periods),
        "numerator_actual": _money(result.numerator_actual),
        "numerator_comparison": _money(result.numerator_comparison),
        "denominator_actual": _money(result.denominator_actual),
        "denominator_comparison": _money(result.denominator_comparison),
        "lineage_row_ids": list(result.lineage_row_ids),
        "model_version": result.model_version,
    }


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/aggregate")
def aggregate_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    metric: Annotated[str, Query(min_length=1, max_length=64)],
    start: Annotated[str, Query(pattern=_KEY)],
    end: Annotated[str, Query(pattern=_KEY)],
    basis: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Aggregate one metric over an explicit window."""
    workspace, view = _load(registry, workspace_id, snapshot_id)
    try:
        try:
            result = aggregate_metric(
                view.snapshot,
                metric=metric,
                periods=_window(start, end),
                comparison_label=basis,
            )
        except ValueError as error:
            raise ApiError(
                message=str(error), code="E_INVALID_AGGREGATE", status_code=422
            ) from error
        return {"schema_version": API_SCHEMA_VERSION, "aggregate": _aggregate_payload(result)}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/aggregate-margin")
def aggregate_margin_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    kind: Annotated[str, Query(pattern=r"^(gross_margin|operating_margin)$")],
    start: Annotated[str, Query(pattern=_KEY)],
    end: Annotated[str, Query(pattern=_KEY)],
    basis: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Compute a window margin from summed numerator and denominator."""
    workspace, view = _load(registry, workspace_id, snapshot_id)
    try:
        try:
            result = aggregate_margin(
                view.snapshot,
                kind=kind,
                periods=_window(start, end),
                comparison_label=basis,
            )
        except ValueError as error:
            raise ApiError(
                message=str(error), code="E_INVALID_AGGREGATE", status_code=422
            ) from error
        return {"schema_version": API_SCHEMA_VERSION, "margin": _margin_payload(result)}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/mix")
def mix_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, Query(pattern=_KEY)],
    accounts: Annotated[str, Query(min_length=1, max_length=512)],
) -> dict[str, Any]:
    """Decompose a group's variance into rate, volume and mix."""
    codes = tuple(part.strip() for part in accounts.split(",") if part.strip())
    workspace, view = _load(registry, workspace_id, snapshot_id)
    try:
        try:
            result = mix_analysis(view.snapshot, period=period, accounts=codes)
        except ValueError as error:
            raise ApiError(message=str(error), code="E_INVALID_MIX", status_code=422) from error
        return {
            "schema_version": API_SCHEMA_VERSION,
            "mix": {
                "metric_identity": result.metric_identity,
                "period": result.period_id,
                "group": list(result.group),
                "currency": result.currency,
                "status": result.status.value,
                "sign_rule": result.sign_rule,
                "total_variance": _money(result.total_variance),
                "rate_variance": _money(result.rate_variance),
                "volume_variance": _money(result.volume_variance),
                "mix_variance": _money(result.mix_variance),
                "unexplained": _money(result.unexplained),
                "weighted_budget_rate": _money(result.weighted_budget_rate),
                "rate_favourability": result.rate_favourability,
                "volume_favourability": result.volume_favourability,
                "mix_favourability": result.mix_favourability,
                "missing_reason": result.missing_reason,
                "accounts": [
                    {
                        "account_code": row.account_code,
                        "account_name": row.account_name,
                        "actual_quantity": _decimal(row.actual_quantity),
                        "budget_quantity": _decimal(row.budget_quantity),
                        "actual_rate": _money(row.actual_rate),
                        "budget_rate": _money(row.budget_rate),
                        "rate_effect": _money(row.rate_effect),
                        "mix_effect": _money(row.mix_effect),
                        "lineage_row_ids": list(row.lineage_row_ids),
                    }
                    for row in result.accounts
                ],
                "formula": result.formula,
                "model_version": result.model_version,
            },
        }
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/scenario")
def scenario_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    left: Annotated[str, Query(min_length=1, max_length=64)],
    right: Annotated[str, Query(min_length=1, max_length=64)],
    start: Annotated[str, Query(pattern=_KEY)],
    end: Annotated[str, Query(pattern=_KEY)],
) -> dict[str, Any]:
    """Compare two explicit datasets across an explicit window."""
    workspace, view = _load(registry, workspace_id, snapshot_id)
    try:
        try:
            result = compare_datasets(
                view.snapshot, left_label=left, right_label=right, periods=_window(start, end)
            )
        except ValueError as error:
            raise ApiError(
                message=str(error), code="E_INVALID_SCENARIO", status_code=422
            ) from error
        return {
            "schema_version": API_SCHEMA_VERSION,
            "scenario": {
                "left_label": result.left_label,
                "right_label": result.right_label,
                "left_kind": result.left_kind,
                "right_kind": result.right_kind,
                "currency": result.currency,
                "periods": list(result.periods),
                "status": result.status.value,
                "missing_periods": list(result.missing_periods),
                "total_left": _money(result.total_left),
                "total_right": _money(result.total_right),
                "total_difference": _money(result.total_difference),
                "total_metric": result.total_metric,
                "formula": result.formula,
                "lines": [
                    {
                        "cell_key": line.cell_key,
                        "metric_identity": line.metric_identity,
                        "period": line.period_id,
                        "account_code": line.account_code,
                        "account_name": line.account_name,
                        "kind": line.kind,
                        "left": _money(line.left),
                        "right": _money(line.right),
                        "difference": _money(line.difference),
                        "missing_reason": line.missing_reason,
                    }
                    for line in result.lines
                ],
            },
        }
    finally:
        workspace.close()


class ForecastRequest(BaseModel):
    """A forecast request: explicit identity, period and exact multipliers."""

    target_period: str = Field(pattern=_KEY)
    base_period: str = Field(pattern=_KEY)
    base_dataset: str = Field(min_length=1, max_length=64)
    scenario_id: str = Field(min_length=1, max_length=64)
    scenario_version: str = Field(min_length=1, max_length=32)
    assumptions: list[dict[str, str]] = Field(min_length=1, max_length=512)


@router.post("/workspaces/{workspace_id}/snapshots/{snapshot_id}/forecast")
def forecast_route(
    workspace_id: str,
    snapshot_id: str,
    request: ForecastRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Build a deterministic driver-based forecast (read-only, token-guarded)."""

    def _run() -> dict[str, Any]:
        workspace, view = _load(registry, workspace_id, snapshot_id)
        try:
            assumptions = tuple(
                ForecastAssumption(
                    account_id=item["account"],
                    quantity_factor=Decimal(item["quantity_factor"]),
                    rate_factor=Decimal(item["rate_factor"]),
                )
                for item in request.assumptions
            )
            result = driver_forecast(
                view.snapshot,
                target_period=request.target_period,
                base_period=request.base_period,
                base_dataset=request.base_dataset,
                assumptions=assumptions,
                scenario_id=request.scenario_id,
                scenario_version=request.scenario_version,
            )
            return {
                "scenario_id": result.scenario_id,
                "scenario_version": result.scenario_version,
                "kind": result.kind,
                "status": result.status.value,
                "target_period": result.target_period,
                "base_period": result.base_period,
                "base_dataset": result.base_dataset,
                "currency": result.currency,
                "total_base": _money(result.total_base),
                "total_forecast": _money(result.total_forecast),
                "total_difference": _money(result.total_difference),
                "missing_accounts": list(result.missing_accounts),
                "formula": result.formula,
                "cells": [
                    {
                        "account_code": cell.account_code,
                        "account_name": cell.account_name,
                        "base_quantity": _decimal(cell.base_quantity),
                        "base_rate": _money(cell.base_rate),
                        "quantity_factor": _decimal(cell.quantity_factor),
                        "rate_factor": _decimal(cell.rate_factor),
                        "forecast_quantity": _decimal(cell.forecast_quantity),
                        "forecast_rate": _money(cell.forecast_rate),
                        "base_amount": _money(cell.base_amount),
                        "forecast_amount": _money(cell.forecast_amount),
                        "difference": _money(cell.difference),
                        "difference_pct_presented": _decimal(cell.difference_pct_presented),
                        "missing_reason": cell.missing_reason,
                    }
                    for cell in result.cells
                ],
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "forecast"):
        try:
            payload = _run()
        except (ValueError, KeyError) as error:
            raise ApiError(
                message="the forecast request is not valid",
                code="E_INVALID_FORECAST",
                status_code=422,
                detail={"reason": str(error)},
            ) from error
    return {"schema_version": API_SCHEMA_VERSION, "forecast": payload}


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-controls")
def audit_controls_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    start: Annotated[str, Query(pattern=_KEY)],
    end: Annotated[str, Query(pattern=_KEY)],
    dimension: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Run the deterministic financial controls over an explicit window."""
    workspace, view = _load(registry, workspace_id, snapshot_id)
    try:
        report = run_controls(
            view.snapshot,
            snapshot_id=snapshot_id,
            periods=_window(start, end),
            required_dimension=dimension,
        )
        return {
            "schema_version": API_SCHEMA_VERSION,
            "audit": {
                "snapshot_id": report.snapshot_id,
                "input_digest": report.input_digest,
                "model_version": report.model_version,
                "currency": report.currency,
                "periods": list(report.periods),
                "counts": report.counts,
                "limitations": report.limitations,
                "controls": [
                    {
                        "control_id": control.definition.control_id,
                        "version": control.definition.version,
                        "title": control.definition.title,
                        "objective": control.definition.objective,
                        "rule": control.definition.rule,
                        "classification": control.definition.classification.value,
                        "threshold": control.definition.threshold,
                        "missing_data_behavior": control.definition.missing_data_behavior,
                        "limitations": control.definition.limitations,
                        "status": control.status.value,
                        "evaluated": control.evaluated,
                        "unavailable_reason": control.unavailable_reason,
                        "findings": [
                            {
                                "finding_id": finding.finding_id,
                                "period": finding.period_id,
                                "account_code": finding.account_code,
                                "classification": finding.classification.value,
                                "status": finding.status.value,
                                "observed": finding.observed,
                                "expected": finding.expected,
                                "reason": finding.reason,
                                "evidence_row_ids": list(finding.evidence_row_ids),
                                "dimensions": dict(finding.dimensions),
                            }
                            for finding in control.findings
                        ],
                    }
                    for control in report.controls
                ],
            },
        }
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-evidence-pack")
def audit_evidence_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    start: Annotated[str, Query(pattern=_KEY)],
    end: Annotated[str, Query(pattern=_KEY)],
    dimension: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Return the machine-readable audit-evidence pack."""
    workspace, view = _load(registry, workspace_id, snapshot_id)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        report = run_controls(
            view.snapshot,
            snapshot_id=snapshot_id,
            periods=_window(start, end),
            required_dimension=dimension,
        )
        reviews = {
            finding.finding_id: [
                item.to_json() for item in finding_reviews(reader.audit_reviews(finding.finding_id))
            ]
            for finding in report.findings
        }
        return {
            "schema_version": API_SCHEMA_VERSION,
            "evidence_pack": evidence_pack(report, view.snapshot, reviews=reviews),
        }
    finally:
        workspace.close()


class PersistControlsRequest(BaseModel):
    """The explicit scope of one persisted control run."""

    start: str = Field(pattern=_KEY)
    end: str = Field(pattern=_KEY)
    dimension: str | None = Field(default=None, max_length=64)
    now: str = Field(default="1970-01-01T00:00:00Z", max_length=40)


@router.post("/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-controls/persist")
def audit_persist_route(
    workspace_id: str,
    snapshot_id: str,
    request: PersistControlsRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Run the deterministic controls and persist the immutable finding set."""

    def _run() -> dict[str, Any]:
        workspace = registry.open(workspace_id)
        try:
            from finagentos.data.reader import WorkspaceReader
            from finagentos.data.writer import WorkspaceWriter

            reader = WorkspaceReader(workspace)
            writer = WorkspaceWriter(workspace)
            view = load_snapshot_view(reader, snapshot_id)
            report = run_controls(
                view.snapshot,
                snapshot_id=snapshot_id,
                periods=_window(request.start, request.end),
                required_dimension=request.dimension,
            )
            run = persist_report(
                writer,
                report,
                workspace_id=workspace_id,
                dimension=request.dimension,
                now=request.now,
            )
            return {
                "run_id": run,
                "findings": len(report.findings),
                "counts": report.counts,
                "control_set_version": control_set_version(),
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "audit persist"):
        payload = _run()
    return {"schema_version": API_SCHEMA_VERSION, "audit_run": payload}


def _review_view(record: AuditFindingRecord, rows: Sequence[AuditReviewRecord]) -> dict[str, Any]:
    """Return one stored finding with its append-only review history."""
    history = finding_reviews(rows)
    return {
        "finding_id": record.finding_id,
        "run_id": record.run_id,
        "snapshot_id": record.snapshot_id,
        "control_id": record.control_id,
        "control_version": record.control_version,
        "period": record.period_id,
        "account_code": record.account_code,
        "classification": record.classification,
        "status": record.status,
        "observed": record.observed,
        "expected": record.expected,
        "reason": record.reason,
        "currency": record.currency,
        "evidence_row_ids": json.loads(record.evidence_json),
        "dimensions": json.loads(record.dimensions_json),
        "review_state": current_state(rows).value,
        "review_history": [item.to_json() for item in history],
    }


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/audit-findings")
def audit_findings_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Return persisted control runs and findings with their review history."""
    workspace = registry.open(workspace_id, read_only=True)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        runs = reader.audit_runs(snapshot_id)
        payload = []
        for run in runs:
            findings = [
                _review_view(record, reader.audit_reviews(record.finding_id))
                for record in reader.audit_findings(run.id)
            ]
            payload.append(
                {
                    "run_id": run.id,
                    "snapshot_id": run.snapshot_id,
                    "input_digest": run.input_digest,
                    "model_version": run.model_version,
                    "periods": json.loads(run.periods_json),
                    "dimension": run.dimension,
                    "control_set_version": run.control_set_version,
                    "counts": json.loads(run.counts_json),
                    "created_at": run.created_at,
                    "findings": findings,
                }
            )
        return {"schema_version": API_SCHEMA_VERSION, "audit_runs": payload}
    finally:
        workspace.close()


class ReviewRequest(BaseModel):
    """One authorised human review action."""

    decision: str = Field(min_length=1, max_length=40)
    reason: str = Field(min_length=1, max_length=2000)
    reviewer: str = Field(min_length=1, max_length=120)
    now: str = Field(default="1970-01-01T00:00:00Z", max_length=40)


@router.post("/workspaces/{workspace_id}/audit-findings/{finding_id}/review")
def audit_review_route(
    workspace_id: str,
    finding_id: str,
    request: ReviewRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Append one authorised review action; never rewrite the finding."""

    def _run() -> dict[str, Any]:
        workspace = registry.open(workspace_id)
        try:
            from finagentos.data.reader import WorkspaceReader
            from finagentos.data.writer import WorkspaceWriter

            reader = WorkspaceReader(workspace)
            writer = WorkspaceWriter(workspace)
            record = reader.audit_finding(finding_id)
            if record is None:
                raise ApiError(
                    message=f"finding {finding_id!r} does not exist",
                    code="E_UNKNOWN_FINDING",
                    status_code=404,
                )
            allowed = {header.id for header in reader.snapshots()}
            existing = reader.audit_reviews(finding_id)
            try:
                review_id = record_review(
                    writer,
                    finding_id=finding_id,
                    finding_snapshot_id=record.snapshot_id,
                    allowed_snapshot_ids=tuple(sorted(allowed)),
                    existing=existing,
                    decision=request.decision,
                    reason=request.reason,
                    reviewer=request.reviewer,
                    now=request.now,
                )
            except LookupError as error:
                raise ApiError(
                    message=str(error), code="E_CROSS_WORKSPACE", status_code=404
                ) from error
            except (ReviewTransitionError, ValueError) as error:
                raise ApiError(
                    message=str(error), code="E_INVALID_REVIEW", status_code=409
                ) from error
            history = reader.audit_reviews(finding_id)
            return {
                "review_id": review_id,
                "finding_id": finding_id,
                "review_state": current_state(history).value,
                "review_history": [item.to_json() for item in finding_reviews(history)],
                "control_status": record.status,
                "note": (
                    "The deterministic control outcome is unchanged. A resolved review "
                    "does not convert a failed control into a passed control."
                ),
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "audit review"):
        payload = _run()
    return {"schema_version": API_SCHEMA_VERSION, "review": payload}
