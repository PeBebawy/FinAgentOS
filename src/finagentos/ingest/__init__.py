"""FinAgentOS ingest layer: CSV/XLSX import, mapping, validation and data quality.

The ingest package turns a source file (CSV or XLSX) into stored import
rows under an explicit, versioned column mapping.  It depends on
:mod:`finagentos.domain` for value types and canonical serialisation and on
the storage interfaces (:mod:`finagentos.data`) — and on nothing else
(ARCHITECTURE.md §4).  The agent package has no import path here
(ARCHITECTURE.md R3).
"""

from __future__ import annotations

from finagentos.ingest.errors import (
    IngestError,
    LimitsExceededError,
    MappingError,
    MappingVersionError,
    SourceFileError,
    UnsafeWorkbookError,
)
from finagentos.ingest.mapping import (
    SUPPORTED_SCHEMA_VERSION,
    ColumnBindings,
    MappingSpec,
    load_mapping,
)
from finagentos.ingest.parsing import MISSING, parse_amount, parse_period_text
from finagentos.ingest.phasing import phase_annual_row
from finagentos.ingest.pipeline import ImportOutcome, import_source
from finagentos.ingest.report import Finding, QualityReport, ReasonCode, RowStatus
from finagentos.ingest.sources import SourceRow, read_csv_rows, read_xlsx_rows
from finagentos.ingest.validation import (
    MATERIALITY_FACTOR,
    MIN_MEDIAN_SAMPLE,
    ParsedRow,
    RowOutcome,
    WorkspaceFacts,
    amount_to_minor,
    normalize_row,
    validate_rows,
)

__all__ = [
    "MATERIALITY_FACTOR",
    "MIN_MEDIAN_SAMPLE",
    "MISSING",
    "SUPPORTED_SCHEMA_VERSION",
    "ColumnBindings",
    "Finding",
    "ImportOutcome",
    "IngestError",
    "LimitsExceededError",
    "MappingError",
    "MappingSpec",
    "MappingVersionError",
    "ParsedRow",
    "QualityReport",
    "ReasonCode",
    "RowOutcome",
    "RowStatus",
    "SourceFileError",
    "SourceRow",
    "UnsafeWorkbookError",
    "WorkspaceFacts",
    "amount_to_minor",
    "import_source",
    "load_mapping",
    "normalize_row",
    "parse_amount",
    "parse_period_text",
    "phase_annual_row",
    "read_csv_rows",
    "read_xlsx_rows",
    "validate_rows",
]
