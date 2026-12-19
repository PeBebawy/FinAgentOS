"""The built static demo bundle cannot reach a backend, a model or a credential.

The check runs against a local build output (``demo_site/dist``), which is a
generated, git-ignored artefact. When the bundle has not been built in this
checkout the test is skipped rather than passing vacuously.
"""

from __future__ import annotations

from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[3] / "demo_site" / "dist"

pytestmark = pytest.mark.skipif(
    not (DIST / "index.html").is_file(), reason="the static demo bundle has not been built"
)

#: Substrings that would indicate a live backend, provider or secret in a
#: bundle that is supposed to be self-contained and credential-free.
FORBIDDEN = (
    "/api/v1",
    "127.0.0.1:8000",
    "localhost:11434",
    "127.0.0.1:11434",
    "api.openai.com",
    "api.nebius",
    "tokenfactory",
    "FINAGENTOS_API_KEY",
    "X-FinAgentOS-Token",
    "Bearer ",
    "sk-",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def test_the_bundle_is_a_static_shell() -> None:
    html = _text(DIST / "index.html")
    assert "<script" in html
    # Frozen at build time by Vite's `base`; a subpath deploy is built with
    # FAOS_DEMO_BASE. Only external origins would be unacceptable here.
    assert "http://" not in html and "https://" not in html
    assert (DIST / "data" / "demo-fixture.json").is_file()
    assert (DIST / "data" / "reports" / "management-report.html").is_file()


def test_no_script_references_a_backend_provider_or_credential() -> None:
    scripts = sorted((DIST / "assets").glob("*.js"))
    assert scripts, "the demo JavaScript bundle is missing"
    assert any("data/demo-fixture.json" in _text(path) for path in scripts), (
        "the static fixture loader was not included in the bundle"
    )
    for path in scripts + sorted((DIST / "assets").glob("*.css")):
        text = _text(path)
        for marker in FORBIDDEN:
            assert marker not in text, f"{path.name} references {marker!r}"


def test_the_precomputed_reports_are_self_contained() -> None:
    report = _text(DIST / "data" / "reports" / "management-report.html")
    assert "<script" not in report.lower()
    for scheme in ("http://", "https://"):
        assert scheme not in report, scheme


def test_the_fixture_is_labelled_precomputed() -> None:
    fixture = _text(DIST / "data" / "demo-fixture.json")
    assert '"fixture_kind": "precomputed-static-demo"' in fixture
    assert "scripted (simulated" in fixture
