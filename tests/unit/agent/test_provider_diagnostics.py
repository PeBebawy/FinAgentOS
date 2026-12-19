"""LIVE-001: bounded, sanitised provider diagnostics (offline only).

Every request here goes to an injected fake transport or a loopback test
server.  No external endpoint, credential or model is contacted.
"""

from __future__ import annotations

import contextlib
import json
import threading
from dataclasses import dataclass, field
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
from finagentos.agent.providers.http import HttpResponse, UrllibTransport
from finagentos.agent.providers.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
)

_SECRET = "unit-test-placeholder-token"


@dataclass
class RecordingTransport:
    """A transport that returns one scripted response or raises one error."""

    result: HttpResponse | BaseException
    calls: list[dict[str, object]] = field(default_factory=list)

    def request(self, url, *, method, headers, body, timeout):
        self.calls.append(
            {
                "url": url,
                "method": method,
                "headers": dict(headers),
                "body": json.loads(body),
                "timeout": timeout,
            }
        )
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def _provider(
    transport: RecordingTransport,
    *,
    capabilities: ProviderCapabilities | None = None,
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            model="test-model",
            api_key=_SECRET,
            api_key_env=None,
            timeout_seconds=2.0,
            capabilities=capabilities or ProviderCapabilities(),
            transport=transport,
        )
    )


def _request(*, tools: bool = False) -> ProviderRequest:
    definition = ToolDefinition(
        name="get_pnl",
        description="read-only test tool",
        input_schema={
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    )
    return ProviderRequest(
        model="test-model",
        messages=(
            ChatMessage(ChatRole.SYSTEM, "system"),
            ChatMessage(ChatRole.USER, "How did revenue perform?"),
        ),
        tools=(definition,) if tools else (),
        max_output_tokens=256,
    )


def _response(status: int, body: object) -> HttpResponse:
    payload = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    return HttpResponse(status=status, headers={}, body=payload)


@pytest.mark.parametrize(
    ("status", "kind", "retryable"),
    [
        (400, ProviderErrorKind.BAD_RESPONSE, False),
        (401, ProviderErrorKind.AUTH, False),
        (403, ProviderErrorKind.AUTH, False),
        (404, ProviderErrorKind.BAD_RESPONSE, False),
        (422, ProviderErrorKind.BAD_RESPONSE, False),
        (429, ProviderErrorKind.RATE_LIMIT, True),
        (500, ProviderErrorKind.UNAVAILABLE, True),
        (503, ProviderErrorKind.UNAVAILABLE, True),
    ],
)
def test_http_status_is_recorded_and_body_is_not_copied(status, kind, retryable) -> None:
    transport = RecordingTransport(_response(status, {"error": f"invalid key {_SECRET}"}))
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request())

    error = info.value
    assert error.kind is kind
    assert error.status == status
    assert error.retryable is retryable
    assert _SECRET not in error.message
    assert "invalid key" not in error.message

    diagnostics = error.diagnostics
    assert diagnostics is not None
    assert diagnostics.provider_id == "openai_compatible"
    assert diagnostics.model_id == "test-model"
    assert diagnostics.endpoint_host == "127.0.0.1"
    assert diagnostics.attempt == 1
    assert diagnostics.error_kind is kind
    assert diagnostics.http_status == status
    assert diagnostics.retryable is retryable
    assert diagnostics.transport_invoked is True
    assert diagnostics.response_received is True
    assert diagnostics.usage_unknown is True
    assert diagnostics.elapsed_seconds >= 0.0
    encoded = json.dumps(diagnostics.to_json())
    assert _SECRET not in encoded
    assert "invalid key" not in encoded
    assert "Authorization" not in encoded


def test_timeout_reports_invocation_without_a_response() -> None:
    transport = RecordingTransport(
        ProviderError(
            ProviderErrorKind.TIMEOUT,
            "the provider did not answer before the configured deadline",
            retryable=True,
        )
    )
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request())
    diagnostics = info.value.diagnostics
    assert diagnostics is not None
    assert diagnostics.error_kind is ProviderErrorKind.TIMEOUT
    assert diagnostics.http_status is None
    assert diagnostics.transport_invoked is True
    assert diagnostics.response_received is False
    assert len(transport.calls) == 1


def test_refusal_before_transport_is_recorded_as_not_invoked() -> None:
    transport = RecordingTransport(_response(200, {}))
    provider = _provider(transport, capabilities=ProviderCapabilities(supports_tool_calls=False))
    with pytest.raises(ProviderError) as info:
        provider.complete(_request(tools=True))
    diagnostics = info.value.diagnostics
    assert diagnostics is not None
    assert diagnostics.error_kind is ProviderErrorKind.UNSUPPORTED_CAPABILITY
    assert diagnostics.transport_invoked is False
    assert diagnostics.response_received is False
    assert transport.calls == []


def test_redirect_is_refused_with_its_status() -> None:
    transport = RecordingTransport(_response(302, b""))
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request())
    assert info.value.kind is ProviderErrorKind.REDIRECT
    assert info.value.diagnostics is not None
    assert info.value.diagnostics.http_status == 302
    assert info.value.diagnostics.response_received is True
    assert len(transport.calls) == 1


def test_invalid_json_is_a_bad_response_with_a_received_response() -> None:
    transport = RecordingTransport(_response(200, b"not json"))
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request())
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE
    assert info.value.diagnostics is not None
    assert info.value.diagnostics.http_status is None
    assert info.value.diagnostics.transport_invoked is True
    assert info.value.diagnostics.response_received is True


def test_invalid_tool_call_is_a_bad_response() -> None:
    body = {
        "choices": [
            {
                "message": {
                    "tool_calls": [{"id": "", "function": {"name": "get_pnl", "arguments": "{}"}}]
                }
            }
        ]
    }
    transport = RecordingTransport(_response(200, body))
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request(tools=True))
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE
    assert info.value.diagnostics is not None
    assert info.value.diagnostics.response_received is True


def test_captured_request_structure_with_native_tools_omits_json_mode() -> None:
    body = {
        "model": "test-model",
        "choices": [{"message": {"content": '{"answer": "ok", "claims": []}'}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 3},
    }
    transport = RecordingTransport(_response(200, body))
    response = _provider(transport).complete(_request(tools=True))
    sent = transport.calls[0]["body"]
    assert isinstance(sent, dict)
    assert sent["model"] == "test-model"
    assert sent["temperature"] == 0
    assert sent["max_tokens"] == 256
    assert sent["tool_choice"] == "auto"
    # LIVE-004: JSON mode suppressed the native tool call in the tested
    # configuration, so a tool-enabled request must not impose it.
    assert "response_format" not in sent
    assert sent["tools"][0]["type"] == "function"
    assert sent["tools"][0]["function"]["name"] == "get_pnl"
    assert "api_key" not in json.dumps(sent)
    assert "Authorization" not in json.dumps(sent)
    assert response.transport_invoked is True
    assert response.response_received is True
    assert response.usage is not None
    assert response.usage.input_tokens == 11


def test_captured_request_structure_without_tools_keeps_json_mode() -> None:
    body = {
        "model": "test-model",
        "choices": [{"message": {"content": '{"answer": "ok", "claims": []}'}}],
    }
    transport = RecordingTransport(_response(200, body))
    _provider(transport).complete(_request(tools=False))
    sent = transport.calls[0]["body"]
    assert isinstance(sent, dict)
    assert sent["response_format"] == {"type": "json_object"}
    assert "tools" not in sent
    assert "tool_choice" not in sent


# -- transport-boundary size enforcement -----------------------------------


class _HugeHandler(BaseHTTPRequestHandler):
    status_code: ClassVar[int] = 200
    body: ClassVar[bytes] = b""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.send_response(type(self).status_code)
        self.send_header("Content-Length", str(len(type(self).body)))
        self.end_headers()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(type(self).body)

    def log_message(self, format: str, *args: object) -> None:
        return None


def _run_oversized(status: int) -> ProviderError:
    handler = type(
        "HugeHandler",
        (_HugeHandler,),
        {"status_code": status, "body": b"x" * (2 * 1024 * 1024 + 1)},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        url = f"http://{host!s}:{port}"
        provider = OpenAICompatibleProvider(
            OpenAICompatibleConfig(
                provider_id="openai_compatible",
                base_url=url,
                model="test-model",
                api_key=None,
                api_key_env=None,
                timeout_seconds=5.0,
                transport=UrllibTransport(),
            )
        )
        with pytest.raises(ProviderError) as info:
            provider.complete(_request())
        return info.value
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_oversized_successful_response_is_refused_at_the_transport() -> None:
    error = _run_oversized(200)
    assert error.kind is ProviderErrorKind.BAD_RESPONSE
    assert "2 MiB" in error.message
    assert error.diagnostics is not None
    assert error.diagnostics.transport_invoked is True
    assert error.diagnostics.response_received is True


def test_oversized_error_response_is_refused_and_keeps_its_status() -> None:
    error = _run_oversized(500)
    assert error.kind is ProviderErrorKind.BAD_RESPONSE
    assert "2 MiB" in error.message
    assert error.diagnostics is not None
    assert error.diagnostics.http_status == 500
    assert error.diagnostics.transport_invoked is True
    assert error.diagnostics.response_received is True
