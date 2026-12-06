"""Integration tests for the data layer: persistence, change log, snapshots.

Every test that names an acceptance criterion proves that criterion:
AC-1.3 (append-only change log), AC-2.2 (stable row ids, duplicate detection),
AC-9.1 (snapshot digests), AC-1.4 (exact minor-unit persistence).
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.errors import (
    AmountOverflowError,
    ConstraintViolationError,
    DuplicateImportError,
    SnapshotIntegrityError,
)
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.schema import CURRENT_SCHEMA_VERSION
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import WorkspaceWriter, import_row_id
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.domain.serialization import sha256_hexdigest

NOW = "2026-01-01T00:00:00Z"
CALENDAR = FiscalCalendar(start_month=1)


@pytest.fixture
def workspace(tmp_path: Path):
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at=NOW,
    )
    yield workspace
    workspace.close()


@pytest.fixture
def writer(workspace):
    return WorkspaceWriter(workspace)


@pytest.fixture
def reader(workspace):
    return WorkspaceReader(workspace)


def _seed_chart(writer: WorkspaceWriter, reader: WorkspaceReader) -> None:
    writer.register_period(Period(2026, 1), CALENDAR, actor="test", now=NOW)
    writer.register_account(
        Account(code="REV-001", name="Product revenue", account_type=AccountType.REVENUE),
        account_id="acc_rev",
        actor="test",
        now=NOW,
    )
    writer.register_account(
        Account(
            code="OPEX-001",
            name="Cloud infrastructure",
            account_type=AccountType.OPEX,
            category=AccountCategory.INFRASTRUCTURE,
        ),
        account_id="acc_cloud",
        actor="test",
        now=NOW,
    )
    assert [a.code for a in reader.accounts()] == ["OPEX-001", "REV-001"]


# -- exact persistence ------------------------------------------------------


def test_ac_1_4_amounts_persist_exactly_in_minor_units(workspace, writer, reader) -> None:
    _seed_chart(writer, reader)
    batch = writer.create_import_batch(
        batch_id="batch-1",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=2,
        actor="test",
        now=NOW,
    )
    writer.append_import_rows(
        [
            (
                "row1",
                "acc_rev",
                "2026-01",
                "EUR",
                123456789,
                "{}",
                "{}",
                "accepted",
                [],
            ),
            (
                "row2",
                "acc_cloud",
                "2026-01",
                "EUR",
                -987654321,
                "{}",
                "{}",
                "accepted",
                [],
            ),
        ],
        batch_id=batch.id,
        source_sha256="a" * 64,
        actor="test",
        now=NOW,
    )
    rows = reader.import_rows("batch-1")
    by_row = {row.row_id: row.amount_minor for row in rows}
    assert by_row == {"row1": 123456789, "row2": -987654321}
    assert reader.snapshot("s1") is None


def test_amount_overflow_is_refused_explicitly(workspace, writer, reader) -> None:
    _seed_chart(writer, reader)
    batch = writer.create_import_batch(
        batch_id="batch-1",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=1,
        actor="test",
        now=NOW,
    )
    with pytest.raises(AmountOverflowError):
        writer.append_import_rows(
            [("row1", "acc_rev", "2026-01", "EUR", 2**63, "{}", "{}", "accepted", [])],
            batch_id=batch.id,
            source_sha256="a" * 64,
            actor="test",
            now=NOW,
        )


# -- duplicate imports and stable ids ----------------------------------------


def test_ac_2_2_duplicate_source_is_detected(writer, reader) -> None:
    writer.create_import_batch(
        batch_id="batch-1",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=0,
        actor="test",
        now=NOW,
    )
    with pytest.raises(DuplicateImportError):
        writer.create_import_batch(
            batch_id="batch-2",
            kind="actuals",
            source_path="actuals-copy.csv",
            source_sha256="a" * 64,
            format_name="csv",
            mapping_version="1.0.0",
            mapping_digest="b" * 64,
            row_count=0,
            actor="test",
            now=NOW,
        )


def test_ac_2_2_reapply_returns_the_original_batch(writer) -> None:
    writer.create_import_batch(
        batch_id="batch-1",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=0,
        actor="test",
        now=NOW,
    )
    again = writer.create_import_batch(
        batch_id="batch-2",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=0,
        actor="test",
        now=NOW,
        allow_reapply=True,
    )
    assert again.id == "batch-1"


def test_row_ids_are_content_derived_and_stable() -> None:
    row_json = json.dumps({"account_id": "acc", "amount_minor": 100})
    expected = sha256_hexdigest(f"{'a' * 64}\n{0}\n{row_json}".encode())[:16]
    assert import_row_id("a" * 64, 0, row_json) == expected
    assert import_row_id("a" * 64, 0, row_json) == import_row_id("a" * 64, 0, row_json)
    assert import_row_id("a" * 64, 1, row_json) != import_row_id("a" * 64, 0, row_json)


# -- change log ---------------------------------------------------------------


def test_ac_1_3_change_log_records_every_operation(writer, reader) -> None:
    _seed_chart(writer, reader)
    entries = reader.change_log()
    operations = [entry.operation for entry in entries]
    assert operations == ["register_period", "register_account", "register_account"]
    assert all(entry.actor == "test" for entry in entries)
    assert all(len(entry.payload_digest) == 64 for entry in entries)


def test_ac_1_3_change_log_is_append_only(writer, reader) -> None:
    _seed_chart(writer, reader)
    entries = reader.change_log()
    first = entries[0]
    with pytest.raises(Exception) as excinfo:
        writer._connection.execute(
            "UPDATE change_log SET actor = 'tampered' WHERE seq = ?", (first.seq,)
        )
    assert "append-only" in str(excinfo.value)
    with pytest.raises(Exception) as excinfo:
        writer._connection.execute("DELETE FROM change_log")
    assert "append-only" in str(excinfo.value)
    writer._connection.rollback()


def test_ac_1_3_no_update_or_delete_api_exists(writer) -> None:
    assert not hasattr(writer, "update")
    assert not hasattr(writer, "delete")


# -- constraint violations -----------------------------------------------------


def test_foreign_key_violation_is_reported_as_constraint_error(workspace, writer) -> None:
    writer.create_import_batch(
        batch_id="batch-1",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=1,
        actor="test",
        now=NOW,
    )
    with pytest.raises(ConstraintViolationError):
        writer.append_import_rows(
            [("row1", "unknown", "2026-01", "EUR", 1, "{}", "{}", "accepted", [])],
            batch_id="batch-1",
            source_sha256="a" * 64,
            actor="test",
            now=NOW,
        )


# -- transactions ---------------------------------------------------------------


def test_transaction_rolls_back_atomically(workspace, writer, reader) -> None:
    _seed_chart(writer, reader)
    with pytest.raises(ConstraintViolationError), writer.transaction():
        writer.register_period(Period(2026, 2), CALENDAR, actor="test", now=NOW)
        writer.append_import_rows(
            [("row1", "unknown", "2026-01", "EUR", 1, "{}", "{}", "accepted", [])],
            batch_id="missing",
            source_sha256="a" * 64,
            actor="test",
            now=NOW,
        )
    assert [p.id for p in reader.periods()] == ["2026-01"]


# -- snapshots -------------------------------------------------------------------


def test_ac_9_1_snapshot_round_trip_is_verifiable(workspace, writer, reader) -> None:
    _seed_chart(writer, reader)
    cells = [
        ModelCellRecord(
            snapshot_id="snap-1",
            cell_key="pnl.gross_profit",
            metric_identity="pnl.gross_profit",
            account_id=None,
            period_id="2026-01",
            currency="EUR",
            unit_kind="currency",
            unit_scale=2,
            comparison_basis="none",
            direction="n_a",
            value_text=canonical_decimal(Decimal("1234.56")),
            value_minor=123456,
            formula=None,
            lineage_json=json.dumps({"row_ids": []}),
            ordinal=0,
        )
    ]
    digest = writer.record_snapshot(
        "snap-1",
        cells,
        workspace_id="local",
        model_version="0.0.0",
        schema_versions={"data": CURRENT_SCHEMA_VERSION},
        input_digest="c" * 64,
        mapping_digest="b" * 64,
        created_at=NOW,
        actor="test",
    )
    header = reader.snapshot("snap-1")
    assert header is not None
    assert header.state_digest == digest
    reader.verify_snapshot("snap-1")

    snapshot_dir = workspace.snapshots_dir / "snap-1"
    assert (snapshot_dir / "cells.jsonl").exists()
    assert (snapshot_dir / "manifest.json").exists()
    lines = (snapshot_dir / "cells.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["cell_key"] == "pnl.gross_profit"


def test_ac_9_1_tampered_snapshot_is_detected(workspace, writer, reader) -> None:
    cells = [
        ModelCellRecord(
            snapshot_id="snap-1",
            cell_key="pnl.gross_profit",
            metric_identity="pnl.gross_profit",
            account_id=None,
            period_id=None,
            currency="EUR",
            unit_kind="currency",
            unit_scale=2,
            comparison_basis="none",
            direction="n_a",
            value_text=canonical_decimal(Decimal("1.00")),
            value_minor=100,
            formula=None,
            lineage_json=json.dumps({"row_ids": []}),
            ordinal=0,
        )
    ]
    writer.record_snapshot(
        "snap-1",
        cells,
        workspace_id="local",
        model_version="0.0.0",
        schema_versions={"data": CURRENT_SCHEMA_VERSION},
        input_digest="c" * 64,
        mapping_digest="b" * 64,
        created_at=NOW,
        actor="test",
    )
    snapshot_dir = workspace.snapshots_dir / "snap-1"
    cells_path = snapshot_dir / "cells.jsonl"
    payload = json.loads(cells_path.read_text(encoding="utf-8"))
    payload["value_minor"] = 999
    cells_path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    with pytest.raises(SnapshotIntegrityError):
        reader.verify_snapshot("snap-1")


def test_snapshot_state_digest_is_deterministic(workspace, writer) -> None:
    make_cells = lambda: [  # noqa: E731
        ModelCellRecord(
            snapshot_id=f"snap-{i}",
            cell_key=f"cell-{i}",
            metric_identity="pnl.revenue",
            account_id=None,
            period_id=None,
            currency="EUR",
            unit_kind="currency",
            unit_scale=2,
            comparison_basis="none",
            direction="n_a",
            value_text=canonical_decimal(Decimal("10.00")),
            value_minor=1000,
            formula=None,
            lineage_json="{}",
            ordinal=i,
        )
        for i in range(3)
    ]
    from finagentos.data.snapshots import state_digest

    assert state_digest(make_cells()) == state_digest(list(reversed(make_cells())))


# -- lineage ------------------------------------------------------------------------


def test_cell_lineage_resolves_source_rows(workspace, writer, reader) -> None:
    _seed_chart(writer, reader)
    cells = [
        ModelCellRecord(
            snapshot_id="snap-1",
            cell_key="pnl.revenue",
            metric_identity="pnl.revenue",
            account_id="acc_rev",
            period_id="2026-01",
            currency="EUR",
            unit_kind="currency",
            unit_scale=2,
            comparison_basis="none",
            direction="n_a",
            value_text=canonical_decimal(Decimal("100.00")),
            value_minor=10000,
            formula=None,
            lineage_json=json.dumps({"row_ids": ["row-1", "row-2"]}),
            ordinal=0,
        )
    ]
    writer.record_snapshot(
        "snap-1",
        cells,
        workspace_id="local",
        model_version="0.0.0",
        schema_versions={"data": CURRENT_SCHEMA_VERSION},
        input_digest="c" * 64,
        mapping_digest="b" * 64,
        created_at=NOW,
        actor="test",
    )
    lineage = reader.cell_lineage("snap-1", "pnl.revenue")
    assert lineage is not None
    assert lineage.row_ids == ("row-1", "row-2")
    assert lineage.snapshot_id == "snap-1"
    assert lineage.state_digest == reader.snapshot("snap-1").state_digest


# -- change-log digest determinism (regression: was repr()-based) ------------


def _make_writer_and_reader(tmp_path: Path, name: str):
    ws = create_workspace(
        tmp_path / name,
        name=name,
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.0.0",
        applied_at=NOW,
    )
    writer = WorkspaceWriter(ws)
    reader = WorkspaceReader(ws)
    return ws, writer, reader


def test_change_log_digest_depends_on_values_not_statement_shape(
    tmp_path: Path,
) -> None:
    first_ws, first_writer, _ = _make_writer_and_reader(tmp_path, "one")
    second_ws, second_writer, _ = _make_writer_and_reader(tmp_path, "two")
    try:
        # Same statement shape (register_account), different values.
        first_writer.register_account(
            Account(
                code="REV-001",
                name="Product revenue",
                account_type=AccountType.REVENUE,
            ),
            account_id="acc_a",
            actor="test",
            now=NOW,
        )
        second_writer.register_account(
            Account(
                code="OPEX-001",
                name="Cloud infrastructure",
                account_type=AccountType.OPEX,
                category=AccountCategory.INFRASTRUCTURE,
            ),
            account_id="acc_b",
            actor="test",
            now=NOW,
        )
        digest_first = first_ws.connection.execute(
            "SELECT payload_digest FROM change_log WHERE operation = 'register_account'"
        ).fetchone()[0]
        digest_second = second_ws.connection.execute(
            "SELECT payload_digest FROM change_log WHERE operation = 'register_account'"
        ).fetchone()[0]
        assert digest_first != digest_second
        assert len(digest_first) == 64

        # Identical operations on identical inputs are byte-identical.
        third_ws, third_writer, _ = _make_writer_and_reader(tmp_path, "three")
        try:
            third_writer.register_account(
                Account(
                    code="REV-001",
                    name="Product revenue",
                    account_type=AccountType.REVENUE,
                ),
                account_id="acc_a",
                actor="test",
                now=NOW,
            )
            digest_third = third_ws.connection.execute(
                "SELECT payload_digest FROM change_log WHERE operation = 'register_account'"
            ).fetchone()[0]
            assert digest_third == digest_first
        finally:
            third_ws.close()
    finally:
        first_ws.close()
        second_ws.close()


# -- duplicate imports: rows cannot be duplicated ----------------------------


def test_ac_2_2_same_source_same_mapping_is_refused_regardless_of_kind(writer, reader) -> None:
    writer.register_period(Period(2026, 1), CALENDAR, actor="test", now=NOW)
    writer.register_account(
        Account(
            code="REV-001",
            name="Product revenue",
            account_type=AccountType.REVENUE,
        ),
        account_id="acc_rev",
        actor="test",
        now=NOW,
    )
    writer.create_import_batch(
        batch_id="batch-actuals",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=1,
        actor="test",
        now=NOW,
    )
    writer.append_import_rows(
        [("r1", "acc_rev", "2026-01", "EUR", 100, "{}", "{}", "accepted", [])],
        batch_id="batch-actuals",
        source_sha256="a" * 64,
        actor="test",
        now=NOW,
    )
    with pytest.raises(DuplicateImportError):
        writer.create_import_batch(
            batch_id="batch-budget",
            kind="budget",
            source_path="budget.csv",
            source_sha256="a" * 64,
            format_name="csv",
            mapping_version="1.0.0",
            mapping_digest="b" * 64,
            row_count=1,
            actor="test",
            now=NOW,
        )
    # The refused attempt must not have added rows to the original batch.
    assert len(reader.import_rows("batch-actuals")) == 1
    assert reader.batch("batch-budget") is None


def test_ac_2_2_actual_and_budget_differ_by_mapping_digest(writer) -> None:
    writer.create_import_batch(
        batch_id="batch-actuals",
        kind="actuals",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=0,
        actor="test",
        now=NOW,
    )
    budget = writer.create_import_batch(
        batch_id="batch-budget",
        kind="budget",
        source_path="actuals.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="c" * 64,
        row_count=0,
        actor="test",
        now=NOW,
    )
    assert budget.id == "batch-budget"
    assert budget.kind == "budget"


# -- failed snapshot writes leave no inconsistency ---------------------------


def test_ac_9_1_failed_snapshot_file_write_rolls_back_rows(
    workspace, writer, reader, monkeypatch
) -> None:
    import finagentos.data.writer as writer_module

    def _failing_write(snapshots_dir, cells, manifest):
        (snapshots_dir / manifest["id"]).mkdir(parents=True, exist_ok=True)
        (snapshots_dir / manifest["id"] / "cells.jsonl").write_text("partial", encoding="utf-8")
        raise OSError("disk full")

    monkeypatch.setattr(writer_module, "write_snapshot_files", _failing_write)
    with pytest.raises(OSError):
        writer.record_snapshot(
            "snap-1",
            [
                ModelCellRecord(
                    snapshot_id="snap-1",
                    cell_key="pnl.revenue",
                    metric_identity="pnl.revenue",
                    account_id=None,
                    period_id=None,
                    currency="EUR",
                    unit_kind="currency",
                    unit_scale=2,
                    comparison_basis="none",
                    direction="n_a",
                    value_text=canonical_decimal(Decimal("1.00")),
                    value_minor=100,
                    formula=None,
                    lineage_json="{}",
                    ordinal=0,
                )
            ],
            workspace_id="local",
            model_version="0.0.0",
            schema_versions={"data": CURRENT_SCHEMA_VERSION},
            input_digest="c" * 64,
            mapping_digest="b" * 64,
            created_at=NOW,
            actor="test",
        )
    assert reader.snapshot("snap-1") is None
    assert reader.cells("snap-1") == []
    assert not (workspace.snapshots_dir / "snap-1").exists()
    assert all(
        entry.entity not in {"model_snapshot", "model_cell"} for entry in reader.change_log()
    )


# -- the reader cannot mutate ------------------------------------------------


def test_reader_exposes_no_mutation_methods(reader) -> None:
    forbidden = (
        "update",
        "delete",
        "insert",
        "drop",
        "create_table",
        "alter",
        "register_",
        "append_",
        "record_",
        "add_",
    )
    public = [name for name in dir(reader) if not name.startswith("_")]
    for name in public:
        for prefix in forbidden:
            assert not name.lower().startswith(prefix), f"reader exposes {name!r}"


def test_reader_module_contains_no_data_manipulation_sql() -> None:
    from pathlib import Path as _Path

    source = _Path("src/finagentos/data/reader.py").read_text(encoding="utf-8")
    for statement in ("INSERT", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "CREATE "):
        assert statement not in source, f"reader module contains {statement!r}"
