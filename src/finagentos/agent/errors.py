"""Agent runtime error taxonomy and stop reasons.

Every failure is typed and carries a stable code.  The runtime never lets a
provider exception, a malformed model turn or a budget refusal escape as a
bare ``Exception``: the caller receives an :class:`AgentRun` with an explicit
``StopReason`` and, where applicable, one of the errors below.
"""

from __future__ import annotations

from enum import StrEnum
from typing import ClassVar

__all__ = [
    "AgentError",
    "AgentRequestError",
    "BudgetDimension",
    "BudgetExhausted",
    "ContextTrustError",
    "PolicyViolation",
    "ProviderError",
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


class ProviderError(AgentError):
    """A provider failure, normalised across adapters.

    ``retryable`` tells the runtime whether another model call is permitted;
    it is a hint, not an instruction — the governor still applies its retry
    ceiling.
    """

    default_code: ClassVar[str] = "E_PROVIDER"

    def __init__(
        self,
        kind: ProviderErrorKind,
        message: str,
        *,
        retryable: bool = False,
        status: int | None = None,
    ) -> None:
        """Create a normalised provider error."""
        super().__init__(message, code=f"E_PROVIDER_{kind.value.upper()}")
        self.kind = kind
        self.retryable = retryable
        self.status = status
