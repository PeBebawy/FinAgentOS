"""FinAgentOS — deterministic financial analysis workspace.

FinAgentOS is a modular monolith: one Python package over one SQLite file per
workspace, with a CLI, an HTTP API and a browser UI served from the same
process.  See ``docs/ARCHITECTURE.md`` for the full design.

Status: **v0.1 release candidate**.  The package now provides the deterministic
financial core and a local command-line application: exact money and the
domain rules, the P&L/variance/margin/contribution/driver kernel, CSV/XLSX
ingestion, SQLite storage with versioned snapshots, typed-claim verification
and the append-only claim ledger, HTML/Markdown/CSV reporting, independent
recomputation, and the synthetic demo.  The planned HTTP API, React UI and
live AI agent are not implemented.

The domain rules are documented in ``docs/FINANCIAL-MODEL.md``; the CLI
contract is in ``docs/CLI.md`` and the v0.1 acceptance matrix in
``docs/RELEASE-READINESS.md``.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "1.0.0rc1"
