"""Agent runtime error taxonomy and stop reasons.

Every failure is typed and carries a stable code.  The runtime never lets a
provider exception, a malformed model turn or a budget refusal escape as a
bare ``Exception``: the caller receives an :class:`AgentRun` with an explicit
``StopReason`` and, where applicable, one of the errors below.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

__all__ = [
    "AgentError",
    "AgentRequestError",
    "BudgetDimension",
    "BudgetExhausted",
    "ContextTrustError",
    "PolicyViolation",
    "ProviderDiagnostics",
    "ProviderError",
    "ProviderErrorDetail",
    "ProviderErrorKind",
    "StopReason",
    "ToolArgumentError",
    "ToolExecutionError",
    "ToolNotFoundError",
]


class StopReason(StrEnum):
    """Why an agent run ended.

    ``COMPLETED`` is the only success; every other value means the run
    stopped short of a verified answer and the response says why.
    """

    COMPLETED = "completed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CONTEXT_UNTRUSTED = "context_untrusted"
    INVALID_MODEL_OUTPUT = "invalid_model_output"
    TOOL_LOOP_DETECTED = "tool_loop_detected"
    PROVIDER_ERROR = "provider_error"
    PROVIDER_TIMEOUT = "provider_timeout"
    CANCELLED = "cancelled"

    def __str__(self) -> str:
        """Return the wire value of the stop reason."""
        return self.value


class BudgetDimension(StrEnum):
    """Which budget stopped the run."""

    TOOL_CALLS = "tool_calls"
    MODEL_CALLS = "model_calls"
    TOKENS = "tokens"
    WALL_CLOCK = "wall_clock"
    TOOL_PAYLOAD = "tool_payload"
    CUMULATIVE_PAYLOAD = "cumulative_payload"
    RETRIES = "retries"

    def __str__(self) -> str:
        """Return the wire value of the dimension."""
        return self.value


class AgentError(Exception):
    """Base class for every agent-runtime failure."""

    default_code: ClassVar[str] = "E_AGENT"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        """Create an error with a stable code and a human message."""
        super().__init__(message)
        self.message = message
        self.code: str = code or type(self).default_code


class AgentRequestError(AgentError):
    """The caller's request is malformed or outside the permitted shape."""

    default_code: ClassVar[str] = "E_AGENT_REQUEST"


class ContextTrustError(AgentError):
    """The bound financial context cannot be proven trustworthy."""

    default_code: ClassVar[str] = "E_AGENT_CONTEXT"


class ToolArgumentError(AgentError):
    """A tool call's arguments fail schema validation."""

    default_code: ClassVar[str] = "E_TOOL_INVALID_ARGUMENTS"


class ToolNotFoundError(AgentError):
    """The model asked for a tool that is not registered."""

    default_code: ClassVar[str] = "E_TOOL_UNKNOWN"


class ToolExecutionError(AgentError):
    """A registered tool refused to answer the requested scope."""

    default_code: ClassVar[str] = "E_TOOL_EXECUTION"


class PolicyViolation(AgentError):
    """The model attempted an action the runtime is structurally unable to grant."""

    default_code: ClassVar[str] = "E_POLICY_VIOLATION"


class BudgetExhausted(AgentError):
    """A resource budget is exhausted; further work must not start."""

    default_code: ClassVar[str] = "E_BUDGET_EXHAUSTED"

    def __init__(self, dimension: BudgetDimension, message: str) -> None:
        """Record which budget ran out."""
        super().__init__(message)
        self.dimension = dimension


class ProviderErrorKind(StrEnum):
    """Normalised provider failure classes."""

    UNAVAILABLE = "unavailable"
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    REDIRECT = "redirect"
    BAD_RESPONSE = "bad_response"
    UNSUPPORTED_CAPABILITY = "unsupported_capability"

    def __str__(self) -> str:
        """Return the wire value of the kind."""
        return self.value


class ProviderErrorDetail(StrEnum):
    """Safe subcategories of a provider failure.

    These distinguish failure modes that used to collapse into a single
    ``E_PROVIDER_BAD_RESPONSE``.  Every value is deterministic, provider
    neutral and free of response content, so it is safe to persist in an
    audit record and to display to an operator.
    """

    INVALID_JSON = "invalid_json"
    TRUNCATED_OUTPUT = "truncated_output"
    EMPTY_RESPONSE = "empty_response"
    MISSING_STRUCTURED_FIELDS = "missing_structured_fields"
    INVALID_CLAIM_CONTAINER = "invalid_claim_container"
    UNSUPPORTED_TOOL_FORMAT = "unsupported_tool_format"
    UNEXPECTED_FINISH_REASON = "unexpected_finish_reason"
    RESPONSE_TOO_LARGE = "response_too_large"
    UNEXPECTED_SHAPE = "unexpected_shape"
    TRANSPORT_FAILURE = "transport_failure"

    def __str__(self) -> str:
        """Return the wire value of the detail."""
        return self.value


class ProviderError(AgentError):
    """A provider failure, normalised across adapters.

    ``retryable`` tells the runtime whether another model call is permitted;
    it is a hint, not an instruction — the governor still applies its retry
    ceiling.

    ``detail`` is an optional, safe subcategory that distinguishes *why* a
    bad response was unusable (invalid JSON, truncation, missing structured
    fields, an unsupported native tool-call shape, an empty assistant message,
    an invalid claim container or an unexpected finish reason).  It is one of
    a fixed vocabulary, never provider prose, and it never carries a response
    body, header or credential.

    ``diagnostics`` is an allowlisted, secret-free record of the failed
    attempt.  It is attached by the adapter at the transport boundary; the
    exception message alone is never treated as the diagnostic record.
    """

    default_code: ClassVar[str] = "E_PROVIDER"

    def __init__(
        self,
        kind: ProviderErrorKind,
        message: str,
        *,
        retryable: bool = False,
        status: int | None = None,
        detail: ProviderErrorDetail | None = None,
        diagnostics: ProviderDiagnostics | None = None,
        transport_invoked: bool = False,
        response_received: bool = False,
    ) -> None:
        """Create a normalised provider error."""
        super().__init__(message, code=f"E_PROVIDER_{kind.value.upper()}")
        self.kind = kind
        self.retryable = retryable
        self.status = status
        self.detail = detail
        self.diagnostics = diagnostics
        #: Observed by a transport that raised after dispatching/receiving.
        self.transport_invoked = transport_invoked
        self.response_received = response_received


@dataclass(frozen=True, slots=True)
class ProviderDiagnostics:
    """Bounded, sanitised facts about one failed provider attempt.

    Only allowlisted fields are recorded.  Raw request payloads, response
    bodies, headers, credentials and provider-generated prose are never
    copied: ``explanation`` is one of this project's fixed messages.
    """

    provider_id: str
    model_id: str
    endpoint_host: str | None
    attempt: int
    error_kind: ProviderErrorKind
    http_status: int | None
    retryable: bool
    transport_invoked: bool
    response_received: bool
    explanation: str
    elapsed_seconds: float
    reported_input_tokens: int | None = None
    reported_output_tokens: int | None = None
    usage_unknown: bool = True
    detail: ProviderErrorDetail | None = None

    def to_json(self) -> dict[str, object]:
        """Return the diagnostics as a canonical JSON object."""
        return {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "endpoint_host": self.endpoint_host,
            "attempt": self.attempt,
            "error_kind": self.error_kind.value,
            "detail": None if self.detail is None else self.detail.value,
            "http_status": self.http_status,
            "retryable": self.retryable,
            "transport_invoked": self.transport_invoked,
            "response_received": self.response_received,
            "explanation": self.explanation,
            "elapsed_seconds": round(self.elapsed_seconds, 6),
            "reported_input_tokens": self.reported_input_tokens,
            "reported_output_tokens": self.reported_output_tokens,
            "usage_unknown": self.usage_unknown,
        }
