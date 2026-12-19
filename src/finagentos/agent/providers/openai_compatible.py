"""OpenAI-compatible provider adapter (Ollama and hosted BYOK endpoints).

One request shape serves both documented providers: ``POST
{base_url}/chat/completions`` with native tool calls and a structured JSON
final answer.  Ollama is the default reference (loopback, no auth); a hosted
OpenAI-compatible endpoint such as Nebius Token Factory requires explicit
external egress and an API key supplied by the application from an
environment variable.

Nothing here is called during the implementation session: contract tests use
an injected transport or a local test server, never a real provider.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Final

from finagentos.agent.budget import TokenUsage
from finagentos.agent.errors import (
    AgentRequestError,
    ProviderDiagnostics,
    ProviderError,
    ProviderErrorDetail,
    ProviderErrorKind,
)
from finagentos.agent.providers.base import (
    AssistantTurn,
    ProviderCapabilities,
    ProviderRequest,
    ProviderResponse,
    fingerprint,
    parse_structured_answer_full,
    serialise_messages,
    serialise_tools,
)
from finagentos.agent.providers.http import (
    EndpointPolicy,
    HttpResponse,
    HttpTransport,
    UrllibTransport,
    normalise_base_url,
)
from finagentos.agent.types import ToolCall

__all__ = [
    "DEFAULT_OLLAMA_BASE_URL",
    "NEBIUS_BASE_URL",
    "OpenAICompatibleConfig",
    "OpenAICompatibleProvider",
    "nebius_provider",
    "ollama_provider",
]

DEFAULT_OLLAMA_BASE_URL: Final[str] = "http://127.0.0.1:11434/v1"
NEBIUS_BASE_URL: Final[str] = "https://api.studio.nebius.ai/v1"

#: Provider response bodies larger than this are refused unread as unusable.
_MAX_BODY_BYTES: Final[int] = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class OpenAICompatibleConfig:
    """Everything needed to reach one configured endpoint.

    ``api_key`` is a runtime secret: it is excluded from ``repr`` and is
    never written to a log, audit record or exception.  The application
    service resolves it from the documented environment variable.
    """

    provider_id: str
    base_url: str
    model: str
    api_key: str | None = field(default=None, repr=False)
    api_key_env: str | None = "FINAGENTOS_API_KEY"
    allow_external: bool = False
    timeout_seconds: float = 30.0
    max_output_tokens: int = 2048
    capabilities: ProviderCapabilities = field(default_factory=ProviderCapabilities)
    transport: HttpTransport | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate the configuration and build its fixed endpoint policy."""
        for name, value in (
            ("provider id", self.provider_id),
            ("model", self.model),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.timeout_seconds, (int, float)) or isinstance(
            self.timeout_seconds, bool
        ):
            raise ValueError("timeout_seconds must be a number")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if isinstance(self.max_output_tokens, bool) or not isinstance(self.max_output_tokens, int):
            raise ValueError("max_output_tokens must be an integer")
        if self.max_output_tokens < 1:
            raise ValueError("max_output_tokens must be positive")
        if self.api_key is not None and not isinstance(self.api_key, str):
            raise ValueError("api_key must be a string or None")
        if self.api_key_env is not None and not isinstance(self.api_key_env, str):
            raise ValueError("api_key_env must be a string or None")
        normalise_base_url(self.base_url)
        # Raises when a non-loopback host is configured without egress.
        EndpointPolicy.from_url(self.base_url, allow_external=self.allow_external)


class OpenAICompatibleProvider:
    """A provider adapter for the OpenAI chat-completions shape."""

    def __init__(self, config: OpenAICompatibleConfig) -> None:
        """Create the adapter from a validated configuration."""
        self.config = config
        self._policy = EndpointPolicy.from_url(
            config.base_url, allow_external=config.allow_external
        )
        self._transport = config.transport or UrllibTransport()
        self._url = normalise_base_url(config.base_url) + "/chat/completions"
        #: One-based count of attempts made by this adapter instance, used in
        #: diagnostics only.  It never enters a financial digest.
        self._attempts = 0

    @property
    def name(self) -> str:
        """Return the configured provider identifier."""
        return self.config.provider_id

    @property
    def model_id(self) -> str:
        """Return the configured model identifier."""
        return self.config.model

    @property
    def capabilities(self) -> ProviderCapabilities:
        """Return the declared capabilities."""
        return self.config.capabilities

    @property
    def requires_egress(self) -> bool:
        """Return whether the endpoint is off the local machine."""
        return not self._policy.is_loopback

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Execute one chat-completion call and parse the structured turn.

        Raises:
            ProviderError: authentication, rate limit, timeout, redirect,
                unsupported capability or a malformed response.  Every raised
                error carries sanitised :class:`ProviderDiagnostics`.
        """
        self._attempts += 1
        attempt = self._attempts
        started = time.monotonic()
        transport_invoked = False
        response_received = False
        try:
            if request.tools and not self.capabilities.supports_tool_calls:
                raise ProviderError(
                    ProviderErrorKind.UNSUPPORTED_CAPABILITY,
                    f"model {self.config.model!r} does not support tool calling; "
                    "no financial analysis is attempted",
                )
            if request.model != self.config.model:
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "the request model differs from the configured model identifier",
                )
            if self.requires_egress and not self.config.allow_external:
                raise ProviderError(
                    ProviderErrorKind.UNAVAILABLE,
                    "external provider egress is disabled by configuration",
                )
            headers = {"Content-Type": "application/json", "Accept": "application/json"}
            if self.config.api_key is not None:
                headers["Authorization"] = f"Bearer {self.config.api_key}"
            elif self.requires_egress:
                raise ProviderError(
                    ProviderErrorKind.AUTH,
                    "the hosted provider requires an API key; none is configured",
                )

            max_tokens = request.max_output_tokens or self.config.max_output_tokens
            if self.capabilities.max_output_tokens is not None:
                max_tokens = min(max_tokens, self.capabilities.max_output_tokens)
            payload: dict[str, object] = {
                "model": self.config.model,
                "messages": serialise_messages(request.messages),
                "temperature": 0,
                "max_tokens": max_tokens,
            }
            if request.tools:
                payload["tools"] = serialise_tools(request.tools)
                payload["tool_choice"] = "auto"
                # Native tool calling and JSON mode are mutually exclusive in
                # the tested configuration (DeepSeek V4.1 on Nebius Token
                # Factory): with response_format=json_object the model stops
                # short and never emits a tool call.  A tool-enabled request
                # therefore imposes no response_format; the final structured
                # answer is requested by prompt, and the runtime can spend one
                # bounded tool-free JSON finalisation call if the model
                # answers in prose instead.
            elif self.capabilities.supports_json_mode:
                payload["response_format"] = {"type": "json_object"}
            body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

            self._policy.validate(self._url)
            transport_invoked = True
            response = self._transport.request(
                self._url,
                method="POST",
                headers=headers,
                body=body,
                timeout=float(self.config.timeout_seconds),
            )
            response_received = True
            self._check_status(response)
            parsed = self._parse_response(response, request)
            return ProviderResponse(
                turn=parsed.turn,
                usage=parsed.usage,
                model_id=parsed.model_id,
                raw_sha256=parsed.raw_sha256,
                transport_invoked=True,
                response_received=True,
            )
        except ProviderError as error:
            if error.diagnostics is None:
                error.diagnostics = ProviderDiagnostics(
                    provider_id=self.config.provider_id,
                    model_id=self.config.model,
                    endpoint_host=self._policy.host,
                    attempt=attempt,
                    error_kind=error.kind,
                    detail=error.detail,
                    http_status=error.status,
                    retryable=error.retryable,
                    transport_invoked=transport_invoked or error.transport_invoked,
                    response_received=response_received or error.response_received,
                    explanation=error.message,
                    elapsed_seconds=max(0.0, time.monotonic() - started),
                    reported_input_tokens=None,
                    reported_output_tokens=None,
                    usage_unknown=True,
                )
            raise

    # -- response handling -------------------------------------------------

    def _check_status(self, response: HttpResponse) -> None:
        """Map an HTTP status onto a normalised provider error.

        The explanation is a fixed project message keyed by status class.  The
        provider's response body is deliberately not copied into the error:
        it is untrusted text that may contain secrets or financial data.
        """
        status = response.status
        if 200 <= status < 300:
            return
        if 300 <= status < 400:
            raise ProviderError(
                ProviderErrorKind.REDIRECT,
                f"the provider attempted a redirect ({status}); redirects are refused",
                status=status,
            )
        if status in {401, 403}:
            raise ProviderError(
                ProviderErrorKind.AUTH,
                f"provider authentication or authorisation failed ({status})",
                status=status,
            )
        if status == 429:
            raise ProviderError(
                ProviderErrorKind.RATE_LIMIT,
                f"provider rate limit reached ({status})",
                retryable=True,
                status=status,
            )
        if status >= 500:
            raise ProviderError(
                ProviderErrorKind.UNAVAILABLE,
                f"provider is unavailable ({status})",
                retryable=True,
                status=status,
            )
        if status in {400, 404, 422}:
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                f"provider rejected the request ({status})",
                status=status,
            )
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            f"provider returned an unexpected status ({status})",
            status=status,
        )

    def _parse_response(self, response: HttpResponse, request: ProviderRequest) -> ProviderResponse:
        """Parse a successful body into a provider-neutral turn.

        Native tool calls win over any content.  A tool-free turn must be the
        strict structured answer and is rejected otherwise.  A turn that
        offered tools but returned prose is marked unstructured instead of
        being accepted as an answer; the runtime owns the bounded finalisation
        decision and never executes prose as a tool call.
        """
        if len(response.body) > _MAX_BODY_BYTES:
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider response exceeds the documented size ceiling",
                detail=ProviderErrorDetail.RESPONSE_TOO_LARGE,
            )
        try:
            parsed = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider response is not valid JSON",
                detail=ProviderErrorDetail.INVALID_JSON,
            ) from error
        if not isinstance(parsed, dict):
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider response must be a JSON object",
                detail=ProviderErrorDetail.UNEXPECTED_SHAPE,
            )
        choices = parsed.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider response carries no choices",
                detail=ProviderErrorDetail.MISSING_STRUCTURED_FIELDS,
            )
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider response carries no message",
                detail=ProviderErrorDetail.MISSING_STRUCTURED_FIELDS,
            )
        finish_reason = choices[0].get("finish_reason") if isinstance(choices[0], dict) else None
        content = message.get("content")
        if content is None:
            content = ""
        if not isinstance(content, str):
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider message content must be a string",
                detail=ProviderErrorDetail.UNEXPECTED_SHAPE,
            )
        tool_calls = self._tool_calls(message.get("tool_calls"))
        usage = self._usage(parsed.get("usage"))
        model_id = parsed.get("model")
        if not isinstance(model_id, str) or not model_id:
            model_id = self.config.model

        if tool_calls:
            turn = AssistantTurn(content=content, tool_calls=tuple(tool_calls))
        elif finish_reason == "length":
            # The provider stopped at the output ceiling: the body is a prefix,
            # not a complete answer.  Reported distinctly so a truncation is
            # never mistaken for malformed model reasoning.
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "the provider stopped at the output-token ceiling; the turn is truncated",
                detail=ProviderErrorDetail.TRUNCATED_OUTPUT,
            )
        elif not content.strip():
            if not request.tools:
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "the provider returned an empty assistant message",
                    detail=ProviderErrorDetail.EMPTY_RESPONSE,
                )
            # A tool-enabled turn with no content and no call is prose-less:
            # the runtime may still spend its one finalisation turn.
            turn = AssistantTurn(content=content, structured_answer=False)
        elif finish_reason not in (None, "stop"):
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "the provider reported an unexpected finish reason",
                detail=ProviderErrorDetail.UNEXPECTED_FINISH_REASON,
            )
        else:
            try:
                answer, claims, response_kind = parse_structured_answer_full(content)
            except ProviderError:
                if not request.tools:
                    raise
                turn = AssistantTurn(content=content, structured_answer=False)
            else:
                turn = AssistantTurn(
                    content=content,
                    text=answer,
                    claims=claims,
                    response_kind=response_kind,
                )
        return ProviderResponse(
            turn=turn,
            usage=usage,
            model_id=model_id,
            raw_sha256=fingerprint(
                {
                    "model": model_id,
                    "content": content,
                    "tool_calls": [
                        {"id": call.call_id, "name": call.name, "arguments": call.arguments}
                        for call in turn.tool_calls
                    ],
                    "claims": [dict(claim) for claim in turn.claims],
                }
            ),
        )

    def _tool_calls(self, raw: object) -> list[ToolCall]:
        """Parse native tool calls, refusing malformed arguments."""
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "provider tool_calls must be a list",
                detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
            )
        parsed: list[ToolCall] = []
        for entry in raw:
            if not isinstance(entry, dict):
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "each tool call must be an object",
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                )
            call_id = entry.get("id")
            function = entry.get("function")
            if not isinstance(call_id, str) or not call_id:
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "a tool call carries no id",
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                )
            if not isinstance(function, dict):
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "a tool call carries no function",
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                )
            name = function.get("name")
            arguments_raw = function.get("arguments")
            if not isinstance(name, str) or not isinstance(arguments_raw, str):
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "a tool call's function name or arguments are malformed",
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                )
            try:
                arguments = json.loads(arguments_raw)
            except json.JSONDecodeError as error:
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "a tool call's arguments are not valid JSON",
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                ) from error
            if not isinstance(arguments, dict):
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    "a tool call's arguments must be a JSON object",
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                )
            try:
                parsed.append(ToolCall(call_id=call_id, name=name, arguments=arguments))
            except AgentRequestError as error:
                raise ProviderError(
                    ProviderErrorKind.BAD_RESPONSE,
                    error.message,
                    detail=ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT,
                ) from error
        return parsed

    @staticmethod
    def _usage(raw: object) -> TokenUsage | None:
        """Parse reported usage; missing figures stay ``None``."""
        if not isinstance(raw, dict):
            return None

        def _int_or_none(key: str) -> int | None:
            value = raw.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                return None
            return value

        return TokenUsage(
            input_tokens=_int_or_none("prompt_tokens"),
            output_tokens=_int_or_none("completion_tokens"),
        )


def ollama_provider(
    model: str,
    *,
    base_url: str = DEFAULT_OLLAMA_BASE_URL,
    supports_tool_calls: bool = True,
    transport: HttpTransport | None = None,
    timeout_seconds: float = 60.0,
    model_capabilities: ProviderCapabilities | None = None,
) -> OpenAICompatibleProvider:
    """Build the documented local-first Ollama adapter.

    The endpoint defaults to loopback.  Model capability support is explicit
    configuration (or a caller-supplied capability record); the adapter does
    not probe or download a model.
    """
    capabilities = model_capabilities or ProviderCapabilities(
        supports_tool_calls=supports_tool_calls,
        supports_json_mode=True,
        reports_usage=False,
        supports_output_limit=True,
    )
    return OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="ollama",
            base_url=base_url,
            model=model,
            api_key=None,
            api_key_env=None,
            allow_external=False,
            timeout_seconds=timeout_seconds,
            max_output_tokens=2048,
            capabilities=capabilities,
            transport=transport,
        )
    )


def nebius_provider(
    model: str,
    *,
    api_key: str,
    base_url: str = NEBIUS_BASE_URL,
    egress_confirmed: bool = False,
    transport: HttpTransport | None = None,
    timeout_seconds: float = 30.0,
) -> OpenAICompatibleProvider:
    """Build the hosted BYOK adapter.

    ``egress_confirmed`` must be set by the application after the owner has
    explicitly approved sending financial data to this endpoint; without it
    the configuration refuses to construct, so no request can be attempted.
    """
    if not egress_confirmed:
        raise ValueError("hosted provider construction requires explicit owner egress confirmation")
    if not api_key:
        raise ValueError("hosted provider construction requires a non-empty API key")
    return OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="nebius",
            base_url=base_url,
            model=model,
            api_key=api_key,
            api_key_env="FINAGENTOS_API_KEY",
            allow_external=True,
            timeout_seconds=timeout_seconds,
            max_output_tokens=2048,
            capabilities=ProviderCapabilities(
                supports_tool_calls=True,
                supports_json_mode=True,
                reports_usage=True,
                supports_output_limit=True,
            ),
            transport=transport,
        )
    )
