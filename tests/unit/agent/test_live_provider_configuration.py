"""Trusted live-provider configuration tested with fake transports only.

No test here contacts a provider. Each adapter is built from an explicit
environment mapping and driven through a recording transport, so the
assertions cover the real request shape, credential placement, fixed endpoint
and refusal paths.
"""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from finagentos.agent.errors import ProviderError, ProviderErrorKind
from finagentos.agent.providers.base import ChatMessage, ChatRole, ProviderRequest
from finagentos.agent.providers.configuration import (
    CEILINGS,
    build_live_provider,
    describe_live_provider,
    from_environment,
)
from finagentos.agent.providers.http import HttpResponse
from finagentos.agent.providers.openai_compatible import (
    DEFAULT_OLLAMA_BASE_URL,
    NEBIUS_BASE_URL,
)


class FakeTransport:
    """Record requests and return scripted responses."""

    def __init__(self, body: dict[str, Any] | None = None, status: int = 200) -> None:
        """Create a transport with one scripted response."""
        self.requests: list[dict[str, Any]] = []
        self.body = body if body is not None else _answer("Revenue was EUR 4,100 above budget.")
        self.status = status

    def request(
        self, url: str, *, method: str, headers: Any, body: bytes, timeout: float
    ) -> HttpResponse:
        """Record the call and return the scripted JSON body."""
        self.requests.append(
            {"url": url, "method": method, "headers": dict(headers), "body": json.loads(body)}
        )
        return HttpResponse(
            status=self.status, headers={}, body=json.dumps(self.body).encode("utf-8")
        )


def _answer(text: str) -> dict[str, Any]:
    content = json.dumps(
        {
            "answer": text,
            "claims": [
                {
                    "claim_id": "c1",
                    "text": text,
                    "metric_identity": "pnl:leaf:REV-SUB:2026-11",
                    "account": "REV-SUB",
                    "period": "2026-11",
                    "currency": "EUR",
                    "unit": {"kind": "money", "scale": 2},
                    "comparison_basis": "actual_vs_budget",
                    "direction": "variance",
                    "value": "4100",
                    "cell_ids": ["2026-11:leaf:REV-SUB:actual"],
                    "row_ids": [],
                }
            ],
        }
    )
    return {
        "model": "test-model",
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 40},
    }


def _request(model: str = "test-model") -> ProviderRequest:
    return ProviderRequest(
        model=model,
        messages=(ChatMessage(role=ChatRole.USER, content="How did revenue perform?"),),
    )


def test_no_provider_configured_is_the_default_posture() -> None:
    assert from_environment({}) is None
    described = describe_live_provider(None)
    assert described["configured"] is False
    assert described["egress"] == "disabled"
    assert described["live_test_executed"] is False


def test_ollama_configuration_is_loopback_and_carries_no_credential() -> None:
    settings = from_environment(
        {"FINAGENTOS_LIVE_PROVIDER": "ollama", "FINAGENTOS_LIVE_MODEL": "qwen2.5:7b-instruct"}
    )
    assert settings is not None
    assert settings.base_url == DEFAULT_OLLAMA_BASE_URL
    assert settings.allow_external is False
    assert settings.api_key_env is None

    transport = FakeTransport()
    provider = build_live_provider(settings, env={}, transport=transport)
    response = provider.complete(_request(settings.model))

    assert len(transport.requests) == 1
    call = transport.requests[0]
    assert call["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert "Authorization" not in call["headers"]
    assert call["body"]["model"] == settings.model
    assert call["body"]["temperature"] == 0
    assert call["body"]["max_tokens"] == 2048
    assert response.model_id == "test-model"


def test_hosted_provider_requires_explicit_egress_and_a_key() -> None:
    with pytest.raises(ValueError, match="egress is not enabled"):
        from_environment(
            {
                "FINAGENTOS_LIVE_PROVIDER": "nebius",
                "FINAGENTOS_LIVE_MODEL": "approved-model",
                "FINAGENTOS_API_KEY": "test-key",
            }
        )
    with pytest.raises(ValueError, match="FINAGENTOS_API_KEY is required"):
        from_environment(
            {
                "FINAGENTOS_LIVE_PROVIDER": "nebius",
                "FINAGENTOS_LIVE_MODEL": "approved-model",
                "FINAGENTOS_LIVE_EGRESS": "enabled",
            }
        )


def test_hosted_provider_sends_the_key_only_in_the_authorization_header() -> None:
    env = {
        "FINAGENTOS_LIVE_PROVIDER": "nebius",
        "FINAGENTOS_LIVE_MODEL": "test-model",
        "FINAGENTOS_API_KEY": "sk-test-secret-value",
        "FINAGENTOS_LIVE_EGRESS": "enabled",
    }
    settings = from_environment(env)
    assert settings is not None
    assert settings.allow_external is True
    assert settings.base_url == NEBIUS_BASE_URL
    described = describe_live_provider(settings)
    assert "sk-test-secret-value" not in json.dumps(described)
    assert "sk-test-secret-value" not in repr(settings)

    transport = FakeTransport()
    provider = build_live_provider(settings, env=env, transport=transport)
    provider.complete(_request())
    call = transport.requests[0]
    assert call["url"] == f"{NEBIUS_BASE_URL}/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test-secret-value"
    assert "sk-test-secret-value" not in json.dumps(call["body"])


def test_openai_compatible_endpoint_is_fixed_and_approved_explicitly() -> None:
    with pytest.raises(ValueError, match="https"):
        from_environment(
            {
                "FINAGENTOS_LIVE_PROVIDER": "openai_compatible",
                "FINAGENTOS_LIVE_MODEL": "approved-model",
                "FINAGENTOS_LIVE_BASE_URL": "http://api.example.test/v1",
                "FINAGENTOS_LIVE_EGRESS": "enabled",
                "FINAGENTOS_API_KEY": "k",
            }
        )
    with pytest.raises(ValueError, match="must not carry"):
        from_environment(
            {
                "FINAGENTOS_LIVE_PROVIDER": "openai_compatible",
                "FINAGENTOS_LIVE_MODEL": "approved-model",
                "FINAGENTOS_LIVE_BASE_URL": "https://user:pass@api.example.test/v1?redirect=1",
                "FINAGENTOS_LIVE_EGRESS": "enabled",
                "FINAGENTOS_API_KEY": "k",
            }
        )

    env = {
        "FINAGENTOS_LIVE_PROVIDER": "openai_compatible",
        "FINAGENTOS_LIVE_MODEL": "test-model",
        "FINAGENTOS_LIVE_BASE_URL": "https://api.example.test/v1",
        "FINAGENTOS_LIVE_EGRESS": "enabled",
        "FINAGENTOS_API_KEY": "k",
    }
    settings = from_environment(env)
    assert settings is not None
    assert settings.endpoint_host == "api.example.test"
    transport = FakeTransport()
    provider = build_live_provider(settings, env=env, transport=transport)
    provider.complete(_request())
    assert transport.requests[0]["url"] == "https://api.example.test/v1/chat/completions"

    # The endpoint cannot be changed after construction; only configuration
    # (not a model message or a browser request) can supply a URL.
    with pytest.raises(FrozenInstanceError):
        settings.base_url = "https://attacker.example/v1"  # type: ignore[misc]


def test_limits_may_only_tighten_the_documented_ceilings() -> None:
    base = {"FINAGENTOS_LIVE_PROVIDER": "ollama", "FINAGENTOS_LIVE_MODEL": "m"}
    tight = from_environment(
        {**base, "FINAGENTOS_LIVE_MAX_MODEL_CALLS": "3", "FINAGENTOS_LIVE_MAX_TOKENS": "1000"}
    )
    assert tight is not None
    assert tight.max_model_calls == 3
    assert tight.max_tokens == 1000

    with pytest.raises(ValueError, match="must not exceed"):
        from_environment(
            {**base, "FINAGENTOS_LIVE_MAX_MODEL_CALLS": str(CEILINGS["model_calls"] + 1)}
        )
    with pytest.raises(ValueError, match="must be positive"):
        from_environment({**base, "FINAGENTOS_LIVE_MAX_TOOL_CALLS": "0"})


def test_model_cannot_override_the_configured_model_identifier() -> None:
    env = {"FINAGENTOS_LIVE_PROVIDER": "ollama", "FINAGENTOS_LIVE_MODEL": "approved-model"}
    settings = from_environment(env)
    assert settings is not None
    transport = FakeTransport()
    provider = build_live_provider(settings, env=env, transport=transport)
    with pytest.raises(ProviderError) as caught:
        provider.complete(_request("model-controlled-name"))
    assert caught.value.kind is ProviderErrorKind.BAD_RESPONSE
    assert transport.requests == []


def test_provider_errors_do_not_echo_the_credential() -> None:
    env = {
        "FINAGENTOS_LIVE_PROVIDER": "nebius",
        "FINAGENTOS_LIVE_MODEL": "test-model",
        "FINAGENTOS_API_KEY": "sk-very-secret",
        "FINAGENTOS_LIVE_EGRESS": "enabled",
    }
    settings = from_environment(env)
    assert settings is not None
    transport = FakeTransport(body={"error": "bad request with sk-very-secret"}, status=400)
    provider = build_live_provider(settings, env=env, transport=transport)
    with pytest.raises(ProviderError) as caught:
        provider.complete(_request())
    assert "sk-very-secret" not in str(caught.value)
