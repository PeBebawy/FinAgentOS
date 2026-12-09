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
  unexplained remainder and rounding residual (AC-4.1-AC-4.5);
* :func:`contributions` — deterministic, reconciled contribution ranking
  with materiality aggregation and source-row drill-through (AC-5.1-AC-5.5).

Data quality is later B4 scope and intentionally absent here.
"""

from __future__ import annotations

from finagentos.kernel.aggregate import (
    AggregateMargin,
    AggregateMetric,
    AggregateStatus,
    aggregate_margin,
    aggregate_metric,
    period_window,
    quarter_to_date,
    year_to_date,
)
from finagentos.kernel.contributions import (
    DEFAULT_MATERIALITY_RATE,
    Contribution,
    ContributionEvidence,
    ContributionRanking,
    RankingStatus,
    contributions,
    drill_through,
)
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
from finagentos.kernel.forecast import (
    ForecastAssumption,
    ForecastCell,
    ForecastResult,
    ForecastStatus,
    driver_forecast,
)
from finagentos.kernel.margins import (
    MarginKind,
    MarginLine,
    margin_lines,
)
from finagentos.kernel.mix import MixAccount, MixAnalysis, MixStatus, mix_analysis
from finagentos.kernel.pnl import (
    LineKind,
    MissingReason,
    PnlLine,
    PnlStatement,
    articulation_residual,
    cost_of_goods_total,
    operating_expenses_total,
    pnl_lines,
    revenue_total,
    revenue_variance,
    section_total,
)
from finagentos.kernel.scenario import (
    ModelVersionComparison,
    ModelVersionLine,
    ScenarioComparison,
    ScenarioLine,
    ScenarioStatus,
    compare_datasets,
    compare_model_versions,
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
    "DEFAULT_MATERIALITY_RATE",
    "PERCENTAGE_DECIMALS",
    "AccountValue",
    "AggregateMargin",
    "AggregateMetric",
    "AggregateStatus",
    "AmbiguousDatasetError",
    "Contribution",
    "ContributionEvidence",
    "ContributionRanking",
    "CurrencyConsistencyError",
    "DataIntegrityError",
    "Dataset",
    "Decomposition",
    "DriverAssumption",
    "DuplicateDatasetLabelError",
    "ForecastAssumption",
    "ForecastCell",
    "ForecastResult",
    "ForecastStatus",
    "InvalidComparisonBasisError",
    "KernelError",
    "KernelLineage",
    "KernelRow",
    "LineKind",
    "MarginKind",
    "MarginLine",
    "MissingReason",
    "MixAccount",
    "MixAnalysis",
    "MixStatus",
    "ModelVersionComparison",
    "ModelVersionLine",
    "PnlLine",
    "PnlStatement",
    "RankingStatus",
    "ScenarioComparison",
    "ScenarioLine",
    "ScenarioStatus",
    "Snapshot",
    "UnknownAccountError",
    "UnknownBatchError",
    "VarianceLine",
    "aggregate_margin",
    "aggregate_metric",
    "articulation_residual",
    "build_snapshot",
    "compare_datasets",
    "compare_model_versions",
    "contributions",
    "cost_of_goods_total",
    "decompose",
    "decomposition_lines",
    "drill_through",
    "driver_forecast",
    "margin_lines",
    "mix_analysis",
    "operating_expenses_total",
    "period_window",
    "pnl_lines",
    "presented_percentage",
    "quarter_to_date",
    "residual_bound_minor_units",
    "resolve_dataset",
    "revenue_total",
    "revenue_variance",
    "section_total",
    "snapshot_from_reader",
    "state_digest",
    "variance_lines",
    "year_to_date",
]
