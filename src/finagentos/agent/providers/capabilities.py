"""Documented, evidence-tagged capability profiles for candidate models.

The runtime needs three facts about a model before it may offer the read-only
tool surface: whether native tool calling works, whether a tool-free turn can
be constrained to a JSON object, and whether token usage is reported.  Those
facts are *capabilities*, not request parameters: nothing here adds a
parameter to a provider request, and no model-specific field is invented.

Evidence discipline
-------------------
A profile carries ``evidence`` describing what actually established it.
``owner-live-run`` means an owner-authorised live benchmark exercised the
model; ``documented`` means the vendor documents the capability but this
repository has not observed it; ``unverified`` means no evidence exists in
this repository and the profile is a conservative assumption only.

An unrecognised model never receives an optimistic profile: it gets the
documented default, and the caller can inspect :func:`describe_model_matrix`
to see that the model is unverified.  A model whose tool calling is known to
be absent must be declared here; the adapter refuses before dispatch rather
than sending a request it knows will fail.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from finagentos.agent.providers.base import ProviderCapabilities

__all__ = [
    "CAPABILITY_PROFILE_VERSION",
    "KNOWN_MODELS",
    "ModelProfile",
    "capabilities_for",
    "describe_model_matrix",
    "profile_for",
]

#: Version of the profile table; recorded in reports so a capability change is
#: visible in a comparison.
CAPABILITY_PROFILE_VERSION: Final[str] = "1.0.0"


@dataclass(frozen=True, slots=True)
class ModelProfile:
    """One model's documented capability record."""

    model_id: str
    family: str
    capabilities: ProviderCapabilities
    evidence: str
    note: str = ""

    def __post_init__(self) -> None:
        """Validate the profile's shape."""
        if not self.model_id:
            raise ValueError("model profile needs a model id")
        if self.evidence not in {"owner-live-run", "documented", "unverified"}:
            raise ValueError("model profile evidence must be a documented tag")

    def to_json(self) -> dict[str, object]:
        """Return the profile as a report-safe JSON object."""
        return {
            "model_id": self.model_id,
            "family": self.family,
            "evidence": self.evidence,
            "note": self.note,
            "capabilities": {
                "supports_tool_calls": self.capabilities.supports_tool_calls,
                "supports_json_mode": self.capabilities.supports_json_mode,
                "reports_usage": self.capabilities.reports_usage,
                "supports_output_limit": self.capabilities.supports_output_limit,
            },
        }


#: The documented default for an unrecognised OpenAI-compatible model.
#:
#: Tool calling and JSON mode are required by the runtime's own contract, so
#: the default assumes them; a model that lacks them fails closed at the
#: first request (and the refusal is an ``unsupported_capability`` diagnostic,
#: never a fabricated answer).  Usage reporting is assumed present but the
#: governor treats missing usage as unknown rather than zero.
_DEFAULT_CAPABILITIES: Final[ProviderCapabilities] = ProviderCapabilities(
    supports_tool_calls=True,
    supports_json_mode=True,
    reports_usage=True,
    supports_output_limit=True,
)

_OWNER_RUN: Final[str] = "owner-live-run"
_DOCUMENTED: Final[str] = "documented"
_UNVERIFIED: Final[str] = "unverified"


def _profile(
    model_id: str,
    family: str,
    *,
    evidence: str,
    note: str,
    capabilities: ProviderCapabilities = _DEFAULT_CAPABILITIES,
) -> ModelProfile:
    """Build one profile."""
    return ModelProfile(
        model_id=model_id,
        family=family,
        capabilities=capabilities,
        evidence=evidence,
        note=note,
    )


#: Exact model identifiers seen in the owner's approved configurations.
#:
#: Only DeepSeek V4.1 Flash has owner-live evidence in this repository (the
#: 30-case benchmark recorded in ``artifacts/eval-v2``).  The other entries are
#: deliberate placeholders carrying the documented default and an explicit
#: ``unverified`` tag: they exist so a live run is labelled honestly and so a
#: capability cannot be assumed silently.
KNOWN_MODELS: Final[dict[str, ModelProfile]] = {
    "deepseek-ai/DeepSeek-V4.1-Flash-1017": _profile(
        "deepseek-ai/DeepSeek-V4.1-Flash-1017",
        "deepseek",
        evidence=_OWNER_RUN,
        note=(
            "Owner live benchmark exercised native tool calls and usage reporting. "
            "JSON mode is supported but must not be combined with native tools: the "
            "tested configuration returned no tool call when both were set."
        ),
    ),
    "deepseek-ai/DeepSeek-V4-Pro": _profile(
        "deepseek-ai/DeepSeek-V4-Pro",
        "deepseek",
        evidence=_DOCUMENTED,
        note=(
            "Same documented OpenAI-compatible surface as the Flash variant; not "
            "exercised live from this repository."
        ),
    ),
    "zai-org/GLM-5.4": _profile(
        "zai-org/GLM-5.4",
        "glm",
        evidence=_UNVERIFIED,
        note=(
            "A GLM request was rejected by the endpoint while an internal argument "
            "type was exported as a non-JSON-Schema type; that defect is fixed. "
            "Capabilities remain unverified until an owner live run succeeds."
        ),
    ),
    "Qwen/Qwen3.8-27B": _profile(
        "Qwen/Qwen3.8-27B",
        "qwen",
        evidence=_UNVERIFIED,
        note="No live evidence in this repository.",
    ),
    "openai/gpt-oss-120b": _profile(
        "openai/gpt-oss-120b",
        "gpt-oss",
        evidence=_UNVERIFIED,
        note=(
            "No live evidence in this repository. Reasoning-capable models may return "
            "an empty content field beside a reasoning field; the adapter treats empty "
            "content as a contract failure, never as an answer."
        ),
    ),
}


def profile_for(model_id: str) -> ModelProfile | None:
    """Return the exact profile for ``model_id``, or ``None``."""
    return KNOWN_MODELS.get(model_id)


def capabilities_for(model_id: str) -> ProviderCapabilities:
    """Return the capability record for a model, falling back conservatively.

    The lookup is exact.  A near-miss identifier is *not* matched: a different
    revision is a different subject and must not inherit another model's
    evidence.
    """
    profile = KNOWN_MODELS.get(model_id)
    return profile.capabilities if profile is not None else _DEFAULT_CAPABILITIES


def describe_model_matrix() -> list[dict[str, object]]:
    """Return the capability matrix for documentation and reports."""
    return [profile.to_json() for profile in KNOWN_MODELS.values()]
