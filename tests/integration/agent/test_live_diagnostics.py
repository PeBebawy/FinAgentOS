"""LIVE-001: runtime audit integrity for failed and repeated live executions.

All providers here are scripted or use an injected fake transport.  No socket
to an external host is opened; the local loopback provider in one test uses an
injected transport object rather than network I/O.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from typing import Any, cast

import pytest

from finagentos.agent.audit import AgentRun
from finagentos.agent.errors import AgentRequestError, ProviderError, ProviderErrorKind, StopReason
from finagentos.agent.providers.base import ProviderRequest, ProviderResponse
from finagentos.agent.providers.fake import ScriptedProvider, text_answer
from finagentos.agent.providers.http import HttpResponse
from finagentos.agent.providers.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
)
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest
from finagentos.app.agent_service import build_agent_session, persist_agent_run
from finagentos.cli.main import _live_timestamp, main

REQUEST = AgentRequest("req-1", AgentQuestion("How did revenue perform against budget?"))


def _audit_json(run: AgentRun) -> dict[str, Any]:
    """Return a run's audit JSON widened for test assertions."""
    return cast(dict[str, Any], run.audit.to_json())


def _clock() -> float:
    return 0.0


class _StaticTransport:
    """An injected transport that records calls and returns one response."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body
        self.calls: list[str] = []

    def request(self, url, *, method, headers, body, timeout):
        self.calls.append(url)
        return HttpResponse(status=self.status, headers={}, body=self.body)


def test_failed_attempt_is_visible_in_the_audit(context, session) -> None:
    provider = ScriptedProvider(
        [ProviderError(ProviderErrorKind.AUTH, "provider authentication failed", status=401)]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    audit = _audit_json(run)

    assert run.response.status is StopReason.PROVIDER_ERROR
    assert audit["provider_calls"] == []
    attempts = audit["provider_attempts"]
    assert len(attempts) == 1
    attempt = attempts[0]
    assert attempt["outcome"] == "error"
    assert attempt["error_kind"] == "auth"
    assert attempt["http_status"] == 401
    assert attempt["retryable"] is False
    assert attempt["transport_invoked"] is False
    assert attempt["response_received"] is False

    budget = audit["budget"]
    assert budget["model_calls"] == 1
    assert budget["failed_model_calls"] == 1
    assert budget["unknown_usage_calls"] == 1
    assert budget["reported_input_tokens"] == 0
    assert budget["reported_output_tokens"] == 0
    assert budget["charged_tokens"] == budget["reserved_tokens"]
    assert "not a confirmed provider bill" in budget["token_accounting_note"]


def test_adapter_failure_records_transport_and_status_in_the_audit(context) -> None:
    body = json.dumps({"error": "unit-test-placeholder-token"}).encode("utf-8")
    transport = _StaticTransport(422, body)
    provider = OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            model="test-model",
            api_key="unit-test-placeholder-token",
            api_key_env=None,
            transport=transport,
        )
    )
    live_session = build_agent_session(
        context,
        session_id="session-live",
        provider_name="openai_compatible",
        model_id="test-model",
    )
    run = AgentRuntime().run(REQUEST, live_session, context, provider, clock=_clock)
    audit = _audit_json(run)
    attempt = audit["provider_attempts"][0]
    assert attempt["outcome"] == "error"
    assert attempt["error_kind"] == "bad_response"
    assert attempt["http_status"] == 422
    assert attempt["transport_invoked"] is True
    assert attempt["response_received"] is True
    assert "unit-test-placeholder-token" not in json.dumps(audit)
    assert len(transport.calls) == 1


def test_retryable_failures_are_all_accounted_for(context, session) -> None:
    provider = ScriptedProvider(
        [
            ProviderError(
                ProviderErrorKind.RATE_LIMIT, "provider rate limit reached (429)", retryable=True
            )
            for _ in range(3)
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    audit = _audit_json(run)
    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    attempts = audit["provider_attempts"]
    assert len(attempts) == 3
    assert all(attempt["outcome"] == "error" for attempt in attempts)
    assert all(attempt["retryable"] is True for attempt in attempts)
    budget = audit["budget"]
    assert budget["model_calls"] == 3
    assert budget["failed_model_calls"] == 3
    assert budget["retries"] == 2
    assert budget["unknown_usage_calls"] == 3


def test_elapsed_time_is_measured_after_provider_work(context, session) -> None:
    now = [0.0]

    def advancing() -> float:
        return now[0]

    def slow_provider(_request: ProviderRequest, _index: int) -> ProviderResponse:
        now[0] += 2.5
        return text_answer("Revenue is reported above.", [])

    from finagentos.agent.providers.fake import CallableProvider

    run = AgentRuntime().run(
        REQUEST, session, context, CallableProvider(slow_provider), clock=advancing
    )
    assert run.response.status is StopReason.COMPLETED
    assert run.metadata.budget.elapsed_seconds >= 2.5
    assert _audit_json(run)["budget"]["elapsed_seconds"] >= 2.5


def test_successful_attempt_records_what_was_observed(context) -> None:
    body = json.dumps(
        {
            "model": "test-model",
            "choices": [{"message": {"content": '{"answer": "ok", "claims": []}'}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 2},
        }
    ).encode("utf-8")
    transport = _StaticTransport(200, body)
    provider = OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            model="test-model",
            api_key=None,
            api_key_env=None,
            transport=transport,
        )
    )
    live_session = build_agent_session(
        context,
        session_id="session-live-ok",
        provider_name="openai_compatible",
        model_id="test-model",
    )
    run = AgentRuntime().run(REQUEST, live_session, context, provider, clock=_clock)
    attempt = _audit_json(run)["provider_attempts"][0]
    assert attempt["outcome"] == "ok"
    assert attempt["transport_invoked"] is True
    assert attempt["response_received"] is True
    assert attempt["usage_unknown"] is False
    assert attempt["reported_input_tokens"] == 7


def test_separate_runs_produce_separate_audit_records(context, session, demo_workspace) -> None:
    root, _ = demo_workspace
    first = AgentRuntime().run(REQUEST, session, context, ScriptedProvider([text_answer("a", [])]))
    second_request = AgentRequest("req-2", AgentQuestion(REQUEST.question.text))
    second = AgentRuntime().run(
        second_request, session, context, ScriptedProvider([text_answer("b", [])])
    )
    assert first.audit.run_id != second.audit.run_id
    first_path = persist_agent_run(root, first, actor="cli", now="2026-12-09T12:00:00Z")
    second_path = persist_agent_run(root, second, actor="cli", now="2026-12-09T12:00:01Z")
    assert first_path != second_path
    assert first_path.exists()
    assert second_path.exists()
    # Re-persisting the identical record is idempotent, never a silent rewrite.
    assert persist_agent_run(root, first, actor="cli", now="2026-12-09T12:00:00Z") == first_path


def test_existing_audit_record_is_never_silently_overwritten(
    context, session, demo_workspace
) -> None:
    root, _ = demo_workspace
    run = AgentRuntime().run(REQUEST, session, context, ScriptedProvider([text_answer("x", [])]))
    path = persist_agent_run(root, run, actor="cli", now="2026-12-09T12:00:00Z")
    path.write_text('{"tampered": true}\n', encoding="utf-8", newline="\n")
    with pytest.raises(AgentRequestError, match="refusing to overwrite"):
        persist_agent_run(root, run, actor="cli", now="2026-12-09T12:00:00Z")


def test_live_timestamp_ignores_the_demo_clock() -> None:
    assert _live_timestamp(None) != "2026-12-01T00:00:00Z"
    assert _live_timestamp("2026-12-01T00:00:00Z") != "2026-12-01T00:00:00Z"
    assert _live_timestamp("2026-12-09T10:00:00Z") == "2026-12-09T10:00:00Z"


def test_repeated_live_cli_runs_with_injected_transport(monkeypatch, demo_workspace) -> None:
    root, snapshot_id = demo_workspace
    body = json.dumps(
        {
            "model": "live-test-model",
            "choices": [{"message": {"content": '{"answer": "No claims.", "claims": []}'}}],
            "usage": {"prompt_tokens": 9, "completion_tokens": 2},
        }
    ).encode("utf-8")

    from finagentos.agent.providers.configuration import LiveProviderSettings

    settings = LiveProviderSettings(
        provider_id="openai_compatible",
        model="live-test-model",
        base_url="https://api.example.invalid/v1",
        allow_external=True,
        max_model_calls=4,
        max_tool_calls=5,
        max_tokens=12_000,
        max_wall_seconds=120.0,
    )
    transport = _StaticTransport(200, body)

    def fake_from_environment(*_args: object, **_kwargs: object):
        return settings

    def fake_build_live_provider(_settings, **_kwargs):
        return OpenAICompatibleProvider(
            OpenAICompatibleConfig(
                provider_id="openai_compatible",
                base_url=settings.base_url,
                model=settings.model,
                api_key="unit-test-placeholder-token",
                api_key_env=None,
                allow_external=True,
                transport=transport,
            )
        )

    monkeypatch.setattr(
        "finagentos.agent.providers.configuration.from_environment", fake_from_environment
    )
    monkeypatch.setattr(
        "finagentos.agent.providers.configuration.build_live_provider",
        fake_build_live_provider,
    )

    payloads = []
    for _ in range(2):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(
                [
                    "agent-live",
                    "--path",
                    str(root),
                    "--snapshot",
                    snapshot_id,
                    "--period",
                    "2026-11",
                    "--question",
                    "How did revenue perform against budget?",
                    "--confirm-live",
                    "--format",
                    "json",
                ]
            )
        assert code == 0
        payloads.append(json.loads(buffer.getvalue())["data"])

    first, second = payloads
    assert first["request_id"] != second["request_id"]
    assert first["run_id"] != second["run_id"]
    assert first["audit_path"] != second["audit_path"]
    assert Path(first["audit_path"]).exists()
    assert Path(second["audit_path"]).exists()
    assert first["started_at"] != "2026-12-01T00:00:00Z"
    assert first["provider_attempts"][0]["transport_invoked"] is True
    assert first["provider_attempts"][0]["response_received"] is True
    assert len(transport.calls) == 2
