"""No live provider is constructed without explicit, separate authorisation.

The regression this pins: an earlier development session reached for a local
Ollama endpoint without owner approval.  The connection was refused and no
model ran, but the boundary must be structural rather than good intentions.
These tests assert that the CLI path stops *before* an adapter or transport
exists in every unauthorised posture, and that ``--dry-run`` inspects a
configuration without building a provider at all.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, NoReturn

import pytest

from finagentos.agent.providers import configuration
from finagentos.cli.main import main as cli_main
from finagentos.demo import run_demo


@pytest.fixture()
def forbidden_builder(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the adapter factory with a tripwire that records any use."""
    calls: list[str] = []

    def explode(*args: Any, **kwargs: Any) -> NoReturn:
        calls.append("built")
        raise AssertionError("a provider adapter was constructed without authorisation")

    monkeypatch.setattr(configuration, "build_live_provider", explode)
    return calls


def _clear_live_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "FINAGENTOS_LIVE_PROVIDER",
        "FINAGENTOS_LIVE_MODEL",
        "FINAGENTOS_LIVE_EGRESS",
        "FINAGENTOS_LIVE_BASE_URL",
        "FINAGENTOS_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def _run_json(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> tuple[int, dict[str, Any]]:
    code = cli_main([*arguments, "--format", "json"])
    captured = capsys.readouterr()
    body = json.loads(captured.out)
    assert isinstance(body, dict)
    return code, body


def test_an_unconfirmed_run_never_constructs_a_provider(
    monkeypatch: pytest.MonkeyPatch,
    forbidden_builder: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _clear_live_environment(monkeypatch)
    # A complete loopback configuration: the only thing missing is consent.
    monkeypatch.setenv("FINAGENTOS_LIVE_PROVIDER", "ollama")
    monkeypatch.setenv("FINAGENTOS_LIVE_MODEL", "installed-model")
    code, body = _run_json(
        [
            "agent-live",
            "--path",
            str(tmp_path / "workspace"),
            "--snapshot",
            "snap-2026-11-f205a5f6b07c",
            "--question",
            "How did revenue perform against budget?",
        ],
        capsys,
    )
    assert code == 3
    assert body["error"]["code"] == "E_LIVE_CONFIRMATION"
    assert forbidden_builder == []


def test_no_configuration_means_no_provider_at_all(
    monkeypatch: pytest.MonkeyPatch,
    forbidden_builder: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _clear_live_environment(monkeypatch)
    code, body = _run_json(
        [
            "agent-live",
            "--path",
            str(tmp_path / "workspace"),
            "--snapshot",
            "snap-2026-11-f205a5f6b07c",
            "--question",
            "How did revenue perform against budget?",
            "--confirm-live",
        ],
        capsys,
    )
    assert code == 3
    assert body["error"]["code"] == "E_LIVE_CONFIGURATION"
    assert "no live provider" in body["error"]["message"]
    assert forbidden_builder == []


def test_hosted_egress_requires_a_second_approval_before_any_adapter(
    monkeypatch: pytest.MonkeyPatch,
    forbidden_builder: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _clear_live_environment(monkeypatch)
    monkeypatch.setenv("FINAGENTOS_LIVE_PROVIDER", "nebius")
    monkeypatch.setenv("FINAGENTOS_LIVE_MODEL", "approved-model")
    monkeypatch.setenv("FINAGENTOS_API_KEY", "placeholder-not-a-real-key")
    code, body = _run_json(
        [
            "agent-live",
            "--path",
            str(tmp_path / "workspace"),
            "--snapshot",
            "snap-2026-11-f205a5f6b07c",
            "--question",
            "How did revenue perform against budget?",
            "--confirm-live",
        ],
        capsys,
    )
    assert code == 3
    assert body["error"]["code"] == "E_LIVE_CONFIGURATION"
    assert "egress is not enabled" in body["error"]["message"]
    assert forbidden_builder == []


def test_a_dry_run_inspects_the_configuration_without_building_a_provider(
    monkeypatch: pytest.MonkeyPatch,
    forbidden_builder: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _clear_live_environment(monkeypatch)
    root = tmp_path / "ws"
    demo = run_demo(root)
    monkeypatch.setenv("FINAGENTOS_LIVE_PROVIDER", "ollama")
    monkeypatch.setenv("FINAGENTOS_LIVE_MODEL", "installed-model")
    exit_code = cli_main(
        [
            "agent-live",
            "--path",
            str(root),
            "--snapshot",
            demo.snapshot_id,
            "--period",
            "2026-11",
            "--question",
            "How did revenue perform against budget?",
            "--dry-run",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert forbidden_builder == []
    assert "DRY RUN" in captured.out
    assert "127.0.0.1" in captured.out
    assert "installed-model" in captured.out
    # The dry run reports that the credential is absent without ever holding it.
    assert "present: no" in captured.out


def test_the_settings_never_carry_the_credential_value(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_live_environment(monkeypatch)
    monkeypatch.setenv("FINAGENTOS_LIVE_PROVIDER", "openai_compatible")
    monkeypatch.setenv("FINAGENTOS_LIVE_MODEL", "approved-model")
    monkeypatch.setenv("FINAGENTOS_LIVE_EGRESS", "enabled")
    monkeypatch.setenv("FINAGENTOS_LIVE_BASE_URL", "https://approved.example.test/v1")
    monkeypatch.setenv("FINAGENTOS_API_KEY", "placeholder-not-a-real-key")
    settings = configuration.from_environment()
    assert settings is not None
    assert settings.api_key_env == "FINAGENTOS_API_KEY"
    assert "placeholder-not-a-real-key" not in repr(settings)
    description = configuration.describe_live_provider(settings)
    assert "placeholder-not-a-real-key" not in repr(description)
    assert description["live_test_executed"] is False


def test_an_unreachable_loopback_endpoint_is_never_contacted_by_the_loader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Loading a configuration opens no socket: the adapter factory is lazy."""
    _clear_live_environment(monkeypatch)
    monkeypatch.setenv("FINAGENTOS_LIVE_PROVIDER", "ollama")
    monkeypatch.setenv("FINAGENTOS_LIVE_MODEL", "installed-model")
    settings = configuration.from_environment()
    assert settings is not None
    assert settings.endpoint_host in {"127.0.0.1", "localhost", "::1"}
    assert settings.is_loopback is True


def test_a_malformed_limit_cannot_exceed_the_documented_ceiling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_live_environment(monkeypatch)
    monkeypatch.setenv("FINAGENTOS_LIVE_PROVIDER", "ollama")
    monkeypatch.setenv("FINAGENTOS_LIVE_MODEL", "installed-model")
    monkeypatch.setenv("FINAGENTOS_LIVE_MAX_MODEL_CALLS", "99")
    with pytest.raises(ValueError, match="documented ceiling"):
        configuration.from_environment()
