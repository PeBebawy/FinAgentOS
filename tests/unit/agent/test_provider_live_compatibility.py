"""LIVE-004: JSON-mode / native-tool-call compatibility (offline only).

Every request uses an injected fake transport. No endpoint, credential or
model is contacted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from finagentos.agent.errors import ProviderError, ProviderErrorKind
from finagentos.agent.providers.base import (
    ChatMessage,
    ChatRole,
    ProviderCapabilities,
    ProviderRequest,
    ToolDefinition,
)
from finagentos.agent.providers.http import HttpResponse
from finagentos.agent.providers.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
)


@dataclass
class RecordingTransport:
    """Return one scripted HTTP response and record the request body."""

    body: object
    calls: list[dict[str, object]] = field(default_factory=list)

    def request(self, url, *, method, headers, body, timeout):
        self.calls.append(json.loads(body))
        payload = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return HttpResponse(status=200, headers={}, body=payload)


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
            api_key=None,
            api_key_env=None,
            timeout_seconds=2.0,
            capabilities=capabilities or ProviderCapabilities(),
            transport=transport,
        )
    )


def _request(*, tools: bool) -> ProviderRequest:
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


def _message(body: dict[str, object]) -> dict[str, object]:
    return {"choices": [{"message": body}]}


def _first_tool_name(sent: dict[str, object]) -> str:
    tools = sent["tools"]
    assert isinstance(tools, list) and tools
    first = tools[0]
    assert isinstance(first, dict)
    function = first["function"]
    assert isinstance(function, dict)
    name = function["name"]
    assert isinstance(name, str)
    return name


def test_tools_supplied_without_json_mode() -> None:
    transport = RecordingTransport(_message({"content": "plain prose"}))
    _provider(transport).complete(_request(tools=True))
    sent = transport.calls[0]
    assert "response_format" not in sent
    assert sent["tool_choice"] == "auto"
    assert _first_tool_name(sent) == "get_pnl"


def test_tool_free_request_keeps_json_mode_where_supported() -> None:
    transport = RecordingTransport(_message({"content": '{"answer": "ok", "claims": []}'}))
    _provider(transport).complete(_request(tools=False))
    sent = transport.calls[0]
    assert sent["response_format"] == {"type": "json_object"}
    assert "tools" not in sent


def test_tool_free_request_omits_json_mode_when_unsupported() -> None:
    transport = RecordingTransport(_message({"content": '{"answer": "ok", "claims": []}'}))
    provider = _provider(transport, capabilities=ProviderCapabilities(supports_json_mode=False))
    provider.complete(_request(tools=False))
    assert "response_format" not in transport.calls[0]


def test_native_tool_call_response_is_parsed() -> None:
    transport = RecordingTransport(
        _message(
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "get_pnl", "arguments": '{"period":"2026-11"}'},
                    }
                ],
            }
        )
    )
    response = _provider(transport).complete(_request(tools=True))
    assert response.turn.structured_answer is True
    assert response.turn.tool_calls[0].name == "get_pnl"
    assert response.turn.tool_calls[0].arguments == {"period": "2026-11"}
    assert response.turn.claims == ()


def test_prose_on_a_tool_enabled_turn_is_not_an_answer() -> None:
    transport = RecordingTransport(_message({"content": "I'll retrieve the P&L now."}))
    response = _provider(transport).complete(_request(tools=True))
    assert response.turn.structured_answer is False
    assert response.turn.tool_calls == ()
    assert response.turn.claims == ()
    assert response.turn.text == ""


def test_prose_on_a_tool_free_turn_is_still_a_contract_failure() -> None:
    transport = RecordingTransport(_message({"content": "I'll retrieve the P&L now."}))
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request(tools=False))
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE
    assert "structured JSON object" in info.value.message


def test_tool_free_malformed_final_answer_is_rejected() -> None:
    transport = RecordingTransport(_message({"content": '{"claims": []}'}))
    with pytest.raises(ProviderError) as info:
        _provider(transport).complete(_request(tools=False))
    assert info.value.kind is ProviderErrorKind.BAD_RESPONSE
