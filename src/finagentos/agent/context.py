"""The narrow, read-only financial context the tools are allowed to see.

The agent package deliberately cannot import ``finagentos.data``: the write
path is not reachable from any agent module (rule R3).  The application
service opens a genuinely read-only workspace (``mode=ro`` +
``PRAGMA query_only``), verifies the snapshot digest and the trusted fact
pack, and passes an implementation of this protocol to the runtime.

Every method returns already-canonical data copied from kernel output:
monetary values are decimal strings, never floats, and no method computes a
financial number.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from finagentos.agent.errors import ToolExecutionError
from finagentos.verify.fact_pack import FactPack

__all__ = ["FinancialContext", "UnsupportedComparison"]


class UnsupportedComparison(ToolExecutionError):
    """The requested periods or bases cannot be compared on this snapshot."""

    default_code = "E_TOOL_UNSUPPORTED_COMPARISON"


@runtime_checkable
class FinancialContext(Protocol):
    """A read-only, verified view of one financial snapshot."""

    @property
    def workspace_id(self) -> str:
        """Return the bound workspace id."""
        ...

    @property
    def snapshot_id(self) -> str:
        """Return the bound snapshot id."""
        ...

    @property
    def state_digest(self) -> str:
        """Return the digest the context has verified."""
        ...

    @property
    def period(self) -> str:
        """Return the default reporting period."""
        ...

    @property
    def currency(self) -> str:
        """Return the snapshot currency."""
        ...

    @property
    def comparison_basis(self) -> str:
        """Return the recorded comparison basis."""
        ...

    @property
    def available_periods(self) -> tuple[str, ...]:
        """Return the periods the snapshot supports."""
        ...

    def assert_trusted(self) -> None:
        """Re-verify the binding, or raise :class:`ContextTrustError`."""
        ...

    def describe(self) -> dict[str, object]:
        """Return bounded snapshot metadata (no file paths, no SQL)."""
        ...

    def pnl(self, period: str, *, section: str | None = None) -> dict[str, object]:
        """Return the authoritative P&L lines for one period."""
        ...

    def budget_variance(
        self,
        period: str,
        *,
        account: str | None = None,
        min_abs: str | None = None,
    ) -> dict[str, object]:
        """Return exact actual-vs-budget variance lines."""
        ...

    def cost_drivers(
        self,
        period: str,
        *,
        account: str | None = None,
        threshold: str | None = None,
        top_n: int | None = None,
    ) -> dict[str, object]:
        """Return the deterministic contribution ranking."""
        ...

    def decomposition(self, period: str, *, account: str) -> dict[str, object]:
        """Return rate/volume decomposition for one account."""
        ...

    def compare_periods(
        self, *, metric: str, period: str, basis: str, prior_period: str
    ) -> dict[str, object]:
        """Return an explicit, compatible two-period comparison."""
        ...

    def data_quality(self, period: str) -> dict[str, object]:
        """Return recorded data-quality counts, warnings and limitations."""
        ...

    def source_evidence(
        self, *, cell_key: str | None = None, contribution_id: str | None = None
    ) -> dict[str, object]:
        """Return bounded lineage and source-row evidence."""
        ...

    def fact_pack(self) -> FactPack:
        """Return the authenticated fact pack used for claim verification."""
        ...

    def window_summary(self, *, metric: str, window: str) -> dict[str, object]:
        """Return one authenticated multi-period result of the bound period."""
        ...

    def financial_metric(self, *, metric: str, period: str) -> dict[str, object]:
        """Return one compact, authenticated monthly financial metric."""
        ...
