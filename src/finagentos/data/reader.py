"""The read-only interface of the storage layer.

:class:`WorkspaceReader` exposes workspace configuration, chart of accounts,
calendar, import batches and rows, model snapshots and cells, and the change
log — as pure queries over an open :class:`~finagentos.data.workspace.Workspace`.
It performs no write and is the surface granted to the future agent
(ARCHITECTURE.md §4: read access is structural, not policy).

:meth:`WorkspaceReader.open_read_only` binds the reader to a workspace opened
with SQLite ``mode=ro`` and ``PRAGMA query_only = ON``; the database engine,
not naming or import hygiene, refuses mutations.  Every query here is a fixed,
parameterised statement.  There is deliberately no ``execute``, ``query`` or
arbitrary-SQL method: a future tool layer cannot turn this interface into a
general SQL console.  This is a capability boundary, not a complete security
sandbox.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import ClassVar

from finagentos.data.errors import SnapshotIntegrityError
from finagentos.data.records import (
    AdvancedWindowRecord,
    AuditFindingRecord,
    AuditReviewRecord,
    AuditRunRecord,
    CellLineage,
    ChangeEntry,
    ClaimRecord,
    ClaimReviewRecord,
    ImportBatchRecord,
    ImportRowRecord,
    ModelCellRecord,
    SnapshotHeader,
)
from finagentos.data.snapshots import (
    lineage_from_json,
    state_digest,
    verify_snapshot_files,
)
from finagentos.data.workspace import Workspace, WorkspaceConfig, open_read_only_workspace
from finagentos.domain.accounts import Account, AccountCategory, AccountType, SignRule

__all__ = ["WorkspaceReader"]


@dataclasses.dataclass(frozen=True)
class PeriodRecord:
    """A calendar period, read back from the workspace."""

    id: str
    start_date: str
    end_date: str
    fiscal_year_label: str
    is_closed: bool


@dataclasses.dataclass(frozen=True)
class DriverRecord:
    """One stored driver assumption."""

    id: str
    account_id: str
    period_scope: str
    driver_key: str
    quantity_text: str
    rate_minor: int | None
    unit: str | None
    effective_from: str


class WorkspaceReader:
    """Read-only queries over one open workspace."""

    def __init__(self, workspace: Workspace, *, owns_connection: bool = False) -> None:
        """Bind the reader to one open workspace.

        Args:
            workspace: the workspace to query.
            owns_connection: when true (set by :meth:`open_read_only`), closing
                the reader closes the workspace connection it opened.
        """
        self._workspace = workspace
        self._connection = workspace.connection
        self._owns_connection = owns_connection

    @classmethod
    def open_read_only(cls, root: Path) -> WorkspaceReader:
        """Open ``root`` read-only and return a reader that owns the handle."""
        return cls(open_read_only_workspace(root), owns_connection=True)

    def close(self) -> None:
        """Close the connection when this reader opened it."""
        if self._owns_connection:
            self._workspace.close()
            self._owns_connection = False

    def __enter__(self) -> WorkspaceReader:
        """Return this reader for use as a context manager."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """Close an owned read-only connection; leave a borrowed one open."""
        self.close()

    # -- configuration and chart -------------------------------------------

    def accounts(self) -> list[Account]:
        """Return the chart of accounts in statement order."""
        rows = self._connection.execute(
            "SELECT code, name, type, category, sign_rule, ordinal, derived, "
            "parent_account_id FROM account ORDER BY ordinal, code"
        ).fetchall()
        accounts = []
        for row in rows:
            accounts.append(
                Account(
                    code=row[0],
                    name=row[1],
                    account_type=AccountType(row[2]),
                    category=AccountCategory(row[3]) if row[3] is not None else None,
                    sign_rule=SignRule(row[4]),
                    ordinal=row[5],
                    derived=bool(row[6]),
                    parent_account_id=row[7],
                )
            )
        return accounts

    def account_id_codes(self) -> dict[str, str]:
        """Return the mapping of stored account ids to their account codes.

        Import rows reference the stored account id; the kernel's chart is
        keyed by account code, so the adapter needs this translation.
        """
        rows = self._connection.execute("SELECT id, code FROM account ORDER BY code").fetchall()
        return {row[0]: row[1] for row in rows}

    def workspace_config(self) -> WorkspaceConfig:
        """Return the workspace configuration (currency, model version)."""
        return self._workspace.config

    def periods(self) -> list[PeriodRecord]:
        """Return the calendar periods, earliest first."""
        rows = self._connection.execute(
            "SELECT id, start_date, end_date, fiscal_year_label, is_closed FROM period ORDER BY id"
        ).fetchall()
        return [
            PeriodRecord(
                id=row[0],
                start_date=row[1],
                end_date=row[2],
                fiscal_year_label=row[3],
                is_closed=bool(row[4]),
            )
            for row in rows
        ]

    # -- imports -----------------------------------------------------------

    def import_batches(self) -> list[ImportBatchRecord]:
        """Return every import batch, oldest first."""
        rows = self._connection.execute(
            "SELECT id, workspace_id, kind, source_path, source_sha256, format, "
            "mapping_version, mapping_digest, row_count, imported_at, status "
            "FROM import_batch ORDER BY imported_at, id"
        ).fetchall()
        return [ImportBatchRecord(*row) for row in rows]

    def batch(self, batch_id: str) -> ImportBatchRecord | None:
        """Return one import batch, or ``None`` if unknown."""
        row = self._connection.execute(
            "SELECT id, workspace_id, kind, source_path, source_sha256, format, "
            "mapping_version, mapping_digest, row_count, imported_at, status "
            "FROM import_batch WHERE id = ?",
            (batch_id,),
        ).fetchone()
        return ImportBatchRecord(*row) if row is not None else None

    def import_rows(self, batch_id: str) -> list[ImportRowRecord]:
        """Return the rows of one import batch, in stored order."""
        rows = self._connection.execute(
            "SELECT id, batch_id, row_id, account_id, period_id, amount_minor, "
            "currency, dimension_json, raw_json, row_status, reason_codes_json "
            "FROM import_row WHERE batch_id = ? ORDER BY id",
            (batch_id,),
        ).fetchall()
        return [ImportRowRecord(*row) for row in rows]

    # -- snapshots ---------------------------------------------------------

    def driver_assumptions(self) -> list[DriverRecord]:
        """Return every stored driver assumption, in id order.

        ``driver_key`` is the dataset label the assumption belongs to: an
        actual driver and a budget driver are never combined silently.
        """
        rows = self._connection.execute(
            "SELECT id, account_id, period_scope, driver_key, quantity_text, "
            "rate_minor, unit, effective_from FROM driver_assumption ORDER BY id"
        ).fetchall()
        return [DriverRecord(*row) for row in rows]

    def snapshots(self) -> list[SnapshotHeader]:
        """Return every snapshot header, oldest first."""
        rows = self._connection.execute(
            "SELECT id, workspace_id, model_version, schema_versions_json, "
            "input_digest, mapping_digest, state_digest, created_at, manifest_json "
            "FROM model_snapshot ORDER BY created_at, id"
        ).fetchall()
        return [SnapshotHeader(*row) for row in rows]

    def snapshot(self, snapshot_id: str) -> SnapshotHeader | None:
        """Return one snapshot header, or ``None`` if unknown."""
        row = self._connection.execute(
            "SELECT id, workspace_id, model_version, schema_versions_json, "
            "input_digest, mapping_digest, state_digest, created_at, manifest_json "
            "FROM model_snapshot WHERE id = ?",
            (snapshot_id,),
        ).fetchone()
        return SnapshotHeader(*row) if row is not None else None

    def cells(self, snapshot_id: str) -> list[ModelCellRecord]:
        """Return the cells of a snapshot, in cell-key order."""
        rows = self._connection.execute(
            "SELECT snapshot_id, cell_key, metric_identity, account_id, period_id, "
            "currency, unit_kind, unit_scale, comparison_basis, direction, "
            "value_text, value_minor, formula, lineage_json, ordinal, value_reason "
            "FROM model_cell WHERE snapshot_id = ? ORDER BY cell_key",
            (snapshot_id,),
        ).fetchall()
        return [ModelCellRecord(*row) for row in rows]

    def cell(self, snapshot_id: str, cell_key: str) -> ModelCellRecord | None:
        """Return one cell, or ``None`` if unknown."""
        rows = self.cells(snapshot_id)
        for record in rows:
            if record.cell_key == cell_key:
                return record
        return None

    def cell_lineage(self, snapshot_id: str, cell_key: str) -> CellLineage | None:
        """Return the parsed lineage of one cell, or ``None``."""
        record = self.cell(snapshot_id, cell_key)
        if record is None:
            return None
        header = self.snapshot(snapshot_id)
        assert header is not None
        return lineage_from_json(
            record.lineage_json,
            snapshot_id=snapshot_id,
            state_digest_value=header.state_digest,
            model_version=header.model_version,
        )

    def verify_snapshot(self, snapshot_id: str) -> None:
        """Verify a snapshot end to end: DB digest vs stored artefacts.

        Raises:
            SnapshotIntegrityError: the SQLite rows, the stored file artefacts
                or the recorded digest disagree.
        """
        header = self.snapshot(snapshot_id)
        if header is None:
            raise SnapshotIntegrityError(f"unknown snapshot {snapshot_id}")
        verify_snapshot_files(self._workspace.snapshots_dir, snapshot_id, header.state_digest)
        stored = self.cells(snapshot_id)
        if state_digest(stored) != header.state_digest:
            raise SnapshotIntegrityError(
                f"snapshot {snapshot_id} database rows do not match its digest"
            )

    # -- claim ledger ------------------------------------------------------

    _CLAIM_COLUMNS: ClassVar[str] = (
        "id, snapshot_id, claim_type, text, typed_json, evidence_json, status, "
        "reason_code, reasons_json, model_id, prompt_version, fact_pack_digest, "
        "verification_version, tool_registry_version, created_at"
    )

    def claims(self, snapshot_id: str | None = None) -> list[ClaimRecord]:
        """Return durable claims, oldest first, optionally for one snapshot."""
        if snapshot_id is None:
            rows = self._connection.execute(
                f"SELECT {self._CLAIM_COLUMNS} FROM claim ORDER BY created_at, id"
            ).fetchall()
        else:
            rows = self._connection.execute(
                f"SELECT {self._CLAIM_COLUMNS} FROM claim WHERE snapshot_id = ? "
                "ORDER BY created_at, id",
                (snapshot_id,),
            ).fetchall()
        return [ClaimRecord(*row) for row in rows]

    def claim(self, claim_id: str) -> ClaimRecord | None:
        """Return one durable claim, or ``None`` if unknown."""
        row = self._connection.execute(
            f"SELECT {self._CLAIM_COLUMNS} FROM claim WHERE id = ?", (claim_id,)
        ).fetchone()
        return ClaimRecord(*row) if row is not None else None

    def claim_reviews(self, claim_id: str) -> list[ClaimReviewRecord]:
        """Return reviewer actions for one claim, in append order."""
        rows = self._connection.execute(
            "SELECT id, claim_id, reviewer, decision, reason, created_at "
            "FROM claim_review WHERE claim_id = ? ORDER BY created_at, id",
            (claim_id,),
        ).fetchall()
        return [ClaimReviewRecord(*row) for row in rows]

    # -- derived window results and audit trail -----------------------------

    _WINDOW_COLUMNS: ClassVar[str] = (
        "snapshot_id, result_id, window_type, window_token, metric_identity, metric, "
        "kind, status, currency, actual_label, comparison_label, source_digest, "
        "result_digest, value_text, comparison_text, variation_text, ratio_text, created_at"
    )

    def window_results(self, snapshot_id: str) -> list[AdvancedWindowRecord]:
        """Return persisted advanced window results of one snapshot."""
        rows = self._connection.execute(
            f"SELECT {self._WINDOW_COLUMNS} FROM advanced_window_result "
            "WHERE snapshot_id = ? ORDER BY metric_identity, window_type",
            (snapshot_id,),
        ).fetchall()
        return [AdvancedWindowRecord(*row) for row in rows]

    def window_result(self, snapshot_id: str, metric_identity: str) -> AdvancedWindowRecord | None:
        """Return one persisted window result by its metric identity."""
        row = self._connection.execute(
            f"SELECT {self._WINDOW_COLUMNS} FROM advanced_window_result "
            "WHERE snapshot_id = ? AND metric_identity = ?",
            (snapshot_id, metric_identity),
        ).fetchone()
        return AdvancedWindowRecord(*row) if row is not None else None

    _AUDIT_RUN_COLUMNS: ClassVar[str] = (
        "id, workspace_id, snapshot_id, input_digest, model_version, periods_json, "
        "dimension, control_set_version, counts_json, created_at"
    )

    def audit_runs(self, snapshot_id: str | None = None) -> list[AuditRunRecord]:
        """Return persisted control runs, optionally for one snapshot."""
        if snapshot_id is None:
            rows = self._connection.execute(
                f"SELECT {self._AUDIT_RUN_COLUMNS} FROM audit_run ORDER BY created_at, id"
            ).fetchall()
        else:
            rows = self._connection.execute(
                f"SELECT {self._AUDIT_RUN_COLUMNS} FROM audit_run WHERE snapshot_id = ? "
                "ORDER BY created_at, id",
                (snapshot_id,),
            ).fetchall()
        return [AuditRunRecord(*row) for row in rows]

    def audit_run(self, run_id: str) -> AuditRunRecord | None:
        """Return one persisted control run, or ``None``."""
        row = self._connection.execute(
            f"SELECT {self._AUDIT_RUN_COLUMNS} FROM audit_run WHERE id = ?", (run_id,)
        ).fetchone()
        return AuditRunRecord(*row) if row is not None else None

    _AUDIT_FINDING_COLUMNS: ClassVar[str] = (
        "finding_id, run_id, snapshot_id, input_digest, control_id, control_version, "
        "period_id, account_code, classification, status, observed, expected, reason, "
        "currency, evidence_json, dimensions_json"
    )

    def audit_findings(self, run_id: str) -> list[AuditFindingRecord]:
        """Return the immutable findings of one control run."""
        rows = self._connection.execute(
            f"SELECT {self._AUDIT_FINDING_COLUMNS} FROM audit_finding WHERE run_id = ? "
            "ORDER BY control_id, period_id, finding_id",
            (run_id,),
        ).fetchall()
        return [AuditFindingRecord(*row) for row in rows]

    def audit_finding(self, finding_id: str) -> AuditFindingRecord | None:
        """Return one immutable finding, or ``None``."""
        row = self._connection.execute(
            f"SELECT {self._AUDIT_FINDING_COLUMNS} FROM audit_finding WHERE finding_id = ?",
            (finding_id,),
        ).fetchone()
        return AuditFindingRecord(*row) if row is not None else None

    def audit_reviews(self, finding_id: str) -> list[AuditReviewRecord]:
        """Return the append-only review history of one finding."""
        rows = self._connection.execute(
            "SELECT id, finding_id, reviewer, decision, reason, previous_state, created_at "
            "FROM audit_review WHERE finding_id = ? ORDER BY created_at, id",
            (finding_id,),
        ).fetchall()
        return [AuditReviewRecord(*row) for row in rows]

    # -- change log --------------------------------------------------------

    def change_log(self) -> list[ChangeEntry]:
        """Return the append-only change log in sequence order."""
        rows = self._connection.execute(
            "SELECT seq, actor, ts, operation, entity, entity_ids_json, "
            "payload_digest FROM change_log ORDER BY seq"
        ).fetchall()
        return [ChangeEntry(*row) for row in rows]

    # -- helpers -----------------------------------------------------------

    def lineage_of(self, snapshot_id: str, cell_key: str) -> list[str]:
        """Return the source row ids behind one cell, decoded from lineage."""
        lineage = self.cell_lineage(snapshot_id, cell_key)
        if lineage is None:
            return []
        return list(lineage.row_ids)

    def raw_row(self, row_id: str) -> dict[str, object] | None:
        """Return the canonical raw JSON payload of an import row."""
        row = self._connection.execute(
            "SELECT raw_json FROM import_row WHERE id = ?", (row_id,)
        ).fetchone()
        if row is None:
            return None
        parsed = json.loads(str(row[0]))
        if not isinstance(parsed, dict):
            raise SnapshotIntegrityError(f"row {row_id} payload is not an object")
        return {str(key): value for key, value in parsed.items()}
