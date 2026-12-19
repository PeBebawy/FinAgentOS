"""FinAgentOS - deterministic financial intelligence workspace.

FinAgentOS combines an exact-decimal financial kernel, SQLite workspaces,
a command-line application, FastAPI backend and React browser interface.

Financial analysis includes P&L, budget variance, profitability, cost
drivers, forecasting, scenario analysis and source evidence.

The bounded AI agent retrieves authoritative financial facts through
read-only tools. An independent verifier checks typed financial claims
against authenticated evidence.

The application supports local operation, synthetic demonstrations and
explicitly authorized hosted model integrations.

See the repository documentation for architecture, installation,
verification, evaluation results and known limitations.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "1.0.1"
