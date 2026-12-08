"""Entry point for ``python -m finagentos.api``."""

from __future__ import annotations

import sys

from finagentos.api.app import main

if __name__ == "__main__":
    sys.exit(main())
