"""Workspace, import and session routes."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from starlette.concurrency import run_in_threadpool

from finagentos import __version__
from finagentos.api.config import API_PREFIX, API_SCHEMA_VERSION, ApiConfig
from finagentos.api.deps import get_config, get_guard, get_registry
from finagentos.api.errors import ApiError, ConflictError, NotFoundError, PayloadTooLargeError
from finagentos.api.schemas import ComputeRequest, DemoRequest, WorkspaceCreateRequest
from finagentos.api.security import OperationGuard, WorkspaceRegistry, safe_upload_name
from finagentos.api.services import data_quality_payload, workspace_summary
from finagentos.app.chart import ChartDefinition
from finagentos.app.compute import compute_period
from finagentos.data.workspace import Workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.demo import run_demo
from finagentos.ingest.mapping import MappingSpec, load_mapping
from finagentos.ingest.pipeline import import_source

__all__ = ["router"]

router = APIRouter(prefix=API_PREFIX)


@router.get("/session")
def session(config: Annotated[ApiConfig, Depends(get_config)]) -> dict[str, Any]:
    """Return the local request token for same-origin browser use.

    The response is readable only by a same-origin page: no CORS header is
    ever emitted, so an unrelated origin cannot read it.
    """
    return {
        "schema_version": API_SCHEMA_VERSION,
        "token": config.session_token,
        "token_header": "X-FinAgentOS-Token",
        "expires": "process",
    }


@router.get("/health")
def health(
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    config: Annotated[ApiConfig, Depends(get_config)],
) -> dict[str, Any]:
    """Return liveness, versions and the offline provider posture."""
    # Health is a liveness probe: it names providers but omits the detailed
    # live-execution limits (served by /providers) so the payload stays small
    # and free of credential-shaped substrings.
    providers = [
        {
            key: value
            for key, value in row.items()
            if key not in {"limits", "model", "endpoint_host"}
        }
        for row in _provider_rows(config)
    ]
    return {
        "schema_version": API_SCHEMA_VERSION,
        "status": "ok",
        "version": __version__,
        "workspace_root_configured": registry.root.is_dir(),
        "workspace_count": len(registry.ids()),
        "egress_policy": "loopback-only; live providers disabled",
        "providers": providers,
    }


def _provider_rows(config: ApiConfig) -> list[dict[str, Any]]:
    """Describe configured provider capabilities without exposing secrets."""
    from finagentos.agent.providers.configuration import (
        describe_live_provider,
        from_environment,
    )

    try:
        live = from_environment()
        live_error: str | None = None
    except ValueError as error:
        # A malformed live configuration is reported, never silently ignored,
        # and the credential value is not part of the message.
        live = None
        live_error = str(error)
    description = describe_live_provider(live)
    selected = description["provider_id"]

    return [
        {
            "id": "scripted",
            "label": "Scripted demonstration",
            "mode": "simulated",
            "configured": True,
            "live_compatibility_tested": False,
            "requires_egress": False,
            "note": "Deterministic scripted answers; not a language model.",
        },
        {
            "id": "ollama",
            "label": "Ollama (local)",
            "mode": "local_model",
            "configured": selected == "ollama",
            "live_compatibility_tested": False,
            "requires_egress": False,
            "note": "Adapter present; no local model was contacted in this build.",
        },
        {
            "id": "openai_compatible",
            "label": "OpenAI-compatible endpoint",
            "mode": "hosted_model",
            "configured": selected == "openai_compatible",
            "live_compatibility_tested": False,
            "requires_egress": True,
            "note": "Disabled by default; requires owner authorisation.",
        },
        {
            "id": "nebius",
            "label": "Nebius Token Factory",
            "mode": "hosted_model",
            "configured": selected == "nebius",
            "live_compatibility_tested": False,
            "requires_egress": True,
            "note": "Disabled by default; requires owner authorisation.",
        },
        {
            "id": "live_configuration",
            "label": "Live provider configuration",
            "mode": "configuration",
            "configured": bool(description["configured"]),
            "live_compatibility_tested": False,
            "requires_egress": description["egress"] == "enabled",
            "note": live_error
            or "No live provider is selected; the scripted demonstration is the only enabled mode.",
            "model": description["model"],
            "endpoint_host": description["endpoint_host"],
            "egress": description["egress"],
            "limits": description["limits"],
        },
    ]


@router.get("/providers")
def providers(config: Annotated[ApiConfig, Depends(get_config)]) -> dict[str, Any]:
    """Return provider configuration status, never a credential."""
    return {"schema_version": API_SCHEMA_VERSION, "providers": _provider_rows(config)}


@router.get("/workspaces")
def list_workspaces(
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """List every authorised workspace with bounded metadata."""
    items: list[dict[str, Any]] = []
    for workspace_id in registry.ids():
        try:
            workspace = registry.open(workspace_id, read_only=True)
        except Exception:  # pragma: no cover - a corrupt workspace is reported, not fatal
            items.append({"workspace_id": workspace_id, "status": "unreadable"})
            continue
        try:
            summary = workspace_summary(workspace)
        finally:
            workspace.close()
        summary["status"] = "ok"
        items.append(summary)
    return {"schema_version": API_SCHEMA_VERSION, "workspaces": items}


@router.post("/workspaces", status_code=201)
def create_workspace_route(
    body: WorkspaceCreateRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
    now: Annotated[str, Query(max_length=40)] = "2026-12-01T00:00:00Z",
) -> dict[str, Any]:
    """Create a workspace from an explicit chart document."""
    chart_payload = {
        "schema_version": "1.0.0",
        "name": body.name,
        "currency": body.currency,
        "fiscal_year_start_month": body.fiscal_year_start_month,
        "model_version": body.model_version,
        "periods": body.periods,
        "accounts": body.accounts,
    }
    chart = ChartDefinition.from_dict(chart_payload)
    with guard.workspace(body.workspace_id, "workspace creation"):
        registry.create(body.workspace_id, chart, now=now)
    return {"schema_version": API_SCHEMA_VERSION, "workspace_id": body.workspace_id}


@router.post("/workspaces/demo", status_code=201)
def initialize_demo(
    body: DemoRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Initialise the deterministic synthetic Northwind workspace."""
    if body.workspace_id in registry.ids():
        raise ConflictError(
            f"workspace {body.workspace_id!r} already exists", code="E_WORKSPACE_EXISTS"
        )
    path = registry.root / body.workspace_id
    with guard.workspace(body.workspace_id, "demo initialisation"):
        result = run_demo(path)
    workspace = registry.open(body.workspace_id, read_only=True)
    try:
        summary = workspace_summary(workspace)
    finally:
        workspace.close()
    return {
        "schema_version": API_SCHEMA_VERSION,
        "workspace": summary,
        "demo": {
            "snapshot_id": result.snapshot_id,
            "state_digest": result.state_digest,
            "cells": result.cell_count,
            "claims_verified": result.claims_verified,
            "claims_unsupported": result.claims_unsupported,
            "claims_unverifiable": result.claims_unverifiable,
            "recompute": result.recompute_status.value,
        },
    }


@router.get("/workspaces/{workspace_id}")
def workspace_detail(
    workspace_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Return workspace metadata, datasets and snapshots."""
    workspace = registry.open(workspace_id, read_only=True)
    try:
        summary = workspace_summary(workspace)
    finally:
        workspace.close()
    return {"schema_version": API_SCHEMA_VERSION, "workspace": summary}


@router.get("/mappings")
def list_mappings(config: Annotated[ApiConfig, Depends(get_config)]) -> dict[str, Any]:
    """List the committed import mappings (never a filesystem path)."""
    if config.mappings_dir is None or not config.mappings_dir.is_dir():
        return {"schema_version": API_SCHEMA_VERSION, "mappings": []}
    rows: list[dict[str, Any]] = []
    for path in sorted(config.mappings_dir.glob("*.json")):
        with contextlib.suppress(Exception):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                continue
            columns = payload.get("columns")
            rows.append(
                {
                    "mapping_id": path.name,
                    "kind": payload.get("kind"),
                    "format": payload.get("format"),
                    "schema_version": payload.get("schema_version"),
                    "columns": sorted(columns) if isinstance(columns, dict) else [],
                    "dimensions": sorted(payload.get("dimensions", {}))
                    if isinstance(payload.get("dimensions"), dict)
                    else [],
                }
            )
    return {"schema_version": API_SCHEMA_VERSION, "mappings": rows}


def _mapping_from_form(
    config: ApiConfig, mapping_id: str | None, mapping_json: str | None
) -> MappingSpec:
    """Resolve an import mapping from a committed id or validated JSON."""
    if (mapping_id is None) == (mapping_json is None):
        raise ApiError(
            message="provide exactly one of mapping_id or mapping_json",
            code="E_MAPPING_REQUIRED",
            status_code=422,
        )
    if mapping_id is not None:
        try:
            return load_mapping(config.mapping_path(mapping_id))
        except (ValueError, FileNotFoundError) as error:
            raise NotFoundError(str(error), code="E_UNKNOWN_MAPPING") from error
    assert mapping_json is not None
    if len(mapping_json) > 32_000:
        raise PayloadTooLargeError("the inline mapping is too large")
    try:
        payload = json.loads(mapping_json)
    except json.JSONDecodeError as error:
        raise ApiError(
            message="mapping_json is not valid JSON", code="E_INVALID_MAPPING", status_code=422
        ) from error
    if not isinstance(payload, dict):
        raise ApiError(
            message="mapping_json must be a JSON object", code="E_INVALID_MAPPING", status_code=422
        )
    return MappingSpec.from_dict(payload)


@router.post("/workspaces/{workspace_id}/imports", status_code=201)
async def upload_import(
    workspace_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
    config: Annotated[ApiConfig, Depends(get_config)],
    file: Annotated[UploadFile, File()],
    kind: Annotated[str, Form(pattern=r"^(actual|budget)$")],
    mapping_id: Annotated[str | None, Form()] = None,
    mapping_json: Annotated[str | None, Form()] = None,
    batch_id: Annotated[str | None, Form(max_length=128)] = None,
) -> dict[str, Any]:
    """Upload one CSV/XLSX source and import it through the existing pipeline."""
    mapping = _mapping_from_form(config, mapping_id, mapping_json)
    if mapping.kind != kind:
        raise ApiError(
            message=f"mapping declares kind {mapping.kind!r} but the import is {kind!r}",
            code="E_MAPPING_KIND",
            status_code=422,
        )
    safe = safe_upload_name(file.filename or "")
    paths = registry.paths(workspace_id)
    buffer = io.BytesIO()
    measured = 0
    while chunk := await file.read(1024 * 1024):
        measured += len(chunk)
        if measured > config.max_upload_bytes:
            raise PayloadTooLargeError(
                f"the upload exceeds the {config.max_upload_bytes}-byte local limit"
            )
        buffer.write(chunk)
    if measured == 0:
        raise ApiError(message="the upload is empty", code="E_EMPTY_UPLOAD", status_code=422)
    import hashlib

    digest = hashlib.sha256(buffer.getvalue()).hexdigest()
    target = paths.uploads / f"{digest[:12]}-{safe}"
    target.write_bytes(buffer.getvalue())

    def _run() -> dict[str, Any]:
        workspace = registry.open(workspace_id)
        try:
            from finagentos.data.reader import WorkspaceReader

            reader = WorkspaceReader(workspace)
            writer = WorkspaceWriter(workspace)
            resolved_batch = batch_id or f"{kind}-{digest[:12]}"
            outcome = import_source(
                reader,
                writer,
                target,
                mapping,
                batch_id=resolved_batch,
                actor="api",
                now="2026-12-01T00:00:00Z",
            )
            summary = outcome.report.summary()
            quality = data_quality_payload(
                reader,
                {kind: resolved_batch} if outcome.committed else {},
                period=_first_period(reader, resolved_batch) or "1970-01",
            )
            return {
                "batch_id": None if outcome.batch is None else outcome.batch.id,
                "kind": kind,
                "committed": outcome.committed,
                "rows_written": outcome.rows_written,
                "source_sha256": digest,
                "mapping_digest": mapping.digest(),
                "quality": {str(key): value for key, value in summary.items()},
                "stored_quality": quality if outcome.committed else None,
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "import"):
        result = await run_in_threadpool(_run)
    return {"schema_version": API_SCHEMA_VERSION, "import": result}


def _first_period(reader: Any, batch_id: str) -> str | None:
    """Return a batch's first stored period, for a bounded quality sample."""
    with contextlib.suppress(Exception):
        for row in reader.import_rows(batch_id):
            return str(row.period_id)
    return None


@router.get("/workspaces/{workspace_id}/imports/{batch_id}/quality")
def import_quality(
    workspace_id: str,
    batch_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    period: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> dict[str, Any]:
    """Return the recorded quality findings of one stored import batch."""
    workspace = registry.open(workspace_id, read_only=True)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        batch = reader.batch(batch_id)
        if batch is None:
            raise NotFoundError(f"import batch {batch_id!r} does not exist")
        selected = _first_period(reader, batch_id) or period or "1970-01"
        payload = data_quality_payload(reader, {batch.kind: batch.id}, period=period or selected)
        payload["batch_id"] = batch.id
        payload["source_sha256"] = batch.source_sha256
        return {"schema_version": API_SCHEMA_VERSION, "quality": payload}
    finally:
        workspace.close()


@router.post("/workspaces/{workspace_id}/compute", status_code=201)
def compute_route(
    workspace_id: str,
    body: ComputeRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Compute and persist one period from an explicit dataset selection."""

    def _run() -> dict[str, Any]:
        workspace: Workspace = registry.open(workspace_id)
        try:
            computed = compute_period(
                workspace,
                period=body.period,
                dataset_batches={"actual": body.actual_batch, "budget": body.budget_batch},
                actor="api",
                now="2026-12-01T00:00:00Z",
                snapshot_id=body.snapshot_id,
                comparison_basis=body.comparison_basis,
            )
            return {
                "snapshot_id": computed.snapshot_id,
                "created": computed.created,
                "state_digest": computed.storage_digest,
                "kernel_digest": computed.kernel_digest,
                "input_digest": computed.input_digest,
                "model_version": computed.snapshot.model_version,
                "cells": len(computed.cells),
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "computation"):
        payload = _run()
    return {"schema_version": API_SCHEMA_VERSION, **payload}


def _workspace_root_for(path: Path) -> str:
    """Return a stable display form of the configured root (no username)."""
    return path.name
