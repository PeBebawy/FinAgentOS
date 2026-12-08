"""Snapshot, financial-statement, driver, quality and evidence routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from finagentos.api.config import API_PREFIX, API_SCHEMA_VERSION, ApiConfig
from finagentos.api.deps import get_config, get_guard, get_registry
from finagentos.api.errors import ApiError
from finagentos.api.security import OperationGuard, WorkspaceRegistry
from finagentos.api.services import (
    contribution_evidence_payload,
    contributions_payload,
    data_quality_payload,
    decomposition_payload,
    evidence_payload,
    load_snapshot_view,
    margins_payload,
    overview_payload,
    pnl_payload,
    snapshot_metadata,
    snapshot_periods,
    variance_payload,
    verification_counts,
)
from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.data.workspace import Workspace
from finagentos.kernel.errors import KernelError
from finagentos.verify.ledger import ClaimLedger

__all__ = ["router"]

router = APIRouter(prefix=API_PREFIX)

_PERIOD = Query(pattern=r"^\d{4}-\d{2}$")


def _reader(registry: WorkspaceRegistry, workspace_id: str) -> tuple[Workspace, Any]:
    """Open a read-only workspace and return it with its reader."""
    workspace = registry.open(workspace_id, read_only=True)
    from finagentos.data.reader import WorkspaceReader

    return workspace, WorkspaceReader(workspace)


def _require_period(period: str, view: Any) -> None:
    """Refuse a period the snapshot does not support."""
    available = snapshot_periods(view)
    if period not in available:
        raise ApiError(
            message=f"period {period!r} is not present in this snapshot; "
            f"available periods: {', '.join(available)}",
            code="E_UNKNOWN_PERIOD",
            status_code=404,
        )


@router.get("/workspaces/{workspace_id}/snapshots")
def list_snapshots(
    workspace_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """List the workspace's persisted snapshots."""
    workspace = registry.open(workspace_id, read_only=True)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        items = []
        for header in reader.snapshots():
            view = load_snapshot_view(reader, header.id)
            meta = snapshot_metadata(view)
            meta["periods"] = list(snapshot_periods(view))
            items.append(meta)
    finally:
        workspace.close()
    return {"schema_version": API_SCHEMA_VERSION, "snapshots": items}


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}")
def snapshot_detail(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Return a snapshot's identity, datasets and periods."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        payload = snapshot_metadata(view)
        payload["periods"] = list(snapshot_periods(view))
        return {"schema_version": API_SCHEMA_VERSION, "snapshot": payload}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/pnl")
def pnl_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
) -> dict[str, Any]:
    """Return authoritative P&L lines."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        return {"schema_version": API_SCHEMA_VERSION, "pnl": pnl_payload(view, period)}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/variance")
def variance_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
) -> dict[str, Any]:
    """Return the budget-vs-actual variance table."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        return {"schema_version": API_SCHEMA_VERSION, "variance": variance_payload(view, period)}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/margins")
def margins_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
) -> dict[str, Any]:
    """Return the gross and operating margins."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        return {"schema_version": API_SCHEMA_VERSION, "margins": margins_payload(view, period)}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/drivers")
def drivers_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
    account: Annotated[str, Query(max_length=64)] = "operating_result",
    top_n: Annotated[int | None, Query(ge=1, le=100)] = None,
    materiality: Annotated[str | None, Query(max_length=40)] = None,
) -> dict[str, Any]:
    """Return the ranked contribution table with the signed Other row."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        try:
            payload = contributions_payload(
                view, period, account=account, top_n=top_n, materiality=materiality
            )
        except KernelError as error:
            raise ApiError(
                message=f"the ranking cannot be computed for {account!r}: {error}",
                code="E_UNSUPPORTED_SCOPE",
                status_code=422,
            ) from error
        return {"schema_version": API_SCHEMA_VERSION, "drivers": payload}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/decomposition")
def decomposition_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
    account: Annotated[str, Query(min_length=1, max_length=64)],
) -> dict[str, Any]:
    """Return the rate/volume decomposition of one leaf account."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        try:
            payload = decomposition_payload(view, period, account)
        except KernelError as error:
            raise ApiError(
                message=f"no supported decomposition exists for {account!r}: {error}",
                code="E_UNSUPPORTED_SCOPE",
                status_code=422,
            ) from error
        return {"schema_version": API_SCHEMA_VERSION, "decomposition": payload}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/data-quality")
def data_quality_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
) -> dict[str, Any]:
    """Return recorded data-quality findings."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        return {
            "schema_version": API_SCHEMA_VERSION,
            "quality": data_quality_payload(reader, view.datasets, period),
        }
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/drivers/evidence")
def contribution_evidence_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
    contribution_id: Annotated[str, Query(min_length=1, max_length=240)],
    account: Annotated[str, Query(max_length=64)] = "operating_result",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict[str, Any]:
    """Return bounded source evidence for one ranked contribution."""
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        payload = contribution_evidence_payload(
            view,
            period=period,
            account=account,
            contribution_id=contribution_id,
            page=page,
            page_size=page_size,
        )
        return {"schema_version": API_SCHEMA_VERSION, "contribution_evidence": payload}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/overview")
def overview_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str, _PERIOD],
) -> dict[str, Any]:
    """Return the executive overview KPI set."""
    workspace = registry.open(workspace_id)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        view = load_snapshot_view(reader, snapshot_id)
        _require_period(period, view)
        entries = ClaimLedger(workspace).entries()
        quality = data_quality_payload(reader, view.datasets, period)
        payload = overview_payload(
            view,
            period,
            verification_counts=verification_counts(entries, snapshot_id),
            quality_counts={
                "counts": quality["counts"],
                "counts_complete": quality["counts_complete"],
                "datasets": [
                    {
                        "dataset": row["dataset"],
                        "status": row["status"],
                        "blocked": row["blocked"],
                        "warning": row["warning"],
                        "available": row["available"],
                    }
                    for row in quality["datasets"]
                ],
            },
        )
        return {"schema_version": API_SCHEMA_VERSION, "overview": payload}
    finally:
        workspace.close()


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/evidence")
def evidence_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    config: Annotated[ApiConfig, Depends(get_config)],
    cell_key: Annotated[str, Query(min_length=1, max_length=200)],
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict[str, Any]:
    """Return bounded source evidence for one authorised model cell."""
    max_items = config.max_response_items
    if page_size > max_items:
        raise ApiError(
            message=f"page_size must not exceed {max_items}", code="E_LIMIT", status_code=422
        )
    workspace, reader = _reader(registry, workspace_id)
    try:
        view = load_snapshot_view(reader, snapshot_id)
        payload = evidence_payload(
            reader,
            snapshot_id,
            cell_key,
            page=page,
            page_size=page_size,
            datasets=view.datasets,
        )
        return {"schema_version": API_SCHEMA_VERSION, "evidence": payload}
    finally:
        workspace.close()


@router.post("/workspaces/{workspace_id}/snapshots/{snapshot_id}/recompute")
def recompute_route(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Independently recompute a persisted snapshot and classify the result."""

    def _run() -> dict[str, Any]:
        workspace: Workspace = registry.open(workspace_id)
        try:
            result = recompute_snapshot(workspace, snapshot_id)
            return {
                "snapshot_id": result.snapshot_id,
                "status": result.status.value,
                "matches": result.status is RecomputeStatus.MATCH,
                "stored_digest": result.stored_digest,
                "recomputed_digest": result.recomputed_digest,
                "model_version": result.model_version,
                "differences": [
                    {
                        "cell_key": difference.cell_key,
                        "stored": difference.stored,
                        "recomputed": difference.recomputed,
                    }
                    for difference in result.differences[:100]
                ],
                "detail": result.detail,
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "recomputation"):
        payload = _run()
    return {"schema_version": API_SCHEMA_VERSION, "recompute": payload}
