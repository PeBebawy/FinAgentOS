"""Deterministic fake providers for the offline test suite and demo.

A scripted provider returns a predefined sequence of assistant turns (or
raises predefined provider errors).  It opens no socket, reads no
environment variable and never contacts a model, so the runtime's whole
question-to-verified-answer path is exercised without network, keys or paid
requests.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from finagentos.agent.budget import TokenUsage
from finagentos.agent.errors import ProviderError, ProviderErrorKind
from finagentos.agent.providers.base import (
    AssistantTurn,
    ProviderCapabilities,
    ProviderRequest,
    ProviderResponse,
    fingerprint,
)
from finagentos.agent.types import ToolCall
from finagentos.domain.serialization import canonical_json

__all__ = [
    "RecordedCall",
    "ScriptedProvider",
    "make_response",
    "text_answer",
    "tool_turn",
    "unstructured_turn",
]

#: Default reported usage for scripted responses (a module-level singleton so
#: it is never constructed as a mutable argument default).
_DEFAULT_USAGE = TokenUsage(input_tokens=120, output_tokens=40)


def make_response(
    turn: AssistantTurn,
    *,
    model_id: str = "fake-model",
    usage: TokenUsage | None = _DEFAULT_USAGE,
) -> ProviderResponse:
    """Build a response envelope around a scripted turn."""
    wire = {
        "content": turn.content,
        "text": turn.text,
        "tool_calls": [
            {"call_id": call.call_id, "name": call.name, "arguments": call.arguments}
            for call in turn.tool_calls
        ],
        "claims": [dict(claim) for claim in turn.claims],
    }
    return ProviderResponse(
        turn=turn,
        usage=usage,
        model_id=model_id,
        raw_sha256=fingerprint(wire),
    )


def text_answer(
    answer: str,
    claims: Sequence[dict[str, object]] = (),
    *,
    model_id: str = "fake-model",
    usage: TokenUsage | None = _DEFAULT_USAGE,
    response_kind: str = "answer",
) -> ProviderResponse:
    """Build a response carrying the documented structured final answer."""
    body: dict[str, object] = {"answer": answer, "claims": list(claims)}
    if response_kind != "answer":
        body["response_kind"] = response_kind
    turn = AssistantTurn(
        content=canonical_json(body),
        text=answer,
        claims=tuple(dict(claim) for claim in claims),
        response_kind=response_kind,
    )
    return make_response(turn, model_id=model_id, usage=usage)


def unstructured_turn(
    prose: str,
    *,
    model_id: str = "fake-model",
    usage: TokenUsage | None = _DEFAULT_USAGE,
) -> ProviderResponse:
    """Build a turn where the model answered in prose instead of JSON.

    This models a real adapter's result for a tool-enabled request: the prose
    is not an answer and carries no claims, so the runtime may spend one
    bounded, tool-free finalisation call.
    """
    return make_response(
        AssistantTurn(content=prose, structured_answer=False),
        model_id=model_id,
        usage=usage,
    )


def tool_turn(
    calls: Sequence[ToolCall],
    *,
    content: str = "",
    model_id: str = "fake-model",
    usage: TokenUsage | None = _DEFAULT_USAGE,
) -> ProviderResponse:
    """Build a response carrying proposed tool calls."""
    return make_response(
        AssistantTurn(content=content, tool_calls=tuple(calls)),
        model_id=model_id,
        usage=usage,
    )


@dataclass(frozen=True, slots=True)
class RecordedCall:
    """One request the fake provider observed (for assertions)."""

    model: str
    message_roles: tuple[str, ...]
    tool_names: tuple[str, ...]
    max_output_tokens: int | None
    request_json: str


@dataclass
class ScriptedProvider:
    """A provider that replays a deterministic script.

    ``script`` entries are either a :class:`ProviderResponse` or an exception
    instance to raise.  After the script is exhausted the provider raises a
    non-retryable ``unavailable`` error rather than inventing a turn.
    """

    script: Sequence[ProviderResponse | BaseException]
    name: str = "scripted-fake"
    model_id: str = "fake-model"
    capabilities: ProviderCapabilities = field(default_factory=ProviderCapabilities)
    requires_egress: bool = False
    calls: list[RecordedCall] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate the script entries."""
        if not self.script:
            raise ValueError("a scripted provider needs at least one response")
        for entry in self.script:
            if not isinstance(entry, (ProviderResponse, BaseException)):
                raise ValueError("script entries must be ProviderResponse or exceptions")

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Return the next scripted response for this request."""
        if not isinstance(request, ProviderRequest):
            raise ProviderError(ProviderErrorKind.BAD_RESPONSE, "invalid provider request")
        self.calls.append(
            RecordedCall(
                model=request.model,
                message_roles=tuple(message.role.value for message in request.messages),
                tool_names=tuple(tool.name for tool in request.tools),
                max_output_tokens=request.max_output_tokens,
                request_json=canonical_json(
                    {
                        "model": request.model,
                        "messages": [
                            {"role": message.role.value, "content": message.content}
                            for message in request.messages
                        ],
                        "tools": [tool.name for tool in request.tools],
                    }
                ),
            )
        )
        index = len(self.calls) - 1
        if index >= len(self.script):
            raise ProviderError(
                ProviderErrorKind.UNAVAILABLE, "the scripted provider has no further turns"
            )
        entry = self.script[index]
        if isinstance(entry, BaseException):
            raise entry
        if entry.model_id != self.model_id:
            # The fake honours the configured model identity, as a real
            # adapter would: a script cannot silently swap model identity.
            return ProviderResponse(
                turn=entry.turn,
                usage=entry.usage,
                model_id=self.model_id,
                raw_sha256=entry.raw_sha256,
            )
        return entry


@dataclass
class CallableProvider:
    """A provider backed by a harmless synchronous function (tests only)."""

    function: Callable[[ProviderRequest, int], ProviderResponse]
    name: str = "callable-fake"
    model_id: str = "fake-model"
    capabilities: ProviderCapabilities = field(default_factory=ProviderCapabilities)
    requires_egress: bool = False
    calls: int = 0

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Call the backing function with the request and the call index."""
        response = self.function(request, self.calls)
        self.calls += 1
        return response
