"""Trusted configuration for an owner-authorised live provider test.

This is the only place the application reads provider settings.  Nothing here
opens a socket; it validates an approved endpoint, resolves the credential by
*name* from the environment, and applies the documented execution ceilings.
A model can never influence any of these values: they are fixed at
construction from the process environment.

Environment contract (read at process start, never sent to the browser):

``FINAGENTOS_LIVE_PROVIDER``
    ``ollama``, ``nebius`` or ``openai_compatible``.  Unset means "no live
    provider"; the scripted demonstration remains the only enabled mode.
``FINAGENTOS_LIVE_MODEL``
    The approved model identifier.  Required when a provider is selected.
``FINAGENTOS_API_KEY``
    Credential material for a hosted endpoint.  Only the environment is read;
    the value is stored on the provider config with ``repr=False`` and is
    never written to an audit record, response or log.
``FINAGENTOS_LIVE_EGRESS``
    ``enabled`` is required before a non-loopback endpoint may be used.
``FINAGENTOS_LIVE_BASE_URL``
    Optional for ``openai_compatible``: the owner-approved https endpoint.
    For ``ollama`` and ``nebius`` the documented endpoint is fixed.
``FINAGENTOS_LIVE_MAX_MODEL_CALLS`` / ``..._MAX_TOOL_CALLS`` /
``FINAGENTOS_LIVE_MAX_TOKENS`` / ``FINAGENTOS_LIVE_MAX_WALL_SECONDS``
    Optional stricter limits; they may only tighten the documented ceilings.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final
from urllib.parse import urlsplit

from finagentos.agent.providers.http import HttpTransport, normalise_base_url
from finagentos.agent.providers.openai_compatible import (
    DEFAULT_OLLAMA_BASE_URL,
    NEBIUS_BASE_URL,
    OpenAICompatibleProvider,
    nebius_provider,
    ollama_provider,
)

__all__ = [
    "CEILINGS",
    "LiveProviderSettings",
    "build_live_provider",
    "describe_live_provider",
    "from_environment",
]

#: Documented architectural ceilings (ARCHITECTURE.md / PRD agent limits).
CEILINGS: Final[dict[str, int]] = {
    "model_calls": 8,
    "tool_calls": 20,
    "tokens": 32_000,
    "wall_seconds": 120,
}

_API_KEY_ENV: Final[str] = "FINAGENTOS_API_KEY"
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True, slots=True)
class LiveProviderSettings:
    """Validated, credential-free description of one live configuration."""

    provider_id: str
    model: str
    base_url: str
    allow_external: bool
    api_key_env: str | None = field(default=_API_KEY_ENV, repr=False)
    max_model_calls: int = CEILINGS["model_calls"]
    max_tool_calls: int = CEILINGS["tool_calls"]
    max_tokens: int = CEILINGS["tokens"]
    max_wall_seconds: float = float(CEILINGS["wall_seconds"])
    timeout_seconds: float = 30.0
    max_output_tokens: int = 2048

    @property
    def is_loopback(self) -> bool:
        """Return whether the endpoint stays on this machine."""
        host = (urlsplit(self.base_url).hostname or "").lower()
        return host in _LOOPBACK_HOSTS

    @property
    def endpoint_host(self) -> str:
        """Return the host only — never the full URL with query or credentials."""
        return (urlsplit(self.base_url).hostname or "").lower()


def _int_env(env: Mapping[str, str], name: str, default: int, ceiling: int) -> int:
    """Read an integer environment limit and refuse anything above the ceiling."""
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if value < 1:
        raise ValueError(f"{name} must be positive")
    if value > ceiling:
        raise ValueError(f"{name} must not exceed the documented ceiling of {ceiling}")
    return value


def _approved_endpoint(provider_id: str, env: Mapping[str, str]) -> str:
    """Return the fixed endpoint for an approved provider id."""
    if provider_id == "ollama":
        return DEFAULT_OLLAMA_BASE_URL
    if provider_id == "nebius":
        return NEBIUS_BASE_URL
    if provider_id == "openai_compatible":
        raw = env.get("FINAGENTOS_LIVE_BASE_URL", "").strip()
        if not raw:
            raise ValueError(
                "FINAGENTOS_LIVE_BASE_URL is required for the openai_compatible provider"
            )
        parts = urlsplit(raw)
        if parts.scheme != "https" and (parts.hostname or "").lower() not in _LOOPBACK_HOSTS:
            raise ValueError("an external OpenAI-compatible endpoint must use https")
        if parts.query or parts.fragment or parts.username or parts.password:
            raise ValueError("the approved base URL must not carry query, fragment or credentials")
        return raw
    raise ValueError(f"unknown live provider {provider_id!r}")


def from_environment(
    env: Mapping[str, str] | None = None,
    *,
    provider_id: str | None = None,
) -> LiveProviderSettings | None:
    """Read and validate the live-provider configuration.

    Returns ``None`` when no provider is selected, so the default posture is
    the offline scripted demonstration.  Never returns or stores the API key
    itself — only the name of the environment variable that holds it.

    Raises:
        ValueError: the configuration is incomplete, unapproved or exceeds a
            documented ceiling.
    """
    source = os.environ if env is None else env
    chosen = (provider_id or source.get("FINAGENTOS_LIVE_PROVIDER", "")).strip()
    if not chosen:
        return None
    if chosen not in {"ollama", "nebius", "openai_compatible"}:
        raise ValueError(f"live provider {chosen!r} is not approved")

    model = source.get("FINAGENTOS_LIVE_MODEL", "").strip()
    if not model:
        raise ValueError("FINAGENTOS_LIVE_MODEL is required for a live provider")

    base_url = _approved_endpoint(chosen, source)
    host = (urlsplit(base_url).hostname or "").lower()
    external = host not in _LOOPBACK_HOSTS
    egress = source.get("FINAGENTOS_LIVE_EGRESS", "").strip().lower() == "enabled"
    if external and not egress:
        raise ValueError(
            "external provider egress is not enabled; set FINAGENTOS_LIVE_EGRESS=enabled "
            "only after the owner approves the endpoint and data set"
        )
    if external and not source.get(_API_KEY_ENV, "").strip():
        raise ValueError(f"{_API_KEY_ENV} is required for an external provider")

    return LiveProviderSettings(
        provider_id=chosen,
        model=model,
        base_url=normalise_base_url(base_url),
        allow_external=external and egress,
        api_key_env=None if not external else _API_KEY_ENV,
        max_model_calls=_int_env(
            source,
            "FINAGENTOS_LIVE_MAX_MODEL_CALLS",
            CEILINGS["model_calls"],
            CEILINGS["model_calls"],
        ),
        max_tool_calls=_int_env(
            source, "FINAGENTOS_LIVE_MAX_TOOL_CALLS", CEILINGS["tool_calls"], CEILINGS["tool_calls"]
        ),
        max_tokens=_int_env(
            source, "FINAGENTOS_LIVE_MAX_TOKENS", CEILINGS["tokens"], CEILINGS["tokens"]
        ),
        max_wall_seconds=float(
            _int_env(
                source,
                "FINAGENTOS_LIVE_MAX_WALL_SECONDS",
                CEILINGS["wall_seconds"],
                CEILINGS["wall_seconds"],
            )
        ),
        timeout_seconds=float(_int_env(source, "FINAGENTOS_LIVE_TIMEOUT_SECONDS", 30, 120)),
        max_output_tokens=_int_env(source, "FINAGENTOS_LIVE_MAX_OUTPUT_TOKENS", 2048, 8192),
    )


def build_live_provider(
    settings: LiveProviderSettings,
    *,
    env: Mapping[str, str] | None = None,
    transport: HttpTransport | None = None,
) -> OpenAICompatibleProvider:
    """Construct the adapter for a validated configuration.

    The endpoint and model come only from ``settings``; neither the model nor
    the browser can supply a URL.  A hosted provider receives the credential
    from the environment at this point and nowhere else.
    """
    source = os.environ if env is None else env
    if settings.provider_id == "ollama":
        return ollama_provider(
            settings.model,
            base_url=settings.base_url,
            transport=transport,
            timeout_seconds=settings.timeout_seconds,
            model_capabilities=None,
        )
    key = source.get(settings.api_key_env or _API_KEY_ENV, "").strip()
    if not key:
        raise ValueError(f"{settings.api_key_env or _API_KEY_ENV} is not set")
    if settings.provider_id == "openai_compatible":
        from finagentos.agent.providers.capabilities import capabilities_for
        from finagentos.agent.providers.openai_compatible import OpenAICompatibleConfig

        capabilities = capabilities_for(settings.model)
        return OpenAICompatibleProvider(
            OpenAICompatibleConfig(
                provider_id=settings.provider_id,
                base_url=settings.base_url,
                model=settings.model,
                api_key=key,
                api_key_env=settings.api_key_env or _API_KEY_ENV,
                allow_external=settings.allow_external,
                timeout_seconds=settings.timeout_seconds,
                max_output_tokens=settings.max_output_tokens,
                capabilities=capabilities,
                transport=transport,
            )
        )
    return nebius_provider(
        settings.model,
        api_key=key,
        base_url=settings.base_url,
        egress_confirmed=settings.allow_external,
        transport=transport,
        timeout_seconds=settings.timeout_seconds,
    )


def _public_capabilities(model: str) -> dict[str, object]:
    """Return a browser-safe capability record for one configured model."""
    from finagentos.agent.providers.capabilities import capabilities_for, profile_for

    profile = profile_for(model)
    capabilities = capabilities_for(model)
    return {
        "supports_tool_calls": capabilities.supports_tool_calls,
        "supports_json_mode": capabilities.supports_json_mode,
        "reports_usage": capabilities.reports_usage,
        "supports_output_limit": capabilities.supports_output_limit,
        "evidence": None if profile is None else profile.evidence,
        "profile_known": profile is not None,
    }


def describe_live_provider(settings: LiveProviderSettings | None) -> dict[str, object]:
    """Return a browser-safe description: no key, no query, no header.

    A configured external provider is reported as configured but **not**
    live-tested; the UI must not imply that a model was contacted.
    """
    if settings is None:
        return {
            "configured": False,
            "provider_id": None,
            "model": None,
            "endpoint_host": None,
            "egress": "disabled",
            "live_test_executed": False,
            "limits": dict(CEILINGS),
        }
    return {
        "configured": True,
        "provider_id": settings.provider_id,
        "model": settings.model,
        "endpoint_host": settings.endpoint_host,
        "egress": "enabled" if settings.allow_external else "loopback-only",
        "live_test_executed": False,
        "capabilities": _public_capabilities(settings.model),
        "limits": {
            "model_calls": settings.max_model_calls,
            "tool_calls": settings.max_tool_calls,
            "tokens": settings.max_tokens,
            "wall_seconds": settings.max_wall_seconds,
        },
    }
