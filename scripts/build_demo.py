#!/usr/bin/env python
"""Reproducible clean build of the offline static public demo.

The demo has two artefacts that used to race: the Vite bundle (``index.html``
and ``assets/``) and the generated fixture (``data/``).  Running them in the
wrong order left a complete-looking bundle with no financial data.  This script
removes the output once, then builds in the only correct order:

1. ``npm run build:demo`` in ``web/``  (TypeScript check + Vite bundle)
2. ``python -m finagentos public-demo --out demo_site/dist`` (fixture + reports)

It never contacts a network and never reads a credential.  Node and the
project's Python interpreter must already be installed; the script does not
install anything.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
WEB = REPOSITORY_ROOT / "web"
DIST = REPOSITORY_ROOT / "demo_site" / "dist"


def main() -> int:
    """Run the clean demo build in the documented order."""
    if shutil.which("npm") is None:
        print("npm was not found on PATH; the web bundle cannot be built", file=sys.stderr)
        return 2
    npm = shutil.which("npm")
    if npm is None:  # pragma: no cover - second check for type narrowing
        print("npm was not found on PATH", file=sys.stderr)
        return 2
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True, exist_ok=True)
    print(f"[build-demo] building the Vite bundle in {WEB}")
    npm_command = [npm, "run", "build:demo"]
    if os.name == "nt":
        # npm is a .cmd shim on Windows; CreateProcess cannot execute it directly.
        npm_command = ["cmd", "/c", *npm_command]
    subprocess.run(npm_command, cwd=WEB, check=True)
    print(f"[build-demo] generating the offline fixture in {DIST}")
    subprocess.run(
        [sys.executable, "-m", "finagentos", "public-demo", "--out", str(DIST)],
        cwd=REPOSITORY_ROOT,
        check=True,
    )
    index = DIST / "index.html"
    fixture = DIST / "data" / "demo-fixture.json"
    if not index.is_file() or not fixture.is_file():
        print(
            "[build-demo] the build is incomplete: index.html or the fixture is missing",
            file=sys.stderr,
        )
        return 1
    print(f"[build-demo] complete: {index} and {fixture}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
