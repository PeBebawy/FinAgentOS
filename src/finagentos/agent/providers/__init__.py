"""The single sanctioned egress point for the agent runtime (rule R3).

Only this package may open a socket.  It exposes the provider-neutral
protocol, deterministic fakes, the bounded HTTP transport and the
OpenAI-compatible adapter used by the local Ollama and hosted Nebius
configurations.
"""

from __future__ import annotations

from finagentos.agent.providers.base import (
    MAX_RESPONSE_BYTES,
    AssistantTurn,
    ChatMessage,
    ChatRole,
    Provider,
    ProviderCapabilities,
    ProviderRequest,
    ProviderResponse,
    ToolDefinition,
    parse_structured_answer,
)
from finagentos.agent.providers.fake import ScriptedProvider, make_response, text_answer, tool_turn
from finagentos.agent.providers.http import (
    EndpointPolicy,
    HttpResponse,
    HttpTransport,
    UrllibTransport,
    redact,
)
from finagentos.agent.providers.openai_compatible import (
    DEFAULT_OLLAMA_BASE_URL,
    NEBIUS_BASE_URL,
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
    nebius_provider,
    ollama_provider,
)

__all__ = [
    "DEFAULT_OLLAMA_BASE_URL",
    "MAX_RESPONSE_BYTES",
    "NEBIUS_BASE_URL",
    "AssistantTurn",
    "ChatMessage",
    "ChatRole",
    "EndpointPolicy",
    "HttpResponse",
    "HttpTransport",
    "OpenAICompatibleConfig",
    "OpenAICompatibleProvider",
    "Provider",
    "ProviderCapabilities",
    "ProviderRequest",
    "ProviderResponse",
    "ScriptedProvider",
    "ToolDefinition",
    "UrllibTransport",
    "make_response",
    "nebius_provider",
    "ollama_provider",
    "parse_structured_answer",
    "redact",
    "text_answer",
    "tool_turn",
]
