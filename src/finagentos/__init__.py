"""FinAgentOS — deterministic financial analysis workspace.

FinAgentOS is a modular monolith: one Python package over one SQLite file per
workspace, with a CLI, an HTTP API and a browser UI served from the same
process.  See ``docs/ARCHITECTURE.md`` for the full design.

Status: **under development**.  This package currently provides the project
skeleton (milestone B0) and the financial domain layer (milestone B1): exact
money and currency values, monthly periods and fiscal-year labelling,
accounts and sign conventions, variance favourability, rounding, and
canonical serialization with digests.  No ingestion, P&L engine, reporting
or AI functionality is implemented yet.

The domain rules the layer enforces are documented in
``docs/FINANCIAL-MODEL.md``.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.0.0"
