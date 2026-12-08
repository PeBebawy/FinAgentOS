"""The live-provider CLI path refuses to run without explicit authorisation.

These tests never contact a provider: both cases stop before any adapter is
constructed, so no socket is opened.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _run(arguments: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "finagentos", *arguments, "--format", "json"],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        cwd=REPO_ROOT,
    )


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in (
        "FINAGENTOS_LIVE_PROVIDER",
        "FINAGENTOS_LIVE_MODEL",
        "FINAGENTOS_LIVE_EGRESS",
        "FINAGENTOS_LIVE_BASE_URL",
        "FINAGENTOS_API_KEY",
    ):
        env.pop(name, None)
    return env


def test_live_run_requires_the_confirmation_flag() -> None:
    completed = _run(
        [
            "agent-live",
            "--path",
            str(REPO_ROOT / "finagentos-workspaces" / "northwind-demo"),
            "--snapshot",
            "snap-2026-11-f205a5f6b07c",
            "--period",
            "2026-11",
            "--question",
            "How did revenue perform against budget?",
        ],
        _clean_env(),
    )
    assert completed.returncode == 3
    body = json.loads(completed.stdout)
    assert body["error"]["code"] == "E_LIVE_CONFIRMATION"


def test_live_run_requires_a_configured_provider() -> None:
    completed = _run(
        [
            "agent-live",
            "--path",
            str(REPO_ROOT / "finagentos-workspaces" / "northwind-demo"),
            "--snapshot",
            "snap-2026-11-f205a5f6b07c",
            "--period",
            "2026-11",
            "--question",
            "How did revenue perform against budget?",
            "--confirm-live",
        ],
        _clean_env(),
    )
    assert completed.returncode == 3
    body = json.loads(completed.stdout)
    assert body["error"]["code"] == "E_LIVE_CONFIGURATION"
    assert "no live provider" in body["error"]["message"]


def test_hosted_configuration_refuses_egress_without_approval() -> None:
    env = _clean_env()
    env.update(
        {
            "FINAGENTOS_LIVE_PROVIDER": "nebius",
            "FINAGENTOS_LIVE_MODEL": "approved-model",
            "FINAGENTOS_API_KEY": "test-key",
        }
    )
    completed = _run(
        [
            "agent-live",
            "--path",
            str(REPO_ROOT / "finagentos-workspaces" / "northwind-demo"),
            "--snapshot",
            "snap-2026-11-f205a5f6b07c",
            "--period",
            "2026-11",
            "--question",
            "How did revenue perform against budget?",
            "--confirm-live",
        ],
        env,
    )
    assert completed.returncode == 3
    body = json.loads(completed.stdout)
    assert body["error"]["code"] == "E_LIVE_CONFIGURATION"
    assert "egress is not enabled" in body["error"]["message"]
