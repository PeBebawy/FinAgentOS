"""The import pipeline: read → normalise → validate → commit (M2).

The pipeline is the single entry point that turns a source file into
stored import rows:

1. the source file's SHA-256 is computed and the file is opened read-only
   (PRD §7.6);
2. every row is read and normalised under an explicit, versioned mapping;
3. every row is validated against the workspace (accounts, periods,
   currency, amounts) and receives exactly one disposition (AC-2.6);
4. **only if no blocking finding exists anywhere** are the import batch and
   its rows committed — inside one transaction, so a failure halfway leaves
   no partial financial records (AC-2.4, financial-correctness rules).

An annual budget amount is phased to its twelve months *before* the
horizon check, so an annual budget cannot smuggle in a month outside the
model horizon.

Duplicate sources are refused, never silently duplicated: a source already
committed with the same SHA-256 and the same mapping digest raises
:class:`~finagentos.data.errors.DuplicateImportError` unless the caller
explicitly asks for a re-apply, which reuses the original batch and its
row ids (AC-2.2).
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path
from typing import Final

from finagentos.data.errors import DuplicateImportError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ImportBatchRecord
from finagentos.data.writer import ImportRowInput, WorkspaceWriter
from finagentos.domain.serialization import canonical_json, canonical_json_string
from finagentos.ingest.errors import LimitsExceededError, UnsafeWorkbookError
from finagentos.ingest.limits import MAX_SOURCE_BYTES
from finagentos.ingest.mapping import MappingSpec
from finagentos.ingest.materiality import TrailingMedians
from finagentos.ingest.parsing import Missing
from finagentos.ingest.phasing import phase_annual_row
from finagentos.ingest.report import Finding, QualityReport, ReasonCode
from finagentos.ingest.sources import read_csv_rows, read_xlsx_rows
from finagentos.ingest.validation import (
    RowOutcome,
    WorkspaceFacts,
    normalize_row,
    validate_rows,
)

__all__ = ["ImportOutcome", "import_source"]

_WRITE_STATUSES: Final[frozenset[str]] = frozenset({"accepted", "warning"})

#: Size of one chunk read from the source file (the whole read is still
#: bounded by ``MAX_SOURCE_BYTES``; chunks keep the buffer small).
_READ_CHUNK_BYTES: Final[int] = 1024 * 1024


@dataclasses.dataclass(frozen=True, slots=True)
class ImportOutcome:
    """The result of one import attempt.

    Args:
        batch: the committed import batch, or ``None`` when nothing was
            committed (blocked import, re-applied duplicate).
        committed: whether any financial row was written.
        report: the data-quality report (AC-2.6).
        rows_written: the number of import rows written (annual budgets are
            phased, so this may exceed the source row count).
    """

    batch: ImportBatchRecord | None
    committed: bool
    report: QualityReport
    rows_written: int


def import_source(
    reader: WorkspaceReader,
    writer: WorkspaceWriter,
    path: Path,
    mapping: MappingSpec,
    *,
    batch_id: str,
    actor: str,
    now: str,
    allow_reapply: bool = False,
) -> ImportOutcome:
    """Import one CSV or XLSX source file into the workspace.

    Args:
        reader: the read-only workspace interface; it supplies the chart,
            the calendar horizon and the currency the import is validated
            against.
        writer: the append-only write interface; used only when the report
            is free of blocking findings.
        path: the source file; opened read-only, never written.
        mapping: the explicit, versioned column mapping.
        batch_id: the caller-chosen batch id (deterministic tests pass a
            fixed one).
        actor: the change-log actor.
        now: the change-log timestamp, provided by the caller so the
            pipeline itself never reads the clock (AGENTS.md rule 6).
        allow_reapply: re-apply an already-imported source, reusing its
            original batch and row ids.

    Raises:
        DuplicateImportError: the same source file and mapping digest was
            already committed and ``allow_reapply`` is false.
        SourceFileError / LimitsExceededError / UnsafeWorkbookError: the
            source cannot be read safely.
        PrecisionError: an amount carries more precision than its currency.
    """
    facts = _workspace_facts(reader)

    if mapping.format_name != "csv" and path.suffix.lower() in (".xlsm", ".xlsb", ".xls"):
        raise UnsafeWorkbookError(
            f"source file {path} is a macro or legacy workbook; only .xlsx is accepted"
        )
    # One bounded byte snapshot: its digest is the digest recorded with the
    # import, and the readers parse exactly these bytes, so the recorded
    # SHA-256 always describes the parsed content (AC-2.3).
    source_bytes = _read_source_bytes(path)
    source_sha256 = hashlib.sha256(source_bytes).hexdigest()

    if mapping.format_name == "csv":
        raw_rows = list(read_csv_rows(source_bytes, mapping))
    else:
        raw_rows = list(read_xlsx_rows(source_bytes, mapping))

    parsed = [normalize_row(row, mapping, workspace_currency=facts.currency) for row in raw_rows]
    outcomes = validate_rows(parsed, facts, medians=TrailingMedians(reader, mapping.kind))

    # Annual budgets: convert the annual amount, phase it to twelve months,
    # then check every expanded month against the horizon.
    expanded: list[RowOutcome] = []
    for outcome in outcomes:
        if outcome.blocked or isinstance(outcome.row.amount, Missing):
            expanded.append(outcome)
            continue
        assert outcome.amount_minor is not None  # set by validate_rows
        if mapping.kind == "budget" and mapping.budget_scope == "annual":
            year = _annual_year(outcome)
            phased = phase_annual_row(outcome, year=year)
            expanded.extend(_check_phased_horizon(phased, facts))
        else:
            expanded.append(outcome)

    if _has_blocking(expanded):
        return ImportOutcome(
            batch=None,
            committed=False,
            report=_report(outcomes, expanded),
            rows_written=0,
        )

    row_inputs: list[ImportRowInput] = [
        _row_input(outcome, mapping, facts)
        for outcome in expanded
        if outcome.status in _WRITE_STATUSES
    ]

    record: ImportBatchRecord | None = None
    committed = False
    try:
        with writer.transaction():
            record = writer.create_import_batch(
                batch_id=batch_id,
                kind=mapping.kind,
                source_path=str(path),
                source_sha256=source_sha256,
                format_name=mapping.format_name,
                mapping_version=mapping.schema_version,
                mapping_digest=mapping.digest(),
                row_count=len(row_inputs),
                actor=actor,
                now=now,
                allow_reapply=allow_reapply,
            )
            if record.id != batch_id:
                # Re-applied duplicate: reuse the original batch, write nothing.
                return ImportOutcome(
                    batch=record,
                    committed=False,
                    report=_report(outcomes, expanded),
                    rows_written=0,
                )
            writer.append_import_rows(
                row_inputs,
                batch_id=batch_id,
                source_sha256=source_sha256,
                actor=actor,
                now=now,
            )
            committed = True
    except DuplicateImportError:
        raise
    return ImportOutcome(
        batch=record,
        committed=committed,
        report=_report(outcomes, expanded),
        rows_written=len(row_inputs),
    )


def _row_input(outcome: RowOutcome, mapping: MappingSpec, facts: WorkspaceFacts) -> ImportRowInput:
    """Build one pending import row for the storage writer.

    The ``dimensions`` and ``raw_payload`` canonical JSON texts are assembled
    directly from their known shapes instead of re-entering the generic
    canonicaliser: both hold only strings, an integer and ``None``, and the
    result is byte-for-byte identical to :func:`canonical_json` (the
    escaping rule is shared, so the equivalence is by construction).  Any
    unexpected value type falls back to the generic canonicaliser.

    The dimension object carries the row's available imported dimensions
    **and** the preserved description under the reserved ``description``
    key.  Missing dimensions never appear: an empty source cell is absent
    from the object, not stored as an empty string.
    """
    row = outcome.row
    account_id = facts.account_ids[row.account_text.strip()]
    cells = row.source.cells
    amount_text = cells.get(mapping.columns.amount, "")
    worksheet = row.source.worksheet
    raw_payload_text = _raw_payload_text(
        row.source.row_index, worksheet, cells, amount_text, mapping
    )
    description = row.description
    dimension_pairs: list[tuple[str, str]] = [*row.dimensions]
    if description is not None:
        dimension_pairs.append(("description", description))
    dimension_pairs.sort()
    dimensions_text = (
        "{"
        + ",".join(
            f"{canonical_json_string(name)}:{canonical_json_string(value)}"
            for name, value in dimension_pairs
        )
        + "}"
        if dimension_pairs
        else "{}"
    )
    reasons = [finding.reason.value for finding in outcome.findings]
    value: ImportRowInput = (
        row.row_id,
        account_id,
        row.period_text,
        facts.currency.code,
        outcome.amount_minor if outcome.amount_minor is not None else 0,
        dimensions_text,
        raw_payload_text,
        outcome.status,
        reasons,
    )
    return value


def _raw_payload_text(
    row_index: int,
    worksheet: str | None,
    cells: dict[str, str],
    amount_text: str,
    mapping: MappingSpec,
) -> str:
    """Return the canonical JSON text of a row's raw payload.

    The payload's keys are fixed and emitted in canonical (code-point)
    order; the cell mapping is sorted the same way :func:`canonical_json`
    sorts object keys.  If any cell value is not a plain string the shape
    assumption fails and the generic canonicaliser is used instead.
    """
    if all(isinstance(value, str) for value in cells.values()):
        cell_items = ",".join(
            f"{canonical_json_string(key)}:{canonical_json_string(value)}"
            for key, value in sorted(cells.items())
        )
        worksheet_text = "null" if worksheet is None else canonical_json_string(worksheet)
        return (
            f'{{"amount_text":{canonical_json_string(amount_text)},'
            f'"cells":{{{cell_items}}},'
            f'"period_format":{canonical_json_string(mapping.period_format)},'
            f'"row_index":{row_index},'
            f'"sign_convention":{canonical_json_string(mapping.sign_convention)},'
            f'"worksheet":{worksheet_text}}}'
        )
    raw_payload: dict[str, object] = {
        "row_index": row_index,
        "worksheet": worksheet,
        "cells": dict(cells),
        "amount_text": amount_text,
        "period_format": mapping.period_format,
        "sign_convention": mapping.sign_convention,
    }
    return canonical_json(raw_payload)


def _annual_year(outcome: RowOutcome) -> int:
    """Return the four-digit year of an annual budget row.

    The row has already been normalised, so the text matches ``YYYY``.
    """
    return int(outcome.row.period_text.strip())


def _check_phased_horizon(phased: list[RowOutcome], facts: WorkspaceFacts) -> list[RowOutcome]:
    """Block every phased month that lies outside the model horizon."""
    result: list[RowOutcome] = []
    for outcome in phased:
        period_key = outcome.row.period_text
        if period_key in facts.period_ids:
            result.append(outcome)
            continue
        result.append(
            outcome.replace(
                findings=(
                    *outcome.findings,
                    Finding(
                        row_index=outcome.row.source.row_index,
                        row_id=outcome.row.row_id,
                        reason=ReasonCode.UNKNOWN_PERIOD,
                        blocking=True,
                        message=f"phased period {period_key!r} is outside the model horizon",
                    ),
                ),
                status="blocked",
            )
        )
    return result


def _has_blocking(outcomes: list[RowOutcome]) -> bool:
    """Whether any expanded outcome carries a blocking finding."""
    return any(
        outcome.blocked or any(finding.blocking for finding in outcome.findings)
        for outcome in outcomes
    )


def _report(source_outcomes: list[RowOutcome], expanded: list[RowOutcome]) -> QualityReport:
    """Build the data-quality report over the source rows (AC-2.6).

    Blocking findings found only in *expanded* rows (a phased month outside
    the horizon) are attached to their source row, so the report's three
    counts still sum to the rows read.
    """
    blocking_by_source: dict[int, Finding] = {}
    for outcome in expanded:
        for finding in outcome.findings:
            if finding.blocking and finding.reason is ReasonCode.UNKNOWN_PERIOD:
                blocking_by_source.setdefault(outcome.row.source.row_index, finding)

    findings: list[Finding] = []
    counts = {"accepted": 0, "warning": 0, "blocked": 0}
    for outcome in source_outcomes:
        extra = blocking_by_source.get(outcome.row.source.row_index)
        merged = outcome
        if extra is not None and not outcome.blocked:
            merged = outcome.replace(findings=(*outcome.findings, extra), status="blocked")
        findings.extend(merged.findings)
        counts[merged.status] += 1
    rows_read = len(source_outcomes)
    return QualityReport(
        rows_read=rows_read,
        accepted=counts["accepted"],
        warning=counts["warning"],
        blocked=counts["blocked"],
        findings=tuple(findings),
    )


def _workspace_facts(reader: WorkspaceReader) -> WorkspaceFacts:
    """Collect the workspace facts an import is validated against."""
    id_to_code = reader.account_id_codes()
    accounts = {account.code: account for account in reader.accounts()}
    derived = frozenset(code for code, account in accounts.items() if account.derived)
    config = reader.workspace_config()
    periods = frozenset(period.id for period in reader.periods())
    return WorkspaceFacts(
        account_ids={code: account_id for account_id, code in id_to_code.items()},
        derived_codes=derived,
        currency=config.currency,
        period_ids=periods,
    )


def _read_source_bytes(path: Path) -> bytes:
    """Read the source file once into a bounded immutable byte snapshot.

    The read operation itself is bounded: the stream is read with a cap of
    ``MAX_SOURCE_BYTES + 1`` bytes, so even a file that grows between the
    stat and the read — or a file whose size was misreported — cannot cause
    more than that many bytes to be read or held.  A file larger than the
    limit is refused either before or after the bounded read.
    """
    size = path.stat().st_size
    if size > MAX_SOURCE_BYTES:
        raise LimitsExceededError(
            f"source file {path} is {size} bytes; the limit is {MAX_SOURCE_BYTES}"
        )
    # Chunked so the read never allocates a buffer the size of the limit
    # (``read(n)`` pre-allocates n bytes before the file's true size is known).
    chunks: list[bytes] = []
    remaining = MAX_SOURCE_BYTES + 1
    with path.open("rb") as handle:
        while remaining > 0:
            chunk = handle.read(min(_READ_CHUNK_BYTES, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    data = b"".join(chunks)
    if len(data) > MAX_SOURCE_BYTES:
        raise LimitsExceededError(
            f"source file {path} grew to {len(data)} bytes; the limit is {MAX_SOURCE_BYTES}"
        )
    return data
