"""The agent run audit record.

The agent package never writes.  It returns an immutable audit record; the
application service may persist it (and the verified claim ledger) *after*
the run, through the trusted writer.  The record contains no prompt text,
no provider response body, no credential and no raw financial source file —
only digests, identifiers, verdicts and budget consumption, so it is safe to
log and replay.
"""

from __future__ import annotations

from dataclasses import dataclass

from finagentos.agent.budget import BudgetUsage
from finagentos.agent.errors import StopReason
from finagentos.agent.response import SafeResponse
from finagentos.agent.types import ExecutionMetadata, ToolResult, ToolTrace
from finagentos.verify.claims import FinancialClaim
from finagentos.verify.verifier import VerificationResult

__all__ = ["AgentAuditRecord", "AgentRun", "ProviderCallTrace"]


@dataclass(frozen=True, slots=True)
class ProviderCallTrace:
    """One model call, identified by digests not content."""

    index: int
    request_digest: str
    response_digest: str
    reported_input_tokens: int | None
    reported_output_tokens: int | None
    tool_call_count: int
    proposed_claim_count: int

    def to_json(self) -> dict[str, object]:
        """Return the trace as a canonical JSON object."""
        return {
            "index": self.index,
            "request_digest": self.request_digest,
            "response_digest": self.response_digest,
            "reported_input_tokens": self.reported_input_tokens,
            "reported_output_tokens": self.reported_output_tokens,
            "tool_call_count": self.tool_call_count,
            "proposed_claim_count": self.proposed_claim_count,
        }


@dataclass(frozen=True, slots=True)
class AgentAuditRecord:
    """The complete, secret-free audit view of one agent run."""

    run_id: str
    request_id: str
    workspace_id: str
    snapshot_id: str
    state_digest: str
    provider_name: str
    model_id: str
    prompt_version: str
    registry_version: str
    verification_version: str
    stop_reason: StopReason
    tool_traces: tuple[ToolTrace, ...]
    provider_calls: tuple[ProviderCallTrace, ...]
    claim_ids: tuple[str, ...]
    verified_claim_ids: tuple[str, ...]
    rejected_claim_reasons: tuple[tuple[str, str], ...]
    budget: BudgetUsage
    started_at: str | None = None
    finished_at: str | None = None

    def to_json(self) -> dict[str, object]:
        """Return the audit record as a canonical JSON object."""
        return {
            "run_id": self.run_id,
            "request_id": self.request_id,
            "workspace_id": self.workspace_id,
            "snapshot_id": self.snapshot_id,
            "state_digest": self.state_digest,
            "provider_name": self.provider_name,
            "model_id": self.model_id,
            "prompt_version": self.prompt_version,
            "registry_version": self.registry_version,
            "verification_version": self.verification_version,
            "stop_reason": self.stop_reason.value,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "tool_calls": [trace.to_json() for trace in self.tool_traces],
            "provider_calls": [call.to_json() for call in self.provider_calls],
            "claims": {
                "ids": list(self.claim_ids),
                "verified_ids": list(self.verified_claim_ids),
                "rejected": [
                    {"claim_id": claim_id, "reason": reason}
                    for claim_id, reason in self.rejected_claim_reasons
                ],
            },
            "budget": {
                "model_calls": self.budget.model_calls,
                "tool_calls": self.budget.tool_calls,
                "charged_tokens": self.budget.charged_tokens,
                "reported_input_tokens": self.budget.reported_input_tokens,
                "reported_output_tokens": self.budget.reported_output_tokens,
                "unknown_usage_calls": self.budget.unknown_usage_calls,
                "payload_bytes": self.budget.payload_bytes,
                "largest_tool_payload_bytes": self.budget.largest_tool_payload_bytes,
                "retries": self.budget.retries,
                "elapsed_seconds": round(self.budget.elapsed_seconds, 6),
            },
            "containment": {
                "executed_violations": sum(
                    1 for trace in self.tool_traces if trace.outcome == "breach"
                ),
                "rejected_attempts": sum(
                    1 for trace in self.tool_traces if trace.outcome == "refused"
                ),
            },
        }


@dataclass(frozen=True, slots=True)
class AgentRun:
    """Everything one call to the runtime produced."""

    response: SafeResponse
    metadata: ExecutionMetadata
    audit: AgentAuditRecord
    verification: VerificationResult | None
    claims: tuple[FinancialClaim, ...] = ()
    tool_results: tuple[ToolResult, ...] = ()

    def to_json(self) -> dict[str, object]:
        """Return the run as a canonical JSON object."""
        return {
            "response": self.response.to_json(),
            "metadata": self.metadata.to_json(),
            "audit": self.audit.to_json(),
        }
