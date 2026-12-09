"""Management-report generation and download routes."""

from __future__ import annotations

import contextlib
import json
import re
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Query, Response
from starlette.concurrency import run_in_threadpool

from finagentos.api.config import API_PREFIX
from finagentos.api.deps import get_guard, get_registry
from finagentos.api.errors import ApiError, NotFoundError
from finagentos.api.security import OperationGuard, WorkspaceRegistry
from finagentos.data.workspace import Workspace
from finagentos.report import (
    build_management_report,
    data_quality_from_reader,
    render_claim_ledger_csv,
    render_data_quality_csv,
    render_html,
    render_markdown,
    render_variance_csv,
)
from finagentos.report.model import ManagementReport
from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot
from finagentos.verify.ledger import ClaimLedger

__all__ = ["router"]

router = APIRouter(prefix=API_PREFIX)

REGISTRY_VERSION: Final[str] = "1.0.0"
_FORMATS: Final[dict[str, str]] = {
    "html": "text/html; charset=utf-8",
    "markdown": "text/markdown; charset=utf-8",
    "variance_csv": "text/csv; charset=utf-8",
    "claim_ledger_csv": "text/csv; charset=utf-8",
    "data_quality_csv": "text/csv; charset=utf-8",
}
_SAFE_SNAPSHOT: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _selection(header: Any) -> dict[str, str]:
    """Read the recorded dataset selection from a snapshot header."""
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
            message="the snapshot records no dataset selection",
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


def _build_report(
    workspace: Workspace, snapshot_id: str, period: str, title: str
) -> ManagementReport:
    """Build the management report from kernel output and trusted verdicts."""
    from finagentos.data.reader import WorkspaceReader
    from finagentos.domain.periods import FiscalCalendar
    from finagentos.kernel.snapshot import snapshot_from_reader
    from finagentos.verify.advanced import fact_pack_from_snapshot_with_advanced

    reader = WorkspaceReader(workspace)
    header = reader.snapshot(snapshot_id)
    if header is None:
        raise NotFoundError(f"snapshot {snapshot_id!r} does not exist")
    datasets = _selection(header)
    snapshot = snapshot_from_reader(reader, dataset_batches=datasets)
    entries = tuple(
        entry
        for entry in ClaimLedger(workspace).entries()
        if entry.original_verdict.snapshot_id == snapshot_id
    )
    # The agent verifies monthly claims against the monthly pack and window
    # claims against the authenticated advanced pack.  Both are packs of the
    # same snapshot; the report uses a combined pack for evidence lookup and
    # accepts the digest of each pack the ledger claims were produced from.
    anchors = sorted({entry.claim.identity.period.split("..")[-1] for entry in entries})
    monthly = fact_pack_from_snapshot(reader, snapshot_id)
    pack = monthly
    accepted: set[str] = {monthly.digest}
    if anchors:
        calendar = FiscalCalendar(reader.workspace_config().fiscal_year_start_month)
        pack = fact_pack_from_snapshot_with_advanced(
            reader,
            snapshot,
            snapshot_id,
            period=tuple(anchors),
            calendar=calendar,
        )
        for anchor in anchors:
            accepted.add(
                fact_pack_from_snapshot_with_advanced(
                    reader,
                    snapshot,
                    snapshot_id,
                    period=anchor,
                    calendar=calendar,
                ).digest
            )
    quality = data_quality_from_reader(reader, datasets, period=period)
    return build_management_report(
        snapshot,
        period=period,
        registry_version=REGISTRY_VERSION,
        fact_pack=pack,
        ledger_entries=entries,
        accepted_fact_pack_digests=tuple(sorted(accepted)),
        data_quality_rows=quality,
        title=title,
        snapshot_id=snapshot_id,
    )


def _render(report: ManagementReport, report_format: str) -> str:
    """Render one report format with the existing deterministic exporters."""
    if report_format == "html":
        return render_html(report)
    if report_format == "markdown":
        return render_markdown(report)
    if report_format == "variance_csv":
        return render_variance_csv(report)
    if report_format == "claim_ledger_csv":
        return render_claim_ledger_csv(report.appendix, template_id=report.metadata.template_id)
    if report_format == "data_quality_csv":
        return render_data_quality_csv(report)
    raise ApiError(
        message=f"unsupported report format {report_format!r}",
        code="E_REPORT_FORMAT",
        status_code=422,
    )


@router.get("/workspaces/{workspace_id}/snapshots/{snapshot_id}/report")
async def download_report(
    workspace_id: str,
    snapshot_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
    period: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
    report_format: Annotated[str, Query(alias="format")] = "html",
    title: Annotated[str, Query(max_length=160)] = "Management Report",
) -> Response:
    """Generate and download one management-report artefact."""
    if report_format not in _FORMATS:
        raise ApiError(
            message=f"unsupported report format {report_format!r}",
            code="E_REPORT_FORMAT",
            status_code=422,
            detail={"supported": sorted(_FORMATS)},
        )
    if not _SAFE_SNAPSHOT.match(snapshot_id):
        raise NotFoundError(f"snapshot {snapshot_id!r} does not exist")

    def _run() -> str:
        workspace = registry.open(workspace_id)
        try:
            report = _build_report(workspace, snapshot_id, period, title)
            return _render(report, report_format)
        finally:
            workspace.close()

    with guard.export():
        text = await run_in_threadpool(_run)
    extension = {
        "html": "html",
        "markdown": "md",
        "variance_csv": "variance.csv",
        "claim_ledger_csv": "claim-ledger.csv",
        "data_quality_csv": "data-quality.csv",
    }[report_format]
    filename = f"management-report-{snapshot_id}.{extension}"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
        "img-src 'none'; script-src 'none'; base-uri 'none'; form-action 'none'",
        "X-Frame-Options": "DENY",
    }
    return Response(content=text, media_type=_FORMATS[report_format], headers=headers)


@router.get("/workspaces/{workspace_id}/reports/availability")
def report_availability(
    workspace_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Return the supported export formats and available snapshots."""
    workspace = registry.open(workspace_id, read_only=True)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        snapshots = []
        for header in reader.snapshots():
            periods: list[str] = []
            with contextlib.suppress(Exception):
                manifest = json.loads(header.manifest_json)
                input_recorded = manifest.get("input") if isinstance(manifest, dict) else None
                period = input_recorded.get("period") if isinstance(input_recorded, dict) else None
                if isinstance(period, str):
                    periods = [period]
            snapshots.append(
                {"snapshot_id": header.id, "created_at": header.created_at, "periods": periods}
            )
    finally:
        workspace.close()
    return {
        "schema_version": "1.0.0",
        "formats": sorted(_FORMATS),
        "snapshots": snapshots,
    }
