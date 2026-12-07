"""Deterministic management reporting (B7.1-B7.3).

The report package consumes authoritative kernel outputs and trusted
verification results.  It never computes a financial value, never calls a
model, never opens a socket and never accepts an unauthenticated fact pack.
"""

from __future__ import annotations

from finagentos.report.builder import build_management_report
from finagentos.report.csv_export import (
    CLAIM_LEDGER_COLUMNS,
    DATA_QUALITY_COLUMNS,
    VARIANCE_COLUMNS,
    render_claim_ledger_csv,
    render_data_quality_csv,
    render_variance_csv,
)
from finagentos.report.errors import ReportError
from finagentos.report.html import render_html
from finagentos.report.markdown import render_markdown
from finagentos.report.model import (
    TEMPLATE_ID,
    ClaimView,
    ContributionRow,
    DataQualityRow,
    DecompositionRow,
    ManagementReport,
    MarginRow,
    PnlRow,
    ReportMetadata,
    ResidualRow,
    VarianceRow,
    VerificationSummary,
)
from finagentos.report.quality import data_quality_from_reader

__all__ = [
    "CLAIM_LEDGER_COLUMNS",
    "DATA_QUALITY_COLUMNS",
    "TEMPLATE_ID",
    "VARIANCE_COLUMNS",
    "ClaimView",
    "ContributionRow",
    "DataQualityRow",
    "DecompositionRow",
    "ManagementReport",
    "MarginRow",
    "PnlRow",
    "ReportError",
    "ReportMetadata",
    "ResidualRow",
    "VarianceRow",
    "VerificationSummary",
    "build_management_report",
    "data_quality_from_reader",
    "render_claim_ledger_csv",
    "render_data_quality_csv",
    "render_html",
    "render_markdown",
    "render_variance_csv",
]
