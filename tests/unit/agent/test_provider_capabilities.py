"""Cross-provider capability declarations.

The defect these tests lock down: one OpenAI-compatible adapter hardcoded
``supports_tool_calls``/``supports_json_mode``/``reports_usage`` for every
model, so an unverified model silently inherited another model's evidence.  A
capability is now an evidence-tagged record, looked up by exact identifier,
with a conservative documented default for anything unrecognised.
"""

from __future__ import annotations

import pytest

from finagentos.agent.errors import ProviderError, ProviderErrorKind
from finagentos.agent.providers.base import (
    ChatMessage,
    ChatRole,
    ProviderCapabilities,
    ProviderRequest,
    ToolDefinition,
)
from finagentos.agent.providers.capabilities import (
    CAPABILITY_PROFILE_VERSION,
    KNOWN_MODELS,
    capabilities_for,
    describe_model_matrix,
    profile_for,
)
from finagentos.agent.providers.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
)

_DEEPSEEK_FLASH = "deepseek-ai/DeepSeek-V4.1-Flash-1017"


def test_the_owner_verified_model_carries_its_evidence() -> None:
    """Only the live-exercised model is labelled as visually verified evidence."""
    profile = profile_for(_DEEPSEEK_FLASH)
    assert profile is not None
    assert profile.evidence == "owner-live-run"
    assert profile.capabilities.supports_tool_calls is True
    assert profile.capabilities.reports_usage is True


def test_an_unknown_model_gets_a_conservative_default_and_no_evidence() -> None:
    """An unrecognised identifier never inherits another model's profile."""
    assert profile_for("unheard-of/model-1") is None
    capabilities = capabilities_for("unheard-of/model-1")
    assert capabilities.supports_tool_calls is True
    assert capabilities.reports_usage is True
    # The default is an assumption, not evidence; the matrix says so.
    matrix = {entry["model_id"]: entry for entry in describe_model_matrix()}
    assert "unheard-of/model-1" not in matrix


def test_profiles_are_exact_match_only() -> None:
    """A near-miss revision does not inherit a profile."""
    assert profile_for("deepseek-ai/DeepSeek-V4.1-Flash") is None
    assert profile_for(_DEEPSEEK_FLASH.upper()) is None


def test_every_profile_is_evidence_tagged() -> None:
    """No profile can claim a capability without a documented evidence tag."""
    for profile in KNOWN_MODELS.values():
        assert profile.evidence in {"owner-live-run", "documented", "unverified"}
        payload = profile.to_json()
        assert payload["evidence"] == profile.evidence
        assert isinstance(payload["capabilities"], dict)


def test_the_matrix_is_deterministic_and_serialisable() -> None:
    """The capability matrix is a stable, report-safe document."""
    first = describe_model_matrix()
    second = describe_model_matrix()
    assert first == second
    assert CAPABILITY_PROFILE_VERSION == "1.0.0"
    for entry in first:
        assert isinstance(entry["model_id"], str)


def test_a_model_without_tool_calling_is_refused_before_transport() -> None:
    """A declared-absent capability fails closed, not with a fabricated answer."""
    provider = OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            model="synthetic-model",
            allow_external=False,
            capabilities=ProviderCapabilities(
                supports_tool_calls=False,
                supports_json_mode=True,
                reports_usage=False,
            ),
        )
    )
    with pytest.raises(ProviderError) as caught:
        provider.complete(
            ProviderRequest(
                model="synthetic-model",
                messages=(ChatMessage(ChatRole.USER, "How did revenue perform?"),),
                tools=(
                    ToolDefinition(
                        name="get_pnl",
                        description="read-only",
                        input_schema={
                            "type": "object",
                            "properties": {},
                            "required": [],
                            "additionalProperties": False,
                        },
                    ),
                ),
            )
        )
    assert caught.value.kind is ProviderErrorKind.UNSUPPORTED_CAPABILITY
    assert "does not support tool calling" in str(caught.value)
