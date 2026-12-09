"""The append-only write interface of the storage layer.

:class:`WorkspaceWriter` is the only component that mutates the database.  It
offers no ``update`` and no ``delete``: the change log is append-only and a
database trigger refuses both (AC-1.3).  Every public operation

* runs inside an explicit transaction,
* appends exactly one ``change_log`` entry whose ``payload_digest`` is the
  SHA-256 of the canonical JSON of the written payload,
* validates foreign keys through SQLite's ``foreign_keys=ON`` and reports
  constraint failures as :class:`ConstraintViolationError`.

Money is persisted as integer minor units; computed values that may be
sub-minor-unit as canonical decimal strings.  Amounts outside the 64-bit
range are refused explicitly with :class:`AmountOverflowError`.
"""

from __future__ import annotations

import contextlib
import hashlib
import shutil
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from typing import Final

from finagentos.data.errors import (
    AmountOverflowError,
    ConstraintViolationError,
    DuplicateImportError,
)
from finagentos.data.records import (
    AdvancedWindowRecord,
    AuditFindingRecord,
    AuditRunRecord,
    ImportBatchRecord,
    ModelCellRecord,
)
from finagentos.data.snapshots import state_digest, write_snapshot_files
from finagentos.data.workspace import Workspace
from finagentos.domain.accounts import Account
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.domain.serialization import (
    canonical_json,
    canonical_json_bytes,
    canonical_json_string,
    sha256_hexdigest,
)

__all__ = ["WorkspaceWriter", "import_row_id"]

_INT64_MIN: Final[int] = -(2**63)
_INT64_MAX: Final[int] = 2**63 - 1

_ROW_ID_LENGTH: Final[int] = 16

#: Rows accumulated before one batched executemany flush (bounds the
#: parameter-list memory while preserving row order and one change-log
#: entry per row).
_INSERT_BATCH_ROWS: Final[int] = 10_000

#: One pending import row: ``(row_id, account_id, period_id, currency,``
#: ``amount_minor, dimension_json, raw_json, row_status, reason_codes)``.
ImportRowInput = tuple[
    str,
    str,
    str,
    str,
    int,
    str,
    str,
    str,
    list[str],
]


def import_row_id(source_sha256: str, row_index: int, row_json: str) -> str:
    """Return the stable row id ``sha256(source + index + canonical_row)[:16]``.

    Re-importing the same file yields the same ids (AC-2.2): the digest is a
    pure function of the source hash, the row position and the canonical row
    payload — never of the wall clock or the insertion order of other rows.
    """
    payload = f"{source_sha256}\n{row_index}\n{row_json}".encode()
    return hashlib.sha256(payload).hexdigest()[:_ROW_ID_LENGTH]


def _check_minor_units(amount_minor: int) -> int:
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise AmountOverflowError(f"amount must be an integer, got {amount_minor!r}")
    if not _INT64_MIN <= amount_minor <= _INT64_MAX:
        raise AmountOverflowError(f"amount {amount_minor} does not fit the 64-bit minor-unit range")
    return amount_minor


def _is_primitive_text_value(value: object) -> bool:
    """Whether a payload value serialises identically under the fast path."""
    if value is None or isinstance(value, str):
        return True
    if isinstance(value, bool):
        return True
    if isinstance(value, int):
        return True
    if isinstance(value, (list, tuple)):
        return all(isinstance(item, str) for item in value)
    return False


def _primitive_text_value(value: object) -> str:
    """Return the canonical JSON text of a primitive payload value."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return canonical_json_string(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json_string(item) for item in value) + "]"
    raise AssertionError("unreachable: _is_primitive_text_value guarantees the shape")


class WorkspaceWriter:
    """Append-only mutations of one open workspace."""

    def __init__(self, workspace: Workspace) -> None:
        """Bind the writer to one open workspace.

        Raises:
            ValueError: the workspace was opened read-only.
        """
        if workspace.read_only:
            raise ValueError(
                "a read-only workspace cannot be written; open it with open_workspace()"
            )
        self._workspace = workspace
        self._connection = workspace.connection
        self._transaction_depth = 0

    # -- transactions ------------------------------------------------------

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """Run a block as one transaction; commit or roll back atomically.

        Re-entrant: an operation that spans several statements wraps itself
        in ``transaction()`` internally, and a caller wrapping the same
        writer still sees one commit boundary at the outermost level.
        """
        if self._transaction_depth == 0:
            self._connection.execute("BEGIN IMMEDIATE")
        self._transaction_depth += 1
        try:
            yield
        except BaseException:
            self._transaction_depth -= 1
            if self._transaction_depth == 0:
                self._connection.rollback()
            raise
        self._transaction_depth -= 1
        if self._transaction_depth == 0:
            self._connection.commit()

    # -- chart of accounts and calendar ------------------------------------

    def register_account(
        self,
        account: Account,
        *,
        account_id: str,
        actor: str,
        now: str,
    ) -> str:
        """Insert an account definition row and its change-log entry."""
        self._execute(
            "INSERT INTO account (id, code, name, type, category, sign_rule, "
            "ordinal, derived, parent_account_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                account_id,
                account.code,
                account.name,
                account.account_type.value,
                account.category.value if account.category else None,
                account.sign_rule.value if account.sign_rule else None,
                account.ordinal,
                int(account.derived),
                account.parent_account_id,
            ),
            actor=actor,
            now=now,
            operation="register_account",
            entity="account",
            entity_ids=[account_id],
        )
        return account_id

    def register_period(
        self,
        period: Period,
        calendar: FiscalCalendar,
        *,
        actor: str,
        now: str,
        is_closed: bool = False,
    ) -> str:
        """Insert a calendar period row and its change-log entry."""
        self._execute(
            "INSERT INTO period (id, start_date, end_date, fiscal_year_label, is_closed) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                period.key,
                period.start_date.isoformat(),
                period.end_date.isoformat(),
                calendar.fiscal_year_label(period),
                int(is_closed),
            ),
            actor=actor,
            now=now,
            operation="register_period",
            entity="period",
            entity_ids=[period.key],
        )
        return period.key

    # -- imports -----------------------------------------------------------

    def create_import_batch(
        self,
        *,
        batch_id: str,
        kind: str,
        source_path: str,
        source_sha256: str,
        format_name: str,
        mapping_version: str,
        mapping_digest: str,
        row_count: int,
        actor: str,
        now: str,
        status: str = "accepted",
        allow_reapply: bool = False,
    ) -> ImportBatchRecord:
        """Create an import batch, refusing a silent duplicate source (AC-2.2).

        A source file already committed with the same ``source_sha256`` and
        ``mapping_digest`` is rejected with :class:`DuplicateImportError`
        unless ``allow_reapply`` is set; in that case the *original* batch is
        returned unchanged, so re-applying reuses its rows and reproduces the
        original row ids.
        """
        existing = self._connection.execute(
            "SELECT id FROM import_batch WHERE source_sha256 = ? AND mapping_digest = ?",
            (source_sha256, mapping_digest),
        ).fetchone()
        if existing is not None:
            if allow_reapply:
                record = self._batch_record(existing[0])
                if record is not None:
                    return record
            raise DuplicateImportError(f"source file already imported as batch {existing[0]}")
        record = ImportBatchRecord(
            id=batch_id,
            workspace_id="local",
            kind=kind,
            source_path=source_path,
            source_sha256=source_sha256,
            format=format_name,
            mapping_version=mapping_version,
            mapping_digest=mapping_digest,
            row_count=row_count,
            imported_at=now,
            status=status,
        )
        self._execute(
            "INSERT INTO import_batch (id, workspace_id, kind, source_path, "
            "source_sha256, format, mapping_version, mapping_digest, row_count, "
            "imported_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.workspace_id,
                record.kind,
                record.source_path,
                record.source_sha256,
                record.format,
                record.mapping_version,
                record.mapping_digest,
                record.row_count,
                record.imported_at,
                record.status,
            ),
            actor=actor,
            now=now,
            operation="create_import_batch",
            entity="import_batch",
            entity_ids=[batch_id],
        )
        return record

    def _batch_record(self, batch_id: str) -> ImportBatchRecord | None:
        row = self._connection.execute(
            "SELECT id, workspace_id, kind, source_path, source_sha256, format, "
            "mapping_version, mapping_digest, row_count, imported_at, status "
            "FROM import_batch WHERE id = ?",
            (batch_id,),
        ).fetchone()
        if row is None:
            return None
        return ImportBatchRecord(*row)

    def append_import_rows(
        self,
        rows: list[ImportRowInput],
        *,
        batch_id: str,
        source_sha256: str,
        actor: str,
        now: str,
    ) -> list[str]:
        """Insert import rows; each carries its stable content-derived id.

        The per-row canonical texts (the stable-id payload, the reason-code
        array and the change-log payload) are assembled directly from their
        known shapes with the shared escaping rule
        (:func:`~finagentos.domain.serialization.canonical_json_string`),
        which is byte-for-byte identical to the generic canonicaliser; any
        unexpected value shape falls back to it.  The inserts run as two
        batched statements inside the same transaction, preserving one
        change-log entry per row in row order.
        """
        inserted: list[str] = []
        row_params: list[tuple[object, ...]] = []
        log_params: list[tuple[object, ...]] = []

        def flush_params() -> None:
            if not row_params:
                return
            try:
                self._connection.executemany(
                    "INSERT INTO import_row (id, batch_id, row_id, account_id, "
                    "period_id, amount_minor, currency, dimension_json, raw_json, "
                    "row_status, reason_codes_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    row_params,
                )
                self._connection.executemany(
                    "INSERT INTO change_log (actor, ts, operation, entity, "
                    "entity_ids_json, payload_digest) VALUES (?, ?, ?, ?, ?, ?)",
                    log_params,
                )
            except sqlite3.IntegrityError as error:
                raise ConstraintViolationError(f"write rejected: {error}") from error
            row_params.clear()
            log_params.clear()

        for row_index, row in enumerate(rows):
            (
                row_id,
                account_id,
                period_id,
                currency,
                amount_minor,
                dimension_json,
                raw_json,
                row_status,
                reason_codes,
            ) = row
            amount_minor = _check_minor_units(amount_minor)
            reasons_text = canonical_json(reason_codes) if reason_codes else "[]"
            row_json = (
                f'{{"account_id":{canonical_json_string(account_id)},'
                f'"amount_minor":{amount_minor},'
                f'"currency":{canonical_json_string(currency)},'
                f'"period_id":{canonical_json_string(period_id)},'
                f'"raw":{canonical_json_string(raw_json)},'
                f'"row_id":{canonical_json_string(row_id)}}}'
            )
            stable_id = import_row_id(source_sha256, row_index, row_json)
            row_params.append(
                (
                    stable_id,
                    batch_id,
                    row_id,
                    account_id,
                    period_id,
                    amount_minor,
                    currency,
                    dimension_json,
                    raw_json,
                    row_status,
                    reasons_text,
                ),
            )
            payload_digest = self._change_log_digest(
                operation="append_import_row",
                entity="import_row",
                entity_ids=[stable_id],
                values=[
                    stable_id,
                    batch_id,
                    row_id,
                    account_id,
                    period_id,
                    amount_minor,
                    currency,
                    dimension_json,
                    raw_json,
                    row_status,
                    reasons_text,
                ],
            )
            log_params.append(
                (
                    actor,
                    now,
                    "append_import_row",
                    "import_row",
                    f"[{canonical_json_string(stable_id)}]",
                    payload_digest,
                )
            )
            inserted.append(stable_id)
            if len(row_params) >= _INSERT_BATCH_ROWS:
                flush_params()
        flush_params()
        return inserted

    def add_driver_assumption(
        self,
        *,
        assumption_id: str,
        account_id: str,
        period_scope: str,
        driver_key: str,
        quantity_text: str,
        rate_minor: int | None,
        unit: str | None,
        effective_from: str,
        actor: str,
        now: str,
    ) -> str:
        """Insert a driver assumption (unrounded quantity, minor-unit rate)."""
        if rate_minor is not None:
            rate_minor = _check_minor_units(rate_minor)
        self._execute(
            "INSERT INTO driver_assumption (id, account_id, period_scope, "
            "driver_key, quantity_text, rate_minor, unit, effective_from) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                assumption_id,
                account_id,
                period_scope,
                driver_key,
                quantity_text,
                rate_minor,
                unit,
                effective_from,
            ),
            actor=actor,
            now=now,
            operation="add_driver_assumption",
            entity="driver_assumption",
            entity_ids=[assumption_id],
        )
        return assumption_id

    # -- snapshots ---------------------------------------------------------

    def record_snapshot(
        self,
        header_id: str,
        cells: list[ModelCellRecord],
        *,
        workspace_id: str,
        model_version: str,
        schema_versions: dict[str, int],
        input_digest: str,
        mapping_digest: str,
        created_at: str,
        actor: str,
        manifest_extra: Mapping[str, object] | None = None,
    ) -> str:
        """Persist a versioned snapshot: SQLite rows plus the file artefacts.

        The file artefacts are written *inside* the database transaction: a
        failure while writing them rolls the rows back, and any partial
        directory left behind is removed, so the database and the filesystem
        cannot silently disagree (AC-9.1).  Re-writing an existing snapshot
        with identical content stays idempotent.
        """
        digest = state_digest(cells)
        manifest = {
            "id": header_id,
            "workspace_id": workspace_id,
            "model_version": model_version,
            "schema_versions": schema_versions,
            "input_digest": input_digest,
            "mapping_digest": mapping_digest,
            "state_digest": digest,
            "created_at": created_at,
            "cell_count": len(cells),
        }
        if manifest_extra:
            manifest.update(dict(manifest_extra))
        manifest_json = canonical_json(manifest)
        snapshot_dir = self._workspace.snapshots_dir / header_id
        existed_before = snapshot_dir.exists()
        try:
            with self.transaction():
                self._execute(
                    "INSERT INTO model_snapshot (id, workspace_id, model_version, "
                    "schema_versions_json, input_digest, mapping_digest, state_digest, "
                    "created_at, manifest_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        header_id,
                        workspace_id,
                        model_version,
                        canonical_json(schema_versions),
                        input_digest,
                        mapping_digest,
                        digest,
                        created_at,
                        manifest_json,
                    ),
                    actor=actor,
                    now=created_at,
                    operation="record_snapshot",
                    entity="model_snapshot",
                    entity_ids=[header_id],
                )
                for cell in cells:
                    self._execute(
                        "INSERT INTO model_cell (snapshot_id, cell_key, metric_identity, "
                        "account_id, period_id, currency, unit_kind, unit_scale, "
                        "comparison_basis, direction, value_text, value_minor, formula, "
                        "lineage_json, ordinal, value_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                        "?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            cell.snapshot_id,
                            cell.cell_key,
                            cell.metric_identity,
                            cell.account_id,
                            cell.period_id,
                            cell.currency,
                            cell.unit_kind,
                            cell.unit_scale,
                            cell.comparison_basis,
                            cell.direction,
                            cell.value_text,
                            cell.value_minor,
                            cell.formula,
                            cell.lineage_json,
                            cell.ordinal,
                            cell.value_reason,
                        ),
                        actor=actor,
                        now=created_at,
                        operation="record_model_cell",
                        entity="model_cell",
                        entity_ids=[f"{header_id}/{cell.cell_key}"],
                    )
                write_snapshot_files(self._workspace.snapshots_dir, cells, manifest)
        except BaseException:
            # Roll back the rows (the transaction context manager does that)
            # and remove a directory this call created.  The commit itself can
            # fail after the files are written, so the cleanup is outside the
            # transaction block.  An existing directory is restored by the
            # idempotent rewrite only when the content was identical.
            if not existed_before:
                shutil.rmtree(snapshot_dir, ignore_errors=True)
            raise
        return digest

    # -- claim ledger ------------------------------------------------------

    def append_claim(
        self,
        *,
        claim_id: str,
        snapshot_id: str,
        claim_type: str,
        text: str,
        typed: Mapping[str, object],
        evidence: Mapping[str, object],
        status: str,
        reasons: Sequence[str],
        fact_pack_digest: str,
        verification_version: str,
        actor: str,
        now: str,
        model_id: str | None = None,
        prompt_version: str | None = None,
    ) -> str:
        """Append one claim and its original verification result.

        The ledger is append-only: there is no update method and the schema
        refuses one.  ``reasons_json`` records every reason code, while
        ``reason_code`` remains the first reason for the documented report
        appendix.  ``verification_version`` and ``tool_registry_version``
        both carry the verifier version so either documented reader sees the
        same value.
        """
        reason_list = list(reasons)
        with self.transaction():
            self._execute(
                "INSERT INTO claim (id, snapshot_id, claim_type, text, typed_json, "
                "evidence_json, status, reason_code, reasons_json, model_id, "
                "prompt_version, fact_pack_digest, verification_version, "
                "tool_registry_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?, ?, ?, ?)",
                (
                    claim_id,
                    snapshot_id,
                    claim_type,
                    text,
                    canonical_json(dict(typed)),
                    canonical_json(dict(evidence)),
                    status,
                    reason_list[0] if reason_list else None,
                    canonical_json(reason_list),
                    model_id,
                    prompt_version,
                    fact_pack_digest,
                    verification_version,
                    verification_version,
                    now,
                ),
                actor=actor,
                now=now,
                operation="append_claim",
                entity="claim",
                entity_ids=[claim_id],
            )
        return claim_id

    def append_claim_review(
        self,
        *,
        review_id: str,
        claim_id: str,
        reviewer: str,
        decision: str,
        reason: str,
        actor: str,
        now: str,
    ) -> str:
        """Append one reviewer action without touching the original result."""
        with self.transaction():
            self._execute(
                "INSERT INTO claim_review (id, claim_id, reviewer, decision, reason, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (review_id, claim_id, reviewer, decision, reason, now),
                actor=actor,
                now=now,
                operation="append_claim_review",
                entity="claim_review",
                entity_ids=[review_id],
            )
        return review_id

    # -- derived window results and audit trail -----------------------------

    def record_window_results(
        self,
        records: Sequence[AdvancedWindowRecord],
        *,
        actor: str,
        now: str,
    ) -> int:
        """Persist derived advanced window results for a verified snapshot.

        A result is idempotent per ``(snapshot_id, metric_identity)``: the
        same economic content already recorded is not written twice, and a
        different digest for the same identity is refused rather than
        overwritten (the table is append-only).
        """
        written = 0
        with self.transaction():
            for record in records:
                existing = self._connection.execute(
                    "SELECT result_digest FROM advanced_window_result "
                    "WHERE snapshot_id = ? AND result_id = ?",
                    (record.snapshot_id, record.result_id),
                ).fetchone()
                if existing is not None:
                    if existing[0] != record.result_digest:
                        raise ConstraintViolationError(
                            f"advanced result {record.result_id!r} already exists with a "
                            "different digest; derived results are append-only"
                        )
                    continue
                self._execute(
                    "INSERT INTO advanced_window_result (snapshot_id, result_id, window_type, "
                    "window_token, metric_identity, metric, kind, status, currency, "
                    "actual_label, comparison_label, source_digest, result_digest, "
                    "value_text, comparison_text, variation_text, ratio_text, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        record.snapshot_id,
                        record.result_id,
                        record.window_type,
                        record.window_token,
                        record.metric_identity,
                        record.metric,
                        record.kind,
                        record.status,
                        record.currency,
                        record.actual_label,
                        record.comparison_label,
                        record.source_digest,
                        record.result_digest,
                        record.value_text,
                        record.comparison_text,
                        record.variation_text,
                        record.ratio_text,
                        record.created_at,
                    ),
                    actor=actor,
                    now=now,
                    operation="record_window_result",
                    entity="advanced_window_result",
                    entity_ids=[f"{record.snapshot_id}/{record.result_id}"],
                )
                written += 1
        return written

    def record_audit_run(
        self,
        run: AuditRunRecord,
        findings: Sequence[AuditFindingRecord],
        *,
        actor: str,
        now: str,
    ) -> str:
        """Persist one control run and its immutable findings.

        Re-recording an identical run and finding set is idempotent; a
        different finding under an existing id is refused.  Findings are
        never updated, so a review cannot rewrite the control outcome.
        """
        with self.transaction():
            existing = self._connection.execute(
                "SELECT input_digest, periods_json, dimension FROM audit_run WHERE id = ?",
                (run.id,),
            ).fetchone()
            if existing is None:
                self._execute(
                    "INSERT INTO audit_run (id, workspace_id, snapshot_id, input_digest, "
                    "model_version, periods_json, dimension, control_set_version, "
                    "counts_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run.id,
                        run.workspace_id,
                        run.snapshot_id,
                        run.input_digest,
                        run.model_version,
                        run.periods_json,
                        run.dimension,
                        run.control_set_version,
                        run.counts_json,
                        run.created_at,
                    ),
                    actor=actor,
                    now=now,
                    operation="record_audit_run",
                    entity="audit_run",
                    entity_ids=[run.id],
                )
            elif (
                existing[0] != run.input_digest
                or existing[1] != run.periods_json
                or existing[2] != run.dimension
            ):
                raise ConstraintViolationError(
                    f"audit run {run.id!r} already exists with different scope; "
                    "control runs are append-only"
                )
            for finding in findings:
                existing_finding = self._connection.execute(
                    "SELECT input_digest, classification, observed, expected "
                    "FROM audit_finding WHERE finding_id = ?",
                    (finding.finding_id,),
                ).fetchone()
                if existing_finding is not None:
                    if (
                        existing_finding[0] != finding.input_digest
                        or existing_finding[1] != finding.classification
                        or existing_finding[2] != finding.observed
                        or existing_finding[3] != finding.expected
                    ):
                        raise ConstraintViolationError(
                            f"audit finding {finding.finding_id!r} already exists with "
                            "different content; findings are append-only"
                        )
                    continue
                self._execute(
                    "INSERT INTO audit_finding (finding_id, run_id, snapshot_id, "
                    "input_digest, control_id, control_version, period_id, account_code, "
                    "classification, status, observed, expected, reason, currency, "
                    "evidence_json, dimensions_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "?, ?, ?, ?, ?, ?)",
                    (
                        finding.finding_id,
                        finding.run_id,
                        finding.snapshot_id,
                        finding.input_digest,
                        finding.control_id,
                        finding.control_version,
                        finding.period_id,
                        finding.account_code,
                        finding.classification,
                        finding.status,
                        finding.observed,
                        finding.expected,
                        finding.reason,
                        finding.currency,
                        finding.evidence_json,
                        finding.dimensions_json,
                    ),
                    actor=actor,
                    now=now,
                    operation="record_audit_finding",
                    entity="audit_finding",
                    entity_ids=[finding.finding_id],
                )
        return run.id

    def append_audit_review(
        self,
        *,
        review_id: str,
        finding_id: str,
        reviewer: str,
        decision: str,
        reason: str,
        previous_state: str,
        actor: str,
        now: str,
    ) -> str:
        """Append one human review action; the finding itself never changes."""
        with self.transaction():
            self._execute(
                "INSERT INTO audit_review (id, finding_id, reviewer, decision, reason, "
                "previous_state, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (review_id, finding_id, reviewer, decision, reason, previous_state, now),
                actor=actor,
                now=now,
                operation="append_audit_review",
                entity="audit_review",
                entity_ids=[review_id],
            )
        return review_id

    # -- change log --------------------------------------------------------

    def change_entries(self) -> list[tuple[int, str, str, str, str, str, str]]:
        """Return every change-log entry, ordered by sequence number."""
        return self._connection.execute(
            "SELECT seq, actor, ts, operation, entity, entity_ids_json, "
            "payload_digest FROM change_log ORDER BY seq"
        ).fetchall()

    # -- internals ---------------------------------------------------------

    def _change_log_digest(
        self,
        *,
        operation: str,
        entity: str,
        entity_ids: list[str],
        values: list[object],
    ) -> str:
        """Return the SHA-256 of the canonical JSON of one written payload.

        The payload is the same object the generic canonicaliser would
        serialise (``entity``, ``entity_ids``, ``operation``, ``values``);
        when every value is a plain primitive or a one-level list of strings
        the text is assembled directly with the shared escaping rule, which
        is byte-for-byte identical and avoids re-entering the generic
        canonicaliser per row.
        """
        if all(_is_primitive_text_value(value) for value in values) and all(
            isinstance(entity_id, str) for entity_id in entity_ids
        ):
            ids_text = ",".join(canonical_json_string(entity_id) for entity_id in entity_ids)
            values_text = ",".join(_primitive_text_value(value) for value in values)
            payload = (
                f'{{"entity":{canonical_json_string(entity)},'
                f'"entity_ids":[{ids_text}],'
                f'"operation":{canonical_json_string(operation)},'
                f'"values":[{values_text}]}}'
            )
            return sha256_hexdigest(payload.encode("utf-8"))
        return sha256_hexdigest(
            canonical_json_bytes(
                {
                    "entity": entity,
                    "entity_ids": entity_ids,
                    "operation": operation,
                    "values": values,
                }
            )
        )

    def _execute(
        self,
        sql: str,
        parameters: tuple[object, ...],
        *,
        actor: str,
        now: str,
        operation: str,
        entity: str,
        entity_ids: list[str],
    ) -> None:
        try:
            self._connection.execute(sql, parameters)
        except sqlite3.IntegrityError as error:
            raise ConstraintViolationError(f"write rejected: {error}") from error
        payload_digest = sha256_hexdigest(
            canonical_json_bytes(
                {
                    "entity": entity,
                    "entity_ids": entity_ids,
                    "operation": operation,
                    "values": list(parameters),
                }
            )
        )
        self._connection.execute(
            "INSERT INTO change_log (actor, ts, operation, entity, "
            "entity_ids_json, payload_digest) VALUES (?, ?, ?, ?, ?, ?)",
            (
                actor,
                now,
                operation,
                entity,
                canonical_json(entity_ids),
                payload_digest,
            ),
        )
