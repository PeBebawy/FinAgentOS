"""Provider-independent model interface.

The runtime depends on this module only.  A provider turns a bounded request
(messages, tool definitions, output allowance) into one assistant turn:
optional tool calls and/or a structured final answer carrying proposed
claims.  No provider may execute a tool or touch the financial workspace.

Deterministic fake providers implement the same protocol, so the whole
runtime is testable without a network, an API key or a local model.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Protocol, runtime_checkable

from finagentos.agent.budget import TokenUsage
from finagentos.agent.errors import ProviderError, ProviderErrorDetail, ProviderErrorKind
from finagentos.agent.response_types import MODEL_RESPONSE_KINDS
from finagentos.agent.schema_export import validate_external_schema
from finagentos.agent.types import ToolCall
from finagentos.domain.serialization import sha256_hexdigest

__all__ = [
    "MAX_RESPONSE_BYTES",
    "AssistantTurn",
    "ChatMessage",
    "ChatRole",
    "Provider",
    "ProviderCapabilities",
    "ProviderRequest",
    "ProviderResponse",
    "ToolDefinition",
    "parse_structured_answer",
    "parse_structured_answer_full",
]

#: Largest response body the runtime will accept from any provider.
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class ChatRole(StrEnum):
    """The role of one provider message."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"

    def __str__(self) -> str:
        """Return the wire value of the role."""
        return self.value


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """One provider-neutral chat message."""

    role: ChatRole
    content: str
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()

    def __post_init__(self) -> None:
        """Validate the message shape."""
        if not isinstance(self.role, ChatRole):
            raise ValueError("message role must be a ChatRole")
        if not isinstance(self.content, str):
            raise ValueError("message content must be a string")
        if self.role is ChatRole.TOOL and not self.tool_call_id:
            raise ValueError("a tool message requires the tool call id")
        if self.tool_calls and self.role is not ChatRole.ASSISTANT:
            raise ValueError("only an assistant message may carry tool calls")


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """A tool as advertised to a provider: a name, a description, a schema.

    The schema must already be provider-facing JSON Schema.  It is validated
    here, at construction, so a definition carrying an internal-only argument
    type or keyword cannot exist — let alone be serialised into a request that
    a hosted endpoint would reject.  The registry performs the internal-to-
    external transformation before building one.
    """

    name: str
    description: str
    input_schema: Mapping[str, object]

    def __post_init__(self) -> None:
        """Validate the definition's surface."""
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("tool definition name must be a non-empty string")
        if not isinstance(self.description, str) or not self.description:
            raise ValueError("tool definition needs a description")
        if not isinstance(self.input_schema, Mapping):
            raise ValueError("tool definition needs an input schema")
        validate_external_schema(self.input_schema, tool=self.name)


@dataclass(frozen=True, slots=True)
class AssistantTurn:
    """One structured assistant turn.

    ``claims`` are untrusted proposals in the documented typed-claim wire
    shape.  The provider never decides their status; it only transports them.

    ``structured_answer`` is false when the model returned prose instead of
    the documented JSON object on a turn where native tools were offered.
    Such prose is not an answer: the runtime may spend one bounded, tool-free
    finalisation call to obtain the structured object.  A tool-free request
    is always parsed strictly, so a malformed final answer still fails.
    """

    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    claims: tuple[Mapping[str, object], ...] = ()
    text: str = ""
    structured_answer: bool = True
    response_kind: str = "answer"

    def __post_init__(self) -> None:
        """Validate the turn."""
        if not isinstance(self.content, str):
            raise ValueError("turn content must be a string")
        if not isinstance(self.text, str):
            raise ValueError("turn text must be a string")
        if not isinstance(self.structured_answer, bool):
            raise ValueError("turn structured_answer must be a boolean")
        if self.response_kind not in MODEL_RESPONSE_KINDS:
            raise ValueError("turn response_kind is not a documented answer kind")
        if self.tool_calls and not self.structured_answer:
            raise ValueError("a tool-call turn cannot also be an unstructured answer")
        if len({call.call_id for call in self.tool_calls}) != len(self.tool_calls):
            raise ValueError("tool call ids must be unique within a turn")
        for claim in self.claims:
            if not isinstance(claim, Mapping):
                raise ValueError("claims must be mappings")


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """What a configured provider/model can actually do."""

    supports_tool_calls: bool = True
    supports_json_mode: bool = True
    reports_usage: bool = True
    supports_output_limit: bool = True
    max_output_tokens: int | None = None
    context_tokens: int | None = None

    def __post_init__(self) -> None:
        """Validate numeric capabilities."""
        for name in ("max_output_tokens", "context_tokens"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 1
            ):
                raise ValueError(f"{name} must be a positive integer or None")


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    """One bounded provider request."""

    model: str
    messages: tuple[ChatMessage, ...]
    tools: tuple[ToolDefinition, ...] = ()
    max_output_tokens: int | None = None
    temperature: str = "0"

    def __post_init__(self) -> None:
        """Validate the request."""
        if not isinstance(self.model, str) or not self.model:
            raise ValueError("provider request needs a model id")
        if not isinstance(self.messages, tuple) or not self.messages:
            raise ValueError("provider request needs at least one message")
        for message in self.messages:
            if not isinstance(message, ChatMessage):
                raise ValueError("messages must be ChatMessage values")
        if self.max_output_tokens is not None and (
            isinstance(self.max_output_tokens, bool)
            or not isinstance(self.max_output_tokens, int)
            or self.max_output_tokens < 1
        ):
            raise ValueError("max_output_tokens must be a positive integer or None")
        if not isinstance(self.temperature, str):
            raise ValueError("temperature must be a decimal string, never a float")
        # The runtime sends a fixed temperature of zero so that a repeated run
        # cannot differ because of sampling.  Accepting any other value here
        # would be a lie: the adapter does not send it.  Refuse it explicitly.
        try:
            measured = Decimal(self.temperature)
        except (InvalidOperation, ValueError) as error:
            raise ValueError("temperature must be a decimal string") from error
        if not measured.is_finite() or measured != 0:
            raise ValueError(
                "temperature must be zero: the runtime sends a fixed temperature of 0 "
                "for reproducible financial analysis"
            )


@dataclass(frozen=True, slots=True)
class ProviderResponse:
    """One provider turn plus observed usage and a fingerprint of the body.

    ``transport_invoked`` and ``response_received`` are observed facts about
    how the turn was obtained.  A scripted provider leaves both false: a
    recorded model call is not evidence that an HTTP request succeeded.
    """

    turn: AssistantTurn
    usage: TokenUsage | None
    model_id: str
    raw_sha256: str
    transport_invoked: bool = False
    response_received: bool = False

    def __post_init__(self) -> None:
        """Validate the response envelope."""
        if not isinstance(self.turn, AssistantTurn):
            raise ValueError("response turn must be an AssistantTurn")
        if self.usage is not None and not isinstance(self.usage, TokenUsage):
            raise ValueError("response usage must be TokenUsage or None")
        if not isinstance(self.model_id, str) or not self.model_id:
            raise ValueError("response model id must be a non-empty string")
        if len(self.raw_sha256) != 64:
            raise ValueError("response fingerprint must be a SHA-256 hex digest")


@runtime_checkable
class Provider(Protocol):
    """The provider interface the runtime calls.

    ``name`` and ``requires_egress`` are properties so the runtime can refuse
    an external provider when the session has not enabled egress.
    """

    @property
    def name(self) -> str:
        """Return the configured provider identifier."""
        ...

    @property
    def model_id(self) -> str:
        """Return the configured model identifier."""
        ...

    @property
    def capabilities(self) -> ProviderCapabilities:
        """Return the provider's declared capabilities."""
        ...

    @property
    def requires_egress(self) -> bool:
        """Return whether calls leave the local machine."""
        ...

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Execute one model call.

        Raises:
            ProviderError: the provider failed or returned an unusable body.
        """
        ...


def parse_structured_answer(content: str) -> tuple[str, tuple[Mapping[str, object], ...]]:
    """Parse the documented structured final answer.

    The answer must be a JSON object ``{"answer": str, "claims": [...]}``.
    A non-JSON body, a missing answer, or a non-list ``claims`` value is a
    provider contract failure.  Individual claims are *not* validated here:
    the verifier's schema gate owns that decision.

    Raises:
        ProviderError: the body does not match the documented shape.
    """
    answer, claims, _kind = parse_structured_answer_full(content)
    return answer, claims


def parse_structured_answer_full(
    content: str,
) -> tuple[str, tuple[Mapping[str, object], ...], str]:
    """Parse the structured final answer, including its optional answer kind.

    ``response_kind`` is optional and defaults to ``"answer"`` so every
    previously valid body stays valid.  It is instructional only: the runtime
    combines it with deterministic evidence (verified claim count, stop reason,
    coverage) to decide the presented :class:`AnswerKind`; a model can never
    declare a partial or failed run a success, and can never mark a claim
    verified.

    Raises:
        ProviderError: the body does not match the documented shape.  Each
            failure carries a :class:`ProviderErrorDetail` subcategory.
    """
    if len(content.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "provider answer exceeds the documented response-size ceiling",
            detail=ProviderErrorDetail.RESPONSE_TOO_LARGE,
        )
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as error:
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "the final answer is not the documented structured JSON object",
            detail=ProviderErrorDetail.INVALID_JSON,
        ) from error
    if not isinstance(parsed, dict):
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "the final answer must be a JSON object",
            detail=ProviderErrorDetail.UNEXPECTED_SHAPE,
        )
    answer = parsed.get("answer")
    claims_raw = parsed.get("claims", [])
    if not isinstance(answer, str):
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "the final answer requires a string 'answer'",
            detail=ProviderErrorDetail.MISSING_STRUCTURED_FIELDS,
        )
    if not isinstance(claims_raw, list):
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "the final answer 'claims' must be a list",
            detail=ProviderErrorDetail.INVALID_CLAIM_CONTAINER,
        )
    response_kind = parsed.get("response_kind", "answer")
    if not isinstance(response_kind, str) or response_kind not in MODEL_RESPONSE_KINDS:
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "the final answer 'response_kind' is not a documented answer kind",
            detail=ProviderErrorDetail.UNEXPECTED_SHAPE,
        )
    claims: list[Mapping[str, object]] = []
    for entry in claims_raw:
        if not isinstance(entry, dict):
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "each proposed claim must be an object",
                detail=ProviderErrorDetail.INVALID_CLAIM_CONTAINER,
            )
        claims.append(dict(entry))
    return answer, tuple(claims), response_kind


def fingerprint(payload: object) -> str:
    """Return a SHA-256 fingerprint of a canonical provider payload."""
    return sha256_hexdigest(_canonical_bytes(payload))


def _canonical_bytes(payload: object) -> bytes:
    """Serialise a provider payload deterministically."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def serialise_messages(messages: Sequence[ChatMessage]) -> list[dict[str, object]]:
    """Return the wire form of provider messages."""
    result: list[dict[str, object]] = []
    for message in messages:
        entry: dict[str, object] = {"role": message.role.value, "content": message.content}
        if message.tool_call_id is not None:
            entry["tool_call_id"] = message.tool_call_id
        if message.name is not None:
            entry["name"] = message.name
        if message.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": call.call_id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(
                            call.arguments, sort_keys=True, separators=(",", ":")
                        ),
                    },
                }
                for call in message.tool_calls
            ]
        result.append(entry)
    return result


def serialise_tools(tools: Sequence[ToolDefinition]) -> list[dict[str, object]]:
    """Return the OpenAI-compatible wire form of tool definitions.

    The schema is re-validated immediately before it is placed in a payload:
    this is the last point at which an invalid definition could otherwise
    consume a provider request.
    """
    serialised: list[dict[str, object]] = []
    for tool in tools:
        validate_external_schema(tool.input_schema, tool=tool.name)
        serialised.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": dict(tool.input_schema),
                },
            }
        )
    return serialised
