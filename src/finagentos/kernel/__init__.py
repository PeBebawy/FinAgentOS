"""FinAgentOS deterministic financial calculation kernel.

The kernel is the only component that computes a financial value
(AGENTS.md rule 8): CLI, API, UI and agent read its output; they never
recompute it.  It is a pure function layer over explicit, in-memory input
datasets (ARCHITECTURE.md §7): no clock, no network, no randomness, and no
silent combination of actual, budget or scenario datasets.

Milestone B3 scope (docs/ARCHITECTURE.md §17):

* :func:`build_snapshot` — explicit datasets over a chart of accounts;
* :func:`pnl_lines` — monthly P&L articulation (AC-3.1);
* :func:`variance_lines` — budget vs actual with favourability (AC-3.2,
  AC-3.3, AC-3.6);
* :func:`margin_lines` — gross and operating margins with their
  actual-vs-budget difference in percentage points;
* :func:`state_digest` — deterministic digest of the snapshot inputs
  (NFR-13);
* :func:`decompose` — rate/volume decomposition with an explicit
  unexplained remainder and rounding residual (AC-4.1-AC-4.5).

Contribution ranking and data quality are later B5/B4 scope and
intentionally absent here.
"""

from __future__ import annotations

from finagentos.kernel.decomposition import (
    Decomposition,
    decompose,
    decomposition_lines,
    residual_bound_minor_units,
)
from finagentos.kernel.digest import state_digest
from finagentos.kernel.errors import (
    AmbiguousDatasetError,
    CurrencyConsistencyError,
    DataIntegrityError,
    DuplicateDatasetLabelError,
    InvalidComparisonBasisError,
    KernelError,
    UnknownAccountError,
    UnknownBatchError,
)
from finagentos.kernel.margins import (
    MarginKind,
    MarginLine,
    margin_lines,
)
from finagentos.kernel.pnl import (
    LineKind,
    MissingReason,
    PnlLine,
    PnlStatement,
    articulation_residual,
    pnl_lines,
)
from finagentos.kernel.snapshot import (
    DATASET_KIND_ACTUAL,
    DATASET_KIND_BUDGET,
    DATASET_KIND_SCENARIO,
    DATASET_KINDS,
    AccountValue,
    Dataset,
    DriverAssumption,
    KernelLineage,
    KernelRow,
    Snapshot,
    build_snapshot,
    resolve_dataset,
    snapshot_from_reader,
)
from finagentos.kernel.variance import (
    PERCENTAGE_DECIMALS,
    VarianceLine,
    presented_percentage,
    variance_lines,
)

__all__ = [
    "DATASET_KINDS",
    "DATASET_KIND_ACTUAL",
    "DATASET_KIND_BUDGET",
    "DATASET_KIND_SCENARIO",
    "PERCENTAGE_DECIMALS",
    "AccountValue",
    "AmbiguousDatasetError",
    "CurrencyConsistencyError",
    "DataIntegrityError",
    "Dataset",
    "Decomposition",
    "DriverAssumption",
    "DuplicateDatasetLabelError",
    "InvalidComparisonBasisError",
    "KernelError",
    "KernelLineage",
    "KernelRow",
    "LineKind",
    "MarginKind",
    "MarginLine",
    "MissingReason",
    "PnlLine",
    "PnlStatement",
    "Snapshot",
    "UnknownAccountError",
    "UnknownBatchError",
    "VarianceLine",
    "articulation_residual",
    "build_snapshot",
    "decompose",
    "decomposition_lines",
    "margin_lines",
    "pnl_lines",
    "presented_percentage",
    "residual_bound_minor_units",
    "resolve_dataset",
    "snapshot_from_reader",
    "state_digest",
    "variance_lines",
]
