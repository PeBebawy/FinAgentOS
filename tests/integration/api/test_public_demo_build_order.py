"""The static demo build order cannot silently lose its generated fixture.

Regression for a real defect: the Vite demo build used ``emptyOutDir: true``,
so rebuilding the bundle after generating the fixture deleted ``data/`` and
left a complete-looking demo with no financial data.  The demo build must keep
the generated directory, and the fixture generator must never remove the
bundle it is placed beside.
"""

from __future__ import annotations

from pathlib import Path

from finagentos.demo.public_demo import build_public_demo

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
VITE_CONFIG = REPOSITORY_ROOT / "web" / "vite.demo.config.ts"


def test_vite_demo_build_does_not_empty_the_output_directory() -> None:
    text = VITE_CONFIG.read_text(encoding="utf-8")
    assert "emptyOutDir: false" in text
    assert "emptyOutDir: true" not in text


def test_fixture_generation_preserves_an_existing_bundle(tmp_path: Path) -> None:
    output = tmp_path / "dist"
    (output / "assets").mkdir(parents=True)
    index = output / "index.html"
    index.write_text(
        '<!doctype html><html><body><script src="/assets/x.js"></script></body></html>',
        encoding="utf-8",
    )
    asset = output / "assets" / "x.js"
    asset.write_text("console.log('bundle');\n", encoding="utf-8")

    build_public_demo(output, workspace_root=tmp_path / "workspace")

    assert index.is_file()
    assert asset.is_file()
    assert (output / "data" / "demo-fixture.json").is_file()
    assert (output / "data" / "reports" / "management-report.html").is_file()
