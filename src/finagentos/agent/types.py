"""Typed agent-runtime values.

These are the domain types of the B10 runtime: a request, the *bound*
financial scope, provider-neutral tool calls and results, the run's execution
metadata and the audit record.  Authoritative money never appears here as a
binary float: tool payloads carry canonical decimal strings copied from the
kernel, and a claim value is a :class:`decimal.Decimal` owned by
``finagentos.verify``.

A model can propose tool calls and claims.  It cannot construct or mutate a
:class:`FinancialScope`: the scope is supplied by the trusted application
service before the provider is called, and the runtime refuses a context that
does not match it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from finagentos.agent.budget import BudgetLimits, BudgetUsage
from finagentos.agent.errors import AgentRequestError, StopReason
from finagentos.domain.serialization import canonical_json

__all__ = [
    "AgentQuestion",
    "AgentRequest",
    "AgentSession",
    "ExecutionMetadata",
    "FinancialScope",
    "ToolCall",
    "ToolResult",
    "ToolResultStatus",
    "ToolTrace",
    "validate_request_id",
]

_MAX_QUESTION_CHARS: Final[int] = 4_000
_MAX_TOOL_ARGUMENT_BYTES: Final[int] = 8 * 1024
_MAX_CALL_ID_CHARS: Final[int] = 200
_HEX_DIGEST: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_SAFE_TOKEN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9_.:-]{1,160}$")


def validate_request_id(value: str) -> str:
    """Validate a caller-supplied request/session identifier.

    Raises:
        AgentRequestError: the identifier is empty, too long or not a safe token.
    """
    if not isinstance(value, str) or not value:
        raise AgentRequestError("request id must be a non-empty string")
    if len(value) > 128 or not _SAFE_TOKEN.match(value):
        raise AgentRequestError("request id must be 1-128 characters of [A-Za-z0-9_.:-]")
    return value


@dataclass(frozen=True, slots=True)
class AgentQuestion:
    """A user financial question, bounded in size and never an instruction."""

    text: str

    def __post_init__(self) -> None:
        """Validate the question's shape."""
        if not isinstance(self.text, str) or not self.text.strip():
            raise AgentRequestError("the question must be a non-empty string")
        if len(self.text) > _MAX_QUESTION_CHARS:
            raise AgentRequestError(
                f"the question exceeds the {_MAX_QUESTION_CHARS}-character limit"
            )
        if "\x00" in self.text:
            raise AgentRequestError("the question contains a NUL character")


@dataclass(frozen=True, slots=True)
class FinancialScope:
    """The trusted financial context an agent session is bound to.

    Constructed by the application service after it has verified the
    snapshot's stored digest.  ``state_digest`` is the digest the context
    must reproduce; a mismatch aborts the run before any financial value is
    exposed.
    """

    workspace_id: str
    snapshot_id: str
    state_digest: str
    period: str
    comparison_basis: str
    currency: str
    allowed_periods: tuple[str, ...] = ()
    permitted_tools: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate every binding field."""
        for name, value in (
            ("workspace id", self.workspace_id),
            ("snapshot id", self.snapshot_id),
            ("period", self.period),
        ):
            if not isinstance(value, str) or not value:
                raise AgentRequestError(f"{name} must be a non-empty string")
        if not isinstance(self.state_digest, str) or not _HEX_DIGEST.match(self.state_digest):
            raise AgentRequestError("state digest must be a lowercase SHA-256 hex digest")
        if not isinstance(self.currency, str) or not re.match(r"^[A-Z]{3}$", self.currency):
            raise AgentRequestError("currency must be a three-letter uppercase ISO code")
        if not isinstance(self.comparison_basis, str) or not self.comparison_basis:
            raise AgentRequestError("comparison basis must be a non-empty string")
        for period in self.allowed_periods:
            if not isinstance(period, str) or not re.match(r"^\d{4}-\d{2}$", period):
                raise AgentRequestError("allowed periods must be YYYY-MM keys")
        if self.period not in self.allowed_periods and self.allowed_periods:
            raise AgentRequestError("the bound period must be one of the allowed periods")
        for name in self.permitted_tools:
            if not _SAFE_TOKEN.match(name):
                raise AgentRequestError("permitted tool names must be safe tokens")
        if len(set(self.permitted_tools)) != len(self.permitted_tools):
            raise AgentRequestError("permitted tool names must be unique")


@dataclass(frozen=True, slots=True)
class AgentSession:
    """The immutable session handed to the runtime by the application.

    The provider and the model never construct this object, so they cannot
    widen the tool set, change the workspace or move the snapshot.
    """

    session_id: str
    scope: FinancialScope
    provider_name: str
    model_id: str
    prompt_version: str = "1.0.0"
    limits: BudgetLimits = field(default_factory=BudgetLimits)
    external_egress_enabled: bool = False

    def __post_init__(self) -> None:
        """Validate session identifiers and the egress posture."""
        validate_request_id(self.session_id)
        for name, value in (
            ("provider name", self.provider_name),
            ("model id", self.model_id),
            ("prompt version", self.prompt_version),
        ):
            if not isinstance(value, str) or not value:
                raise AgentRequestError(f"{name} must be a non-empty string")
        if not isinstance(self.scope, FinancialScope):
            raise AgentRequestError("session scope must be a FinancialScope")
        if not isinstance(self.limits, BudgetLimits):
            raise AgentRequestError("session limits must be BudgetLimits")
        if not isinstance(self.external_egress_enabled, bool):
            raise AgentRequestError("external egress flag must be a boolean")


@dataclass(frozen=True, slots=True)
class AgentRequest:
    """One user request to the agent runtime."""

    request_id: str
    question: AgentQuestion

    def __post_init__(self) -> None:
        """Validate the request identifier and question type."""
        validate_request_id(self.request_id)
        if not isinstance(self.question, AgentQuestion):
            raise AgentRequestError("request question must be an AgentQuestion")


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool call proposed by the model.

    The call is a *proposal*.  Only the registry validates it and only the
    runtime executes it; ``arguments`` is never evaluated or interpolated
    into SQL, a path or a shell command.
    """

    call_id: str
    name: str
    arguments: dict[str, object]

    def __post_init__(self) -> None:
        """Validate the call's shape (not its tool-specific arguments)."""
        if not isinstance(self.call_id, str) or not self.call_id:
            raise AgentRequestError("tool call id must be a non-empty string")
        if len(self.call_id) > _MAX_CALL_ID_CHARS:
            raise AgentRequestError("tool call id is too long")
        if not isinstance(self.name, str) or not _SAFE_TOKEN.match(self.name):
            raise AgentRequestError("tool name must be a safe token")
        if not isinstance(self.arguments, dict):
            raise AgentRequestError("tool arguments must be an object")
        try:
            size = len(canonical_json(self.arguments).encode("utf-8"))
        except (TypeError, ValueError) as error:
            raise AgentRequestError("tool arguments are not canonical JSON") from error
        if size > _MAX_TOOL_ARGUMENT_BYTES:
            raise AgentRequestError(
                f"tool arguments exceed the {_MAX_TOOL_ARGUMENT_BYTES}-byte limit"
            )

    @property
    def argument_bytes(self) -> int:
        """Return the canonical size of the arguments."""
        return len(canonical_json(self.arguments).encode("utf-8"))


class ToolResultStatus(StrEnum):
    """Whether a tool call executed or was refused."""

    OK = "ok"
    REJECTED = "rejected"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class ToolResult:
    """A bounded tool response or a structured refusal.

    ``payload`` is JSON-serialisable canonical data; every monetary value in
    it is a canonical decimal string copied from kernel output.  A refusal
    carries ``error_code`` and no financial payload.
    """

    call_id: str
    name: str
    version: str
    status: ToolResultStatus
    payload: dict[str, object]
    payload_bytes: int
    omitted_records: int = 0
    complete: bool = True
    error_code: str | None = None
    error_message: str | None = None

    def __post_init__(self) -> None:
        """Validate the result's consistency."""
        if not isinstance(self.call_id, str) or not self.call_id:
            raise AgentRequestError("tool result call id must be a non-empty string")
        if not isinstance(self.name, str) or not self.name:
            raise AgentRequestError("tool result name must be a non-empty string")
        if not isinstance(self.version, str) or not self.version:
            raise AgentRequestError("tool result version must be a non-empty string")
        if not isinstance(self.status, ToolResultStatus):
            raise AgentRequestError("tool result status must be a ToolResultStatus")
        if not isinstance(self.payload, dict):
            raise AgentRequestError("tool result payload must be an object")
        if self.status is ToolResultStatus.REJECTED and not self.error_code:
            raise AgentRequestError("a rejected tool result requires an error code")
        if self.status is ToolResultStatus.OK and self.error_code is not None:
            raise AgentRequestError("an executed tool result must not carry an error code")

    def to_message_content(self) -> dict[str, object]:
        """Return the JSON object shown to the model for this result."""
        content: dict[str, object] = {
            "tool": self.name,
            "version": self.version,
            "status": self.status.value,
            "complete": self.complete,
            "payload": self.payload,
        }
        if self.omitted_records:
            content["omitted_records"] = self.omitted_records
        if self.error_code is not None:
            content["error"] = {"code": self.error_code, "message": self.error_message}
        return content


@dataclass(frozen=True, slots=True)
class ToolTrace:
    """The audit view of one tool interaction."""

    call_id: str
    name: str
    version: str
    outcome: str
    argument_digest: str
    result_bytes: int
    error_code: str | None = None

    def to_json(self) -> dict[str, object]:
        """Return the trace as a canonical JSON object."""
        return {
            "call_id": self.call_id,
            "name": self.name,
            "version": self.version,
            "outcome": self.outcome,
            "argument_digest": self.argument_digest,
            "result_bytes": self.result_bytes,
            "error_code": self.error_code,
        }


@dataclass(frozen=True, slots=True)
class ExecutionMetadata:
    """What the run actually executed, for the audit record.

    Timestamps are recorded only when the caller supplies them and are never
    an input to a financial calculation or digest.
    """

    request_id: str
    session_id: str
    provider_name: str
    model_id: str
    prompt_version: str
    registry_version: str
    verification_version: str
    stop_reason: StopReason
    budget: BudgetUsage
    started_at: str | None = None
    finished_at: str | None = None
    detail: str | None = None
    budget_dimension: str | None = None
    finalization_reason: str | None = None

    def to_json(self) -> dict[str, object]:
        """Return the metadata as a canonical JSON object."""
        return {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "provider_name": self.provider_name,
            "model_id": self.model_id,
            "prompt_version": self.prompt_version,
            "registry_version": self.registry_version,
            "verification_version": self.verification_version,
            "stop_reason": self.stop_reason.value,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "detail": self.detail,
            "budget_dimension": self.budget_dimension,
            "finalization_reason": self.finalization_reason,
            "budget": {
                "model_calls": self.budget.model_calls,
                "failed_model_calls": self.budget.failed_model_calls,
                "tool_calls": self.budget.tool_calls,
                "reported_input_tokens": self.budget.reported_input_tokens,
                "reported_output_tokens": self.budget.reported_output_tokens,
                "estimated_tokens": self.budget.estimated_tokens,
                "reserved_tokens": self.budget.estimated_tokens,
                "charged_tokens": self.budget.charged_tokens,
                "unknown_usage_calls": self.budget.unknown_usage_calls,
                "payload_bytes": self.budget.payload_bytes,
                "largest_tool_payload_bytes": self.budget.largest_tool_payload_bytes,
                "retries": self.budget.retries,
                "elapsed_seconds": round(self.budget.elapsed_seconds, 6),
            },
        }
