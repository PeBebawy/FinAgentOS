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
from collections.abc import Iterator
from typing import Final

from finagentos.data.errors import (
    AmountOverflowError,
    ConstraintViolationError,
    DuplicateImportError,
)
from finagentos.data.records import ImportBatchRecord, ModelCellRecord
from finagentos.data.snapshots import state_digest, write_snapshot_files
from finagentos.data.workspace import Workspace
from finagentos.domain.accounts import Account
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.domain.serialization import canonical_json, canonical_json_bytes, sha256_hexdigest

__all__ = ["WorkspaceWriter", "import_row_id"]

_INT64_MIN: Final[int] = -(2**63)
_INT64_MAX: Final[int] = 2**63 - 1

_ROW_ID_LENGTH: Final[int] = 16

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


class WorkspaceWriter:
    """Append-only mutations of one open workspace."""

    def __init__(self, workspace: Workspace) -> None:
        """Bind the writer to one open workspace."""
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
        """Insert import rows; each carries its stable content-derived id."""
        inserted: list[str] = []
        with self.transaction():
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
                row_json = canonical_json(
                    {
                        "account_id": account_id,
                        "amount_minor": amount_minor,
                        "currency": currency,
                        "period_id": period_id,
                        "raw": raw_json,
                        "row_id": row_id,
                    }
                )
                stable_id = import_row_id(source_sha256, row_index, row_json)
                self._execute(
                    "INSERT INTO import_row (id, batch_id, row_id, account_id, "
                    "period_id, amount_minor, currency, dimension_json, raw_json, "
                    "row_status, reason_codes_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                        canonical_json(reason_codes),
                    ),
                    actor=actor,
                    now=now,
                    operation="append_import_row",
                    entity="import_row",
                    entity_ids=[stable_id],
                )
                inserted.append(stable_id)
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
        manifest_json = canonical_json(manifest)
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
                    "lineage_json, ordinal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    ),
                    actor=actor,
                    now=created_at,
                    operation="record_model_cell",
                    entity="model_cell",
                    entity_ids=[f"{header_id}/{cell.cell_key}"],
                )
            snapshot_dir = self._workspace.snapshots_dir / header_id
            try:
                write_snapshot_files(self._workspace.snapshots_dir, cells, manifest)
            except BaseException:
                # Roll back the rows and remove any partial artefact directory
                # so neither side of the write half-happens.
                shutil.rmtree(snapshot_dir, ignore_errors=True)
                raise
        return digest

    # -- change log --------------------------------------------------------

    def change_entries(self) -> list[tuple[int, str, str, str, str, str, str]]:
        """Return every change-log entry, ordered by sequence number."""
        return self._connection.execute(
            "SELECT seq, actor, ts, operation, entity, entity_ids_json, "
            "payload_digest FROM change_log ORDER BY seq"
        ).fetchall()

    # -- internals ---------------------------------------------------------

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
