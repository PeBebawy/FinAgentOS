"""Data-quality summaries built from recorded storage evidence (B7.3).

The import pipeline computes a :class:`~finagentos.ingest.report.QualityReport`
while it reads a source file, but only the *accepted* and *warning* rows are
persisted.  This module therefore reports what the workspace can actually
prove: the stored row dispositions, the recorded reason codes, the rows that
carry no financial dimension and the selected periods a dataset does not
cover.

Every count is measured or explicitly unavailable.  A blocked source row is
not stored, so a storage-derived summary never pretends its ``blocked`` count
covers the source read; :attr:`DataQualityRow.source_counts_available` is
false and a note says so.  No numerical "quality score" is invented.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.report.model import DataQualityRow

__all__ = ["data_quality_from_reader"]

_DESCRIPTION_KEY = "description"


def _reason_counts(text: str) -> dict[str, int]:
    """Return reason-code counts from a stored ``reason_codes_json``."""
    if not text:
        return {}
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        return {"unreadable_reason_codes": 1}
    if not isinstance(raw, list):
        return {"unreadable_reason_codes": 1}
    counts: dict[str, int] = {}
    for item in raw:
        if not isinstance(item, str):
            counts["unreadable_reason_codes"] = counts.get("unreadable_reason_codes", 0) + 1
            continue
        counts[item] = counts.get(item, 0) + 1
    return counts


def _has_financial_dimension(text: str) -> bool:
    """Return whether a stored row carries at least one non-description key."""
    if not text:
        return False
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        return False
    if not isinstance(raw, dict):
        return False
    return any(key != _DESCRIPTION_KEY for key in raw)


def data_quality_from_reader(
    reader: WorkspaceReader,
    dataset_batches: Mapping[str, str],
    *,
    period: str,
) -> tuple[DataQualityRow, ...]:
    """Build one data-quality row per explicitly selected dataset.

    Args:
        reader: the read-only workspace interface.
        dataset_batches: explicit mapping of dataset label to import batch id.
        period: the selected ``YYYY-MM`` period; a dataset that does not cover
            it is reported as missing rather than as zero.

    Raises:
        DataError: the workspace report cannot be read consistently.
    """
    rows: list[DataQualityRow] = []
    for label in sorted(dataset_batches):
        batch_id = dataset_batches[label]
        batch = reader.batch(batch_id)
        if batch is None:
            rows.append(
                DataQualityRow(
                    dataset_label=label,
                    rows_read=None,
                    accepted=None,
                    warning=None,
                    blocked=None,
                    status="unavailable",
                    available=False,
                    source_counts_available=False,
                    notes=(f"Import batch {batch_id} does not exist.",),
                )
            )
            continue
        try:
            records = reader.import_rows(batch_id)
        except DataError as error:  # pragma: no cover - defensive boundary
            rows.append(
                DataQualityRow(
                    dataset_label=label,
                    rows_read=None,
                    accepted=None,
                    warning=None,
                    blocked=None,
                    status="unavailable",
                    available=False,
                    source_counts_available=False,
                    notes=(f"Stored rows could not be read: {error}",),
                )
            )
            continue
        accepted = sum(1 for record in records if record.row_status == "accepted")
        warning = sum(1 for record in records if record.row_status == "warning")
        blocked = sum(1 for record in records if record.row_status == "blocked")
        missing_dimensions = sum(
            1 for record in records if not _has_financial_dimension(record.dimension_json)
        )
        periods = {record.period_id for record in records}
        missing_periods = () if period in periods else (period,)
        counts: dict[str, int] = {}
        for record in records:
            for code, count in _reason_counts(record.reason_codes_json).items():
                counts[code] = counts.get(code, 0) + count
        notes = [
            "Counts describe stored rows only; blocked source rows are never "
            "persisted, so source-level read counts are unavailable after import.",
        ]
        if blocked:
            notes.append(f"{blocked} stored row(s) are marked blocked.")
        if missing_dimensions:
            notes.append(
                f"{missing_dimensions} stored row(s) carry no financial dimension "
                "(cost centre, vendor, department or project)."
            )
        if missing_periods:
            notes.append(f"The selected period {period} is absent from this dataset.")
        rows.append(
            DataQualityRow(
                dataset_label=label,
                rows_read=len(records),
                accepted=accepted,
                warning=warning,
                blocked=blocked,
                status="blocked" if blocked else "ok",
                available=True,
                source_counts_available=False,
                missing_dimensions=missing_dimensions,
                missing_periods=missing_periods,
                finding_counts=tuple(sorted(counts.items())),
                notes=tuple(notes),
            )
        )
    return tuple(rows)
