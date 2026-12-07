"""Command-line interface (B8).

A thin, dependency-free (standard-library ``argparse``) front end over the
application services.  It contains no financial arithmetic: every number is
copied from a kernel/report value and money crosses the wire as a decimal
string.  Exit codes and the JSON envelope are the documented AC-10.2/10.3
contract.
"""

from __future__ import annotations

import contextlib

from finagentos.cli.main import main

__all__ = ["main"]


if __name__ == "__main__":  # pragma: no cover
    with contextlib.suppress(KeyboardInterrupt):
        raise SystemExit(main())
