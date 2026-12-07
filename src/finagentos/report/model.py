"""Immutable data model of a management report (B7.1).

Every value here is copied from a kernel output or a verification result.
The model holds exact ``Decimal`` values; formatting happens only in the
HTML/CSV exporters.  Nothing in this module computes a financial value.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

__all__ = [
    "ClaimView",
    "ContributionRow",
    "DataQualityRow",
    "DecompositionRow",
    "ManagementReport",
    "MarginRow",
    "PnlRow",
    "ReportMetadata",
    "ResidualRow",
    "VarianceRow",
    "VerificationSummary",
]

TEMPLATE_ID: Final[str] = "finagentos.management.v1"


@dataclass(frozen=True, slots=True)
class ReportMetadata:
    """Identity of one report and the snapshot it describes."""

    title: str
    period: str
    currency: str
    currency_exponent: int
    snapshot_id: str
    state_digest: str
    model_version: str
    template_id: str
    verification_version: str
    report_date: str | None = None


@dataclass(frozen=True, slots=True)
class PnlRow:
    """One P&L line, actual and budget, exactly as the kernel produced it."""

    account_code: str | None
    account_name: str
    account_type: str
    kind: str
    actual: Decimal | None
    budget: Decimal | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class VarianceRow:
    """One budget-vs-actual variance line."""

    account_code: str | None
    account_name: str
    actual: Decimal | None
    budget: Decimal | None
    variance: Decimal | None
    variance_pct: Decimal | None
    direction: str
    reason: str | None
    material: bool = False


@dataclass(frozen=True, slots=True)
class MarginRow:
    """One margin line with its two sides and their difference."""

    kind: str
    label: str
    actual: Decimal | None
    budget: Decimal | None
    difference: Decimal | None
    direction: str
    reason_actual: str | None
    reason_budget: str | None


@dataclass(frozen=True, slots=True)
class ContributionRow:
    """One ranked contribution or the aggregated signed "other" row."""

    rank: int | None
    account_id: str | None
    account_name: str
    signed_impact: Decimal
    favourability: str
    evidence_rows: tuple[str, ...]
    is_other: bool


@dataclass(frozen=True, slots=True)
class DecompositionRow:
    """One rate/volume decomposition and its rounding residual."""

    account_code: str
    account_name: str
    total: Decimal | None
    rate: Decimal | None
    volume: Decimal | None
    unexplained: Decimal | None
    residual: Decimal | None
    residual_bound: Decimal | None
    unit: str | None
    has_drivers: bool
    reason: str | None


@dataclass(frozen=True, slots=True)
class ResidualRow:
    """One unexplained or rounding residual, with its admissible bound."""

    label: str
    value: Decimal | None
    bound: Decimal | None
    note: str


@dataclass(frozen=True, slots=True)
class DataQualityRow:
    """The data-quality summary of one selected dataset.

    ``rows_read``/``accepted``/``warning``/``blocked`` describe the rows the
    summary was measured over.  A ``None`` count means the figure was not
    recorded at all — it is never conflated with a measured zero.

    Args:
        dataset_label: the explicit dataset label.
        rows_read: rows observed, or ``None`` when unrecorded.
        accepted / warning / blocked: dispositions of those rows.
        status: ``ok``, ``blocked`` or ``unavailable``.
        available: whether a summary exists for the dataset.
        source_counts_available: whether the counts cover the *source rows*
            read at import time.  A storage-derived summary counts stored
            rows only; blocked source rows are never persisted.
        missing_dimensions: stored rows carrying no financial dimension.
        missing_periods: selected periods absent from the dataset.
        finding_counts: recorded validation reason codes and their counts.
        notes: explicit human-readable caveats.
    """

    dataset_label: str
    rows_read: int | None
    accepted: int | None
    warning: int | None
    blocked: int | None
    status: str
    available: bool
    source_counts_available: bool = True
    missing_dimensions: int | None = None
    missing_periods: tuple[str, ...] = ()
    finding_counts: tuple[tuple[str, int], ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ClaimView:
    """A durable claim as rendered by the report, with effective status."""

    claim_id: str
    claim_type: str
    status: str
    original_status: str
    text: str
    value: Decimal
    metric_identity: str
    account_id: str | None
    period: str
    currency: str
    unit_kind: str
    unit_scale: int
    comparison_basis: str
    direction: str
    cell_ids: tuple[str, ...]
    row_ids: tuple[str, ...]
    reasons: tuple[str, ...]
    reviewer: str | None
    review_decision: str | None
    review_reason: str | None
    snapshot_id: str
    fact_pack_digest: str
    verification_version: str
    model_id: str | None
    prompt_version: str | None
    kernel_value: Decimal | None = None

    @property
    def is_verified_fact(self) -> bool:
        """Return whether this claim may appear in the verified facts section."""
        return self.claim_type == "fact" and self.status == "verified"


@dataclass(frozen=True, slots=True)
class VerificationSummary:
    """Counts of the closed status set and the exported banner text."""

    total: int
    verified: int
    unsupported: int
    unverifiable: int
    human_annotated: int
    rejected: int
    banner: str


@dataclass(frozen=True, slots=True)
class ManagementReport:
    """The complete deterministic report, independent of any export syntax."""

    metadata: ReportMetadata
    headline: tuple[str, ...]
    pnl_rows: tuple[PnlRow, ...]
    variance_rows: tuple[VarianceRow, ...]
    margin_rows: tuple[MarginRow, ...]
    material_variances: tuple[VarianceRow, ...]
    contributions: tuple[ContributionRow, ...]
    contribution_note: str
    decompositions: tuple[DecompositionRow, ...]
    residuals: tuple[ResidualRow, ...]
    data_quality: tuple[DataQualityRow, ...]
    verified_facts: tuple[ClaimView, ...]
    annotations: tuple[ClaimView, ...]
    interpretations: tuple[ClaimView, ...]
    hypotheses: tuple[ClaimView, ...]
    recommendations: tuple[ClaimView, ...]
    appendix: tuple[ClaimView, ...]
    summary: VerificationSummary
    limitations: tuple[str, ...]
    materiality_threshold: Decimal | None = None
