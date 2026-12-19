"""B10.4/B10.5: offline provider contract tests against a local test server.

No external request is made: the server binds loopback and every body is
scripted.  The same tests cover Ollama's local reference configuration and
the hosted OpenAI-compatible shape (Nebius) without credentials or credits.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from finagentos.agent.errors import ProviderError, ProviderErrorKind
from finagentos.agent.providers.base import (
    ChatMessage,
    ChatRole,
    ProviderCapabilities,
    ProviderRequest,
    ToolDefinition,
)
from finagentos.agent.providers.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
    nebius_provider,
    ollama_provider,
)


@dataclass
class ScriptedResponse:
    status: int
    body: bytes
    delay: float = 0.0
    content_type: str = "application/json"


class _Handler(BaseHTTPRequestHandler):
    responses_script: ClassVar[list[ScriptedResponse]] = []
    observed_requests: ClassVar[list[dict[str, object]]] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        type(self).observed_requests.append(
            {
                "path": self.path,
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "body": json.loads(raw.decode("utf-8")),
            }
        )
        response = type(self).responses_script.pop(0)
        if response.delay:
            import time

            time.sleep(response.delay)
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        self.end_headers()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(response.body)

    def log_message(self, format: str, *args: object) -> None:
        return None


@dataclass
class LocalServer:
    url: str
    handler: type[_Handler]

    @property
    def requests(self) -> list[dict[str, object]]:
        return self.handler.observed_requests


@contextlib.contextmanager
def local_server(responses: Sequence[ScriptedResponse]) -> Iterator[LocalServer]:
    handler = type(
        "ScriptedHandler",
        (_Handler,),
        {"responses_script": list(responses), "observed_requests": []},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield LocalServer(url=f"http://{host!s}:{port}", handler=handler)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _tool(name: str = "get_pnl") -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description="read-only test tool",
        input_schema={
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    )


def _request(*, tools: bool = False, model: str = "test-model") -> ProviderRequest:
    return ProviderRequest(
        model=model,
        messages=(
            ChatMessage(ChatRole.SYSTEM, "system"),
            ChatMessage(ChatRole.USER, "How did revenue perform?"),
        ),
        tools=(_tool(),) if tools else (),
        max_output_tokens=256,
    )


def _provider(
    url: str,
    *,
    api_key: str | None = None,
    timeout: float = 2.0,
    capabilities: ProviderCapabilities | None = None,
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="contract-test",
            base_url=url,
            model="test-model",
            api_key=api_key,
            api_key_env=None,
            timeout_seconds=timeout,
            capabilities=capabilities or ProviderCapabilities(),
        )
    )


def _body(payload: object) -> bytes:
    return json.dumps(payload).encode("utf-8")


def test_successful_native_tool_call() -> None:
    body = _body(
        {
            "model": "test-model",
            "choices": [
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "get_pnl",
                                    "arguments": '{"period":"2026-11"}',
                                },
                            }
                        ],
                    }
                }
            ],
            "usage": {"prompt_tokens": 30, "completion_tokens": 12},
        }
    )
    with local_server([ScriptedResponse(200, body)]) as server:
        response = _provider(server.url).complete(_request(tools=True))
    assert response.turn.tool_calls[0].name == "get_pnl"
    assert response.turn.tool_calls[0].arguments == {"period": "2026-11"}
    assert response.usage is not None
    assert response.usage.input_tokens == 30
    assert len(response.raw_sha256) == 64
    sent = server.requests[0]["body"]
    assert isinstance(sent, dict)
    assert sent["model"] == "test-model"
    assert sent["tools"][0]["function"]["name"] == "get_pnl"
    assert "api_key" not in json.dumps(sent)


def test_successful_structured_final_answer() -> None:
    content = json.dumps(
        {
            "answer": "Revenue is described below.",
            "claims": [
                {
                    "claim_id": "c1",
                    "claim_type": "fact",
                    "text": "Revenue was above budget.",
                    "value": "4100",
                    "metric_identity": "pnl:leaf:REV-SUB:2026-11",
                    "account": "REV-SUB",
                    "period": "2026-11",
                    "currency": "EUR",
                    "unit": {"kind": "currency", "scale": 0},
                    "comparison_basis": "budget_vs_actual",
                    "direction": "favourable",
                    "evidence": {"cell_ids": ["cell"], "row_ids": []},
                }
            ],
        }
    )
    with local_server(
        [ScriptedResponse(200, _body({"choices": [{"message": {"content": content}}]}))]
    ) as server:
        response = _provider(server.url).complete(_request())
    assert response.turn.text == "Revenue is described below."
    assert len(response.turn.claims) == 1
    assert response.usage is None  # missing usage stays unknown


def test_invalid_json_is_a_contract_failure() -> None:
    with (
        local_server([ScriptedResponse(200, b"not json")]) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url).complete(_request())
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE


def test_authentication_failure_is_normalised_and_redacted() -> None:
    secret = "unit-test-placeholder-token"
    with (
        local_server([ScriptedResponse(401, _body({"error": f"invalid key {secret}"}))]) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url, api_key=secret).complete(_request())
    assert info.value.kind is ProviderErrorKind.AUTH
    assert secret not in info.value.message
    # The body is not copied at all; the fixed explanation carries no secret.
    assert info.value.message == "provider authentication or authorisation failed (401)"
    diagnostics = info.value.diagnostics
    assert diagnostics is not None
    assert diagnostics.http_status == 401
    assert diagnostics.response_received is True
    assert diagnostics.transport_invoked is True
    assert secret not in json.dumps(diagnostics.to_json())


def test_rate_limit_is_retryable() -> None:
    with (
        local_server([ScriptedResponse(429, _body({"error": "slow down"}))]) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url).complete(_request())
    assert info.value.kind is ProviderErrorKind.RATE_LIMIT
    assert info.value.retryable is True


def test_server_error_is_retryable() -> None:
    with (
        local_server([ScriptedResponse(503, b"unavailable")]) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url).complete(_request())
    assert info.value.kind is ProviderErrorKind.UNAVAILABLE
    assert info.value.retryable is True


def test_timeout_is_normalised() -> None:
    with (
        local_server(
            [ScriptedResponse(200, _body({"choices": [{"message": {"content": "{}"}}]}), delay=0.3)]
        ) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url, timeout=0.05).complete(_request())
    assert info.value.kind is ProviderErrorKind.TIMEOUT


def test_malformed_tool_arguments_are_refused() -> None:
    body = _body(
        {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {"id": "x", "function": {"name": "get_pnl", "arguments": "{oops"}}
                        ]
                    }
                }
            ]
        }
    )
    with (
        local_server([ScriptedResponse(200, body)]) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url).complete(_request(tools=True))
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE


def test_unsupported_tool_capability_makes_no_request() -> None:
    with local_server([ScriptedResponse(200, _body({}))]) as server:
        provider = _provider(
            server.url,
            capabilities=ProviderCapabilities(supports_tool_calls=False),
        )
        with pytest.raises(ProviderError) as info:
            provider.complete(_request(tools=True))
        assert info.value.kind is ProviderErrorKind.UNSUPPORTED_CAPABILITY
        assert server.requests == []


def test_unexpected_response_size_is_refused() -> None:
    huge = b"x" * (2 * 1024 * 1024 + 1)
    with (
        local_server([ScriptedResponse(200, huge)]) as server,
        pytest.raises(ProviderError) as info,
    ):
        _provider(server.url).complete(_request())
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE


def test_redirect_is_refused_not_followed() -> None:
    with local_server(
        [
            ScriptedResponse(302, b"", content_type="text/plain"),
            ScriptedResponse(200, _body({"choices": [{"message": {"content": "{}"}}]})),
        ]
    ) as server:
        with pytest.raises(ProviderError) as info:
            _provider(server.url).complete(_request())
        assert info.value.kind is ProviderErrorKind.REDIRECT
        assert len(server.requests) == 1


def test_ollama_defaults_to_loopback_without_auth() -> None:
    provider = ollama_provider("llama3.2")
    assert provider.name == "ollama"
    assert provider.requires_egress is False
    assert provider.config.base_url == "http://127.0.0.1:11434/v1"
    assert provider.config.api_key is None


def test_hosted_provider_requires_explicit_egress_confirmation() -> None:
    with pytest.raises(ValueError):
        nebius_provider("model", api_key="placeholder-token")
    with pytest.raises(ValueError):
        OpenAICompatibleConfig(
            provider_id="nebius",
            base_url="https://api.example.invalid/v1",
            model="model",
            api_key="placeholder-token",
            allow_external=False,
        )


def test_hosted_provider_without_key_fails_before_any_request() -> None:
    class RecordingTransport:
        def __init__(self) -> None:
            self.calls = 0
            self.urls: list[str] = []

        def request(self, url: str, *, method: str, headers, body, timeout):
            self.calls += 1
            self.urls.append(url)
            raise AssertionError("no request may be attempted")

    transport = RecordingTransport()
    provider = OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="nebius",
            base_url="https://api.example.invalid/v1",
            model="test-model",
            api_key=None,
            allow_external=True,
            transport=transport,
        )
    )
    with pytest.raises(ProviderError) as info:
        provider.complete(_request())
    assert info.value.kind is ProviderErrorKind.AUTH
    assert transport.calls == 0
