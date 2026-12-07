"""B10 agent runtime: controlled tools and independent claim verification.

The package is provider-independent, read-only towards the financial
workspace and testable offline.  It imports ``domain`` and ``verify``, never
``data``, ``ingest`` or ``report``, and only :mod:`finagentos.agent.providers`
may open a socket (ARCHITECTURE.md rule R3).

Typical use::

    runtime = AgentRuntime()
    run = runtime.run(request, session, context, provider)
    run.response.verified_facts      # machine-verified only
    run.audit.to_json()              # secret-free execution record
"""

from __future__ import annotations

from finagentos.agent.audit import AgentAuditRecord, AgentRun, ProviderCallTrace
from finagentos.agent.budget import BudgetGovernor, BudgetLimits, BudgetUsage, TokenUsage
from finagentos.agent.context import FinancialContext, UnsupportedComparison
from finagentos.agent.errors import (
    AgentError,
    AgentRequestError,
    BudgetDimension,
    BudgetExhausted,
    ContextTrustError,
    PolicyViolation,
    ProviderError,
    ProviderErrorKind,
    StopReason,
    ToolArgumentError,
    ToolExecutionError,
    ToolNotFoundError,
)
from finagentos.agent.registry import (
    REGISTRY_VERSION,
    ToolRegistry,
    ToolServices,
    ToolSpec,
    default_registry,
)
from finagentos.agent.response import ClaimView, SafeResponse, VerifiedFact, build_safe_response
from finagentos.agent.runtime import AgentRuntime, build_system_prompt
from finagentos.agent.types import (
    AgentQuestion,
    AgentRequest,
    AgentSession,
    ExecutionMetadata,
    FinancialScope,
    ToolCall,
    ToolResult,
    ToolResultStatus,
    ToolTrace,
)

__all__ = [
    "REGISTRY_VERSION",
    "AgentAuditRecord",
    "AgentError",
    "AgentQuestion",
    "AgentRequest",
    "AgentRequestError",
    "AgentRun",
    "AgentRuntime",
    "AgentSession",
    "BudgetDimension",
    "BudgetExhausted",
    "BudgetGovernor",
    "BudgetLimits",
    "BudgetUsage",
    "ClaimView",
    "ContextTrustError",
    "ExecutionMetadata",
    "FinancialContext",
    "FinancialScope",
    "PolicyViolation",
    "ProviderCallTrace",
    "ProviderError",
    "ProviderErrorKind",
    "SafeResponse",
    "StopReason",
    "TokenUsage",
    "ToolArgumentError",
    "ToolCall",
    "ToolExecutionError",
    "ToolNotFoundError",
    "ToolRegistry",
    "ToolResult",
    "ToolResultStatus",
    "ToolServices",
    "ToolSpec",
    "ToolTrace",
    "UnsupportedComparison",
    "VerifiedFact",
    "build_safe_response",
    "build_system_prompt",
    "default_registry",
]
