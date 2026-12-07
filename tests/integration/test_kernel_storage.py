"""Integration tests: kernel over the SQLite storage layer (B3).

The kernel reads only what :class:`WorkspaceReader` exposes; the batches are
selected explicitly, so the adapter can never silently combine actual,
budget or scenario datasets (PRD §7.3).
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.errors import DuplicateImportError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import ImportRowInput, WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    AmbiguousDatasetError,
    Dataset,
    UnknownBatchError,
    articulation_residual,
    build_snapshot,
    contributions,
    drill_through,
    pnl_lines,
    snapshot_from_reader,
    state_digest,
    variance_lines,
)

NOW = "2026-01-01T00:00:00Z"
CALENDAR = FiscalCalendar(start_month=1)
PERIOD = "2026-01"


@pytest.fixture
def workspace(tmp_path: Path):
    workspace = create_workspace(
        tmp_path / "ws",
        name="Demo Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.3.0",
        applied_at=NOW,
    )
    yield workspace
    workspace.close()


@pytest.fixture
def reader(workspace):
    return WorkspaceReader(workspace)


@pytest.fixture
def writer(workspace):
    return WorkspaceWriter(workspace)


def line_of(stmt, code):
    found = stmt.line(code)
    assert found is not None
    return found


def actual_of(line):
    assert line.actual is not None
    return line


def variance_of(line):
    assert line.variance is not None
    return line


def _seed(writer, reader) -> None:
    writer.register_period(Period(2026, 1), CALENDAR, actor="test", now=NOW)
    writer.register_period(Period(2026, 2), CALENDAR, actor="test", now=NOW)
    writer.register_account(
        Account(code="REV-001", name="Product revenue", account_type=AccountType.REVENUE),
        account_id="acc_rev",
        actor="test",
        now=NOW,
    )
    writer.register_account(
        Account(code="COGS-001", name="Cost of sales", account_type=AccountType.COGS),
        account_id="acc_cogs",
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
    writer.register_account(
        Account(
            code="GP-001", name="Gross profit", account_type=AccountType.GROSS_PROFIT, derived=True
        ),
        account_id="acc_gp",
        actor="test",
        now=NOW,
    )
    _ = reader


def _batch(writer, batch_id: str, kind: str, sha: str, rows) -> None:
    writer.create_import_batch(
        batch_id=batch_id,
        kind=kind,
        source_path=f"{batch_id}.csv",
        source_sha256=sha,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=len(rows),
        actor="test",
        now=NOW,
    )
    writer.append_import_rows(
        rows,
        batch_id=batch_id,
        source_sha256=sha,
        actor="test",
        now=NOW,
    )


def _row(
    row_id: str,
    account_id: str,
    period: str,
    amount_minor: int,
    dimension_json: str = "{}",
) -> ImportRowInput:
    return (
        row_id,
        account_id,
        period,
        "EUR",
        amount_minor,
        dimension_json,
        "{}",
        "accepted",
        [],
    )


def test_kernel_builds_a_statement_from_selected_batches(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1200000),
            _row("r2", "acc_cogs", PERIOD, 420000),
            _row("r3", "acc_cloud", PERIOD, 300000),
        ],
    )
    _batch(
        writer,
        "b-budget",
        "budget",
        "c" * 64,
        [
            _row("r4", "acc_rev", PERIOD, 1000000),
            _row("r5", "acc_cogs", PERIOD, 400000),
            _row("r6", "acc_cloud", PERIOD, 350000),
        ],
    )
    snap = snapshot_from_reader(
        reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"}
    )
    stmt = pnl_lines(snap, PERIOD)
    # Hand-derived: 12000.00 - 4200.00 = 7800.00; - 3000.00 = 4800.00.
    assert actual_of(stmt.gross_profit()).actual.amount == Decimal("7800.00")
    assert actual_of(stmt.operating_result()).actual.amount == Decimal("4800.00")
    assert articulation_residual(stmt, "actual") == Decimal("0")
    lines = {line.account_code: line for line in variance_lines(snap, PERIOD)}
    assert variance_of(lines["REV-001"]).variance.amount == Decimal("2000.00")
    assert variance_of(lines["OPEX-001"]).variance.amount == Decimal("-500.00")
    assert lines["OPEX-001"].favourability == Favourability.FAVOURABLE


def test_kernel_lineage_traces_to_source_row_ids(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1200000),
            _row("r2", "acc_cogs", PERIOD, 420000),
            _row("r3", "acc_cloud", PERIOD, 300000),
        ],
    )
    _batch(
        writer,
        "b-budget",
        "budget",
        "c" * 64,
        [
            _row("r4", "acc_rev", PERIOD, 1000000),
            _row("r5", "acc_cogs", PERIOD, 400000),
            _row("r6", "acc_cloud", PERIOD, 350000),
        ],
    )
    snap = snapshot_from_reader(
        reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"}
    )
    stmt = pnl_lines(snap, PERIOD)
    revenue = line_of(stmt, "REV-001")
    assert revenue.lineage_batch_ids == ("b-actual", "b-budget")
    assert revenue.lineage_row_ids == ("r1", "r4")
    assert revenue.lineage_source_sha256s == ("a" * 64, "c" * 64)
    assert revenue.model_version == "0.3.0"


def test_a_batch_may_be_selected_only_once(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1200000),
            _row("r2", "acc_cogs", PERIOD, 420000),
            _row("r3", "acc_cloud", PERIOD, 300000),
        ],
    )
    with pytest.raises(ValueError, match="at most one dataset"):
        snapshot_from_reader(reader, dataset_batches={"actual": "b-actual", "budget": "b-actual"})


def test_an_unknown_batch_is_refused(workspace, writer, reader) -> None:
    _seed(writer, reader)
    with pytest.raises(UnknownBatchError):
        snapshot_from_reader(reader, dataset_batches={"actual": "missing-batch"})


def test_blocked_rows_are_not_computed(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1200000),
            _row("r2", "acc_cogs", PERIOD, 420000),
            _row("r3", "acc_cloud", PERIOD, 300000),
            _row(
                "r4",
                "acc_rev",
                PERIOD,
                999,
            ),  # a blocked duplicate would double-count
        ],
    )
    # Mark r4 blocked the way the ingest layer will.
    writer._connection.execute("UPDATE import_row SET row_status = 'blocked' WHERE row_id = 'r4'")
    writer._connection.commit()
    _batch(
        writer,
        "b-budget",
        "budget",
        "c" * 64,
        [
            _row("r5", "acc_rev", PERIOD, 1000000),
            _row("r6", "acc_cogs", PERIOD, 400000),
            _row("r7", "acc_cloud", PERIOD, 350000),
        ],
    )
    snap = snapshot_from_reader(
        reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"}
    )
    stmt = pnl_lines(snap, PERIOD)
    assert actual_of(stmt.gross_profit()).actual.amount == Decimal("7800.00")


def test_reimporting_a_source_is_detected_not_duplicated(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1200000),
            _row("r2", "acc_cogs", PERIOD, 420000),
            _row("r3", "acc_cloud", PERIOD, 300000),
        ],
    )
    with pytest.raises(DuplicateImportError):
        _batch(
            writer,
            "b-actual-again",
            "actual",
            "a" * 64,
            [
                _row("r1", "acc_rev", PERIOD, 1200000),
                _row("r2", "acc_cogs", PERIOD, 420000),
                _row("r3", "acc_cloud", PERIOD, 300000),
            ],
        )
    # The kernel computed over one batch only: no double counting.
    _batch(
        writer,
        "b-budget",
        "budget",
        "c" * 64,
        [
            _row("r4", "acc_rev", PERIOD, 1000000),
            _row("r5", "acc_cogs", PERIOD, 400000),
            _row("r6", "acc_cloud", PERIOD, 350000),
        ],
    )
    snap = snapshot_from_reader(
        reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"}
    )
    assert actual_of(pnl_lines(snap, PERIOD).gross_profit()).actual.amount == Decimal("7800.00")
    assert state_digest(snap) == state_digest(
        snapshot_from_reader(reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"})
    )


def test_two_actual_batches_make_the_kind_lookup_ambiguous(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual-1",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1200000),
            _row("r2", "acc_cogs", PERIOD, 420000),
            _row("r3", "acc_cloud", PERIOD, 300000),
        ],
    )
    _batch(
        writer,
        "b-actual-2",
        "actual",
        "e" * 64,
        [
            _row("r7", "acc_rev", "2026-02", 50000),
            _row("r8", "acc_cogs", "2026-02", 10000),
            _row("r9", "acc_cloud", "2026-02", 5000),
        ],
    )
    _batch(
        writer,
        "b-budget",
        "budget",
        "c" * 64,
        [
            _row("r4", "acc_rev", PERIOD, 1000000),
            _row("r5", "acc_cogs", PERIOD, 400000),
            _row("r6", "acc_cloud", PERIOD, 350000),
        ],
    )
    snap = snapshot_from_reader(
        reader,
        dataset_batches={"actual-1": "b-actual-1", "actual-2": "b-actual-2", "budget": "b-budget"},
        actual_label="actual-1",
    )
    with pytest.raises(AmbiguousDatasetError):
        snap.basis("actual")
    # The explicit label resolves it and the statements stay period-isolated.
    assert actual_of(pnl_lines(snap, PERIOD).gross_profit()).actual.amount == Decimal("7800.00")
    # actual-1 holds no February rows, so February is missing (not zero).
    assert pnl_lines(snap, "2026-02").gross_profit().actual is None
    # Selecting actual-2 explicitly makes February computable: 500.00 - 100.00 = 400.00.
    february = snapshot_from_reader(
        reader,
        dataset_batches={"actual-1": "b-actual-1", "actual-2": "b-actual-2", "budget": "b-budget"},
        actual_label="actual-2",
    )
    feb_stmt = pnl_lines(february, "2026-02")
    assert actual_of(feb_stmt.gross_profit()).actual.amount == Decimal("400.00")


def test_dimensions_travel_from_storage_to_contribution_drill_through(
    workspace, writer, reader
) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row(
                "r1",
                "acc_rev",
                PERIOD,
                1_000_000,
                '{"cost_centre":"CC-100","vendor":"Acme"}',
            ),
            _row("r2", "acc_rev", PERIOD, 200_000, '{"cost_centre":"CC-200"}'),
            # Null and empty values are missing dimensions, not empty strings.
            _row("r3", "acc_rev", PERIOD, 50_000, '{"cost_centre":null,"vendor":""}'),
        ],
    )
    _batch(
        writer,
        "b-budget",
        "budget",
        "c" * 64,
        [_row("r4", "acc_rev", PERIOD, 1_000_000, '{"vendor":"Beta"}')],
    )
    snap = snapshot_from_reader(
        reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"}
    )

    actual_rows = {item.row_id: item for item in snap.dataset("actual").rows}
    assert actual_rows["r1"].dimensions == (("cost_centre", "CC-100"), ("vendor", "Acme"))
    assert actual_rows["r2"].dimensions == (("cost_centre", "CC-200"),)
    assert actual_rows["r3"].dimensions == ()
    assert dict(actual_rows["r1"].dimensions)["vendor"] == "Acme"
    assert "vendor" not in dict(actual_rows["r2"].dimensions)

    ranking = contributions(snap, PERIOD, "REV-001")
    row = drill_through(ranking, "2026-01:contribution:REV-001:REV-001")
    actual = row.actual
    assert actual is not None
    assert actual.amount == Decimal("12500.00")
    assert [(e.dataset_label, e.row_id, e.amount.amount) for e in row.evidence] == [
        ("actual", "r1", Decimal("10000")),
        ("actual", "r2", Decimal("2000")),
        ("actual", "r3", Decimal("500")),
        ("budget", "r4", Decimal("10000")),
    ]
    assert [e.dimension_map for e in row.evidence] == [
        {"cost_centre": "CC-100", "vendor": "Acme"},
        {"cost_centre": "CC-200"},
        {},
        {"vendor": "Beta"},
    ]

    # Dimensions are evidence, not calculation inputs: removing them leaves
    # every value identical but changes the digest of a dimension-bearing
    # snapshot.  A dimension-free snapshot keeps its previous digest.
    plain = build_snapshot(
        accounts=snap.accounts,
        currency=snap.currency,
        datasets=tuple(
            Dataset(
                dataset.label,
                dataset.kind,
                tuple(replace(item, dimensions=()) for item in dataset.rows),
            )
            for dataset in snap.datasets
        ),
        model_version=snap.model_version,
        actual_label=snap.actual_label,
        comparison_basis=snap.comparison_basis,
    )
    assert state_digest(plain) != state_digest(snap)
    assert state_digest(snap) == state_digest(
        snapshot_from_reader(reader, dataset_batches={"actual": "b-actual", "budget": "b-budget"})
    )
    revenue_actual = line_of(pnl_lines(snap, PERIOD), "REV-001").actual
    assert revenue_actual is not None
    assert revenue_actual.amount == Decimal("12500.00")


def test_a_non_string_dimension_value_is_refused(workspace, writer, reader) -> None:
    _seed(writer, reader)
    _batch(
        writer,
        "b-actual",
        "actual",
        "a" * 64,
        [
            _row("r1", "acc_rev", PERIOD, 1_000_000, '{"cost_centre":123}'),
        ],
    )
    with pytest.raises(ValueError, match="must carry a string value"):
        snapshot_from_reader(reader, dataset_batches={"actual": "b-actual"})
