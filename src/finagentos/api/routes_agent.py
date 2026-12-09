"""Bounded agent execution, audit and claim-verification routes."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from starlette.concurrency import run_in_threadpool

from finagentos.agent.providers.fake import ScriptedProvider
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest
from finagentos.api.config import API_PREFIX, API_SCHEMA_VERSION, ApiConfig
from finagentos.api.deps import get_config, get_guard, get_registry
from finagentos.api.errors import ApiError, NotFoundError, UnsupportedOperationError
from finagentos.api.schemas import AgentRunRequest, ClaimVerifyRequest, ReviewRequest
from finagentos.api.security import OperationGuard, WorkspaceRegistry
from finagentos.api.services import account_names, claims_payload
from finagentos.app.agent_service import (
    build_agent_session,
    open_agent_context,
    persist_agent_run,
)
from finagentos.data.workspace import Workspace
from finagentos.demo.agent_demo import script_for_question, scripted_questions
from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot
from finagentos.verify.ledger import ClaimLedger
from finagentos.verify.review import ReviewDecision
from finagentos.verify.verifier import verify_claim_payloads_authenticated

__all__ = ["router"]

router = APIRouter(prefix=API_PREFIX)

REGISTRY_VERSION = "1.0.0"
_NOW = "2026-12-01T00:00:00Z"


def _fixed_clock() -> float:
    """Return a deterministic clock reading for the scripted API provider."""
    return 0


def _provider_status(provider: str) -> dict[str, Any]:
    """Describe a requested provider without contacting it."""
    if provider == "scripted":
        return {
            "id": "scripted",
            "mode": "simulated",
            "label": "Scripted demonstration (not a language model)",
            "configured": True,
            "live_compatibility_tested": False,
        }
    return {
        "id": provider,
        "mode": "hosted_model" if provider != "ollama" else "local_model",
        "label": provider,
        "configured": False,
        "requires_egress": provider != "ollama",
        "live_compatibility_tested": False,
    }


@router.get("/agent/questions")
def agent_questions() -> dict[str, Any]:
    """Return the seven documented scripted questions."""
    return {
        "schema_version": API_SCHEMA_VERSION,
        "provider": "scripted-fake (simulated; not a real model)",
        "questions": list(scripted_questions()),
        "unsupported_question_policy": "An unmatched question is refused transparently; "
        "the scripted provider does not understand arbitrary questions.",
    }


def _run_agent(
    root: Path,
    *,
    question: str,
    snapshot_id: str,
    period: str | None,
    script: list[Any],
    provider_name: str,
    model_id: str,
    session_id: str,
) -> dict[str, Any]:
    """Run one scripted, bounded agent session against a verified snapshot."""
    with open_agent_context(root, snapshot_id, period=period) as context:
        session = build_agent_session(
            context,
            session_id=session_id,
            provider_name=provider_name,
            model_id=model_id,
        )
        provider = ScriptedProvider(script)
        run = AgentRuntime().run(
            AgentRequest(f"request-{session_id}", AgentQuestion(question)),
            session,
            context,
            provider,
            clock=_fixed_clock,
            started_at=_NOW,
            finished_at=_NOW,
        )
    persist_agent_run(root, run, actor="api", now=_NOW)
    audit = run.audit.to_json()
    return {
        "run_id": run.audit.run_id,
        "session_id": session_id,
        "question": question,
        "snapshot_id": snapshot_id,
        "period": period,
        "provider": _provider_status("scripted"),
        "stop_reason": run.response.status.value,
        "response": run.response.to_json(),
        "tool_results": [
            {
                "call_id": result.call_id,
                "name": result.name,
                "version": result.version,
                "status": result.status.value,
                "payload_bytes": result.payload_bytes,
                "complete": result.complete,
                "omitted_records": result.omitted_records,
                "error_code": result.error_code,
            }
            for result in run.tool_results
        ],
        "audit": audit,
        "budget": audit["budget"],
    }


@router.post("/workspaces/{workspace_id}/agent/runs", status_code=201)
async def start_agent_run(
    workspace_id: str,
    body: AgentRunRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
    config: Annotated[ApiConfig, Depends(get_config)],
) -> dict[str, Any]:
    """Run one bounded financial question in an authorised snapshot."""
    if body.provider != "scripted":
        raise UnsupportedOperationError(
            "live provider execution is disabled in this local build; no network "
            "request was made. Configure and authorise a provider for a controlled test.",
            code="E_LIVE_PROVIDER_DISABLED",
        )
    match = script_for_question(body.question)
    if match is None:
        raise ApiError(
            message="the scripted provider does not understand this question; choose one "
            "of the documented simulated questions",
            code="E_SCRIPTED_QUESTION_UNSUPPORTED",
            status_code=409,
            detail={"provider": "scripted", "suggestions": list(scripted_questions())},
        )
    key, _scripted, script, _calls = match
    root = registry.paths(workspace_id).directory
    session_id = f"api-{key}"
    with guard.agent():
        payload = await run_in_threadpool(
            _run_agent,
            root,
            question=body.question,
            snapshot_id=body.snapshot_id,
            period=body.period,
            script=script,
            provider_name="scripted-fake",
            model_id="fake-model",
            session_id=session_id,
        )
    return {"schema_version": API_SCHEMA_VERSION, **payload}


def _audit_files(root: Path, limit: int) -> list[Path]:
    """Return the newest audit files, bounded."""
    directory = root / "logs" / "agent-runs"
    if not directory.is_dir():
        return []
    files = [path for path in directory.glob("*.json") if path.is_file()]
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return files[:limit]


def _redact(value: Any) -> Any:
    """Defensively remove credential-shaped keys from a stored record."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(
                marker in lowered
                for marker in ("token", "api_key", "apikey", "authorization", "password", "secret")
            ):
                cleaned[str(key)] = "[redacted]"
            else:
                cleaned[str(key)] = _redact(item)
        return cleaned
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


@router.get("/workspaces/{workspace_id}/agent/runs")
def list_agent_runs(
    workspace_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    config: Annotated[ApiConfig, Depends(get_config)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict[str, Any]:
    """Return bounded, redacted audit records of past agent runs."""
    root = registry.paths(workspace_id).directory
    bounded = min(limit, config.max_agent_runs_retained)
    rows: list[dict[str, Any]] = []
    for path in _audit_files(root, bounded):
        with contextlib.suppress(Exception):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                rows.append(_redact(payload))
    return {"schema_version": API_SCHEMA_VERSION, "runs": rows}


@router.get("/workspaces/{workspace_id}/agent/runs/{run_id}")
def agent_run_detail(
    workspace_id: str,
    run_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Return one stored agent audit record."""
    if not run_id.startswith("run-") or not run_id[4:].isalnum():
        raise NotFoundError(f"agent run {run_id!r} does not exist", code="E_UNKNOWN_RUN")
    root = registry.paths(workspace_id).directory
    path = root / "logs" / "agent-runs" / f"{run_id}.json"
    resolved = path.resolve()
    if (root / "logs" / "agent-runs").resolve() not in resolved.parents or not resolved.is_file():
        raise NotFoundError(f"agent run {run_id!r} does not exist", code="E_UNKNOWN_RUN")
    return {
        "schema_version": API_SCHEMA_VERSION,
        "run": _redact(json.loads(resolved.read_text(encoding="utf-8"))),
    }


@router.post("/workspaces/{workspace_id}/agent/runs/{run_id}/cancel")
def cancel_agent_run(workspace_id: str, run_id: str) -> dict[str, Any]:
    """Report honestly that synchronous runs cannot be cancelled."""
    raise UnsupportedOperationError(
        "agent runs execute synchronously and boundedly; a run cannot be cancelled "
        "after it has started. No asynchronous job system is implemented.",
        code="E_CANCEL_UNSUPPORTED",
    )


def _ledger(registry: WorkspaceRegistry, workspace_id: str) -> tuple[Workspace, ClaimLedger]:
    """Open a read-write workspace and its ledger (writes only on review)."""
    workspace = registry.open(workspace_id)
    return workspace, ClaimLedger(workspace)


@router.get("/workspaces/{workspace_id}/claims")
def list_claims(
    workspace_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    status: Annotated[str | None, Query(max_length=32)] = None,
    snapshot_id: Annotated[str | None, Query(max_length=128)] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    """Return durable claim-ledger entries, filterable and bounded."""
    workspace, ledger = _ledger(registry, workspace_id)
    try:
        from finagentos.data.reader import WorkspaceReader

        entries = ledger.entries()
        names = account_names(WorkspaceReader(workspace))
        rows = claims_payload(entries, names)
    finally:
        workspace.close()
    counts: dict[str, int] = {}
    scoped = [row for row in rows if snapshot_id is None or row["snapshot_id"] == snapshot_id]
    for row in scoped:
        counts[row["effective_status"]] = counts.get(row["effective_status"], 0) + 1
    needles = search.strip().lower() if search else None
    filtered = [
        row
        for row in scoped
        if (status is None or row["effective_status"] == status)
        and (
            needles is None
            or needles in row["text"].lower()
            or needles in row["claim_id"].lower()
            or needles
            in ("" if row["verified_statement"] is None else row["verified_statement"].lower())
        )
    ]
    return {
        "schema_version": API_SCHEMA_VERSION,
        "counts": counts,
        "total": len(scoped),
        "claims": filtered[:limit],
        "truncated": len(filtered) > limit,
    }


@router.get("/workspaces/{workspace_id}/claims/{claim_id}")
def claim_detail(
    workspace_id: str,
    claim_id: str,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Return one durable ledger entry with its reviewer history."""
    workspace, ledger = _ledger(registry, workspace_id)
    try:
        entries = (ledger.entry(claim_id),)
        from finagentos.data.reader import WorkspaceReader

        rows = claims_payload(entries, account_names(WorkspaceReader(workspace)))
    finally:
        workspace.close()
    return {"schema_version": API_SCHEMA_VERSION, "claim": rows[0]}


@router.post("/workspaces/{workspace_id}/claims/{claim_id}/reviews", status_code=201)
def review_claim(
    workspace_id: str,
    claim_id: str,
    body: ReviewRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
    guard: Annotated[OperationGuard, Depends(get_guard)],
) -> dict[str, Any]:
    """Append a human annotation or rejection; never produce `verified`."""
    decision = ReviewDecision.ANNOTATE if body.decision == "annotate" else ReviewDecision.REJECT

    def _run() -> dict[str, Any]:
        workspace, ledger = _ledger(registry, workspace_id)
        try:
            current = ledger.entry(claim_id)
            review_id = f"api-review-{claim_id}-{len(current.reviews) + 1}"
            entry = ledger.record_review(
                claim_id,
                decision,
                body.reason,
                review_id=review_id,
                reviewer=body.reviewer,
                actor="api",
                now=_NOW,
            )
            return {
                "claim_id": entry.claim.claim_id,
                "decision": decision.value,
                "effective_status": entry.effective_status.value,
                "original_status": entry.original_verdict.status.value,
                "review_id": review_id,
            }
        finally:
            workspace.close()

    with guard.workspace(workspace_id, "review"):
        payload = _run()
    return {"schema_version": API_SCHEMA_VERSION, "review": payload}


@router.post("/workspaces/{workspace_id}/claims/verify")
def verify_claims_route(
    workspace_id: str,
    body: ClaimVerifyRequest,
    registry: Annotated[WorkspaceRegistry, Depends(get_registry)],
) -> dict[str, Any]:
    """Verify typed claim payloads against a persisted, authenticated snapshot."""
    workspace = registry.open(workspace_id)
    try:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        if reader.snapshot(body.snapshot_id) is None:
            raise NotFoundError(f"snapshot {body.snapshot_id!r} does not exist")
        pack = fact_pack_from_snapshot(reader, body.snapshot_id)
        result = verify_claim_payloads_authenticated(
            body.claims, pack, registry_version=REGISTRY_VERSION
        )
    finally:
        workspace.close()
    return {
        "schema_version": API_SCHEMA_VERSION,
        "verification": {
            "snapshot_id": result.snapshot_id,
            "fact_pack_digest": result.fact_pack_digest,
            "authenticated": result.is_authenticated,
            "verified_count": result.verified_count,
            "verdicts": [
                {
                    "claim_id": verdict.claim_id,
                    "status": verdict.status.value,
                    "reasons": [reason.value for reason in verdict.reasons],
                }
                for verdict in result.verdicts
            ],
        },
    }
