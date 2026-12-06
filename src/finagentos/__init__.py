"""FinAgentOS — deterministic financial analysis workspace.

FinAgentOS is a modular monolith: one Python package over one SQLite file per
workspace, with a CLI, an HTTP API and a browser UI served from the same
process.  See ``docs/ARCHITECTURE.md`` for the full design.

Status: **under development**.  This package currently provides the project
skeleton only (milestone B0).  No financial calculation, ingestion, reporting
or AI functionality is implemented yet.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.0.0"
