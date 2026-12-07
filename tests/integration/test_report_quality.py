"""B7.3 data-quality summary built from recorded storage evidence."""

from __future__ import annotations

from pathlib import Path

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import ImportRowInput, WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.report import data_quality_from_reader

NOW = "2026-11-30T12:00:00Z"
PERIOD = "2026-11"
CALENDAR = FiscalCalendar(start_month=1)


@pytest.fixture
def workspace(tmp_path: Path):
    ws = create_workspace(
        tmp_path / "ws",
        name="Quality Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.6.0",
        applied_at=NOW,
    )
    writer = WorkspaceWriter(ws)
    writer.register_period(Period(2026, 11), CALENDAR, actor="test", now=NOW)
    writer.register_period(Period(2026, 10), CALENDAR, actor="test", now=NOW)
    for account, account_id in (
        (Account("REV-001", "Revenue", AccountType.REVENUE), "acc_rev"),
        (
            Account(
                "OPX-001",
                "People",
                AccountType.OPEX,
                category=AccountCategory.PEOPLE,
            ),
            "acc_opex",
        ),
    ):
        writer.register_account(account, account_id=account_id, actor="test", now=NOW)
    writer.create_import_batch(
        batch_id="b-actual",
        kind="actual",
        source_path="actual.csv",
        source_sha256="a" * 64,
        format_name="csv",
        mapping_version="1.0.0",
        mapping_digest="b" * 64,
        row_count=3,
        actor="test",
        now=NOW,
    )
    rows: list[ImportRowInput] = [
        (
            "r1",
            "acc_rev",
            PERIOD,
            "EUR",
            100_000,
            '{"cost_centre":"CC-100"}',
            "{}",
            "accepted",
            [],
        ),
        (
            "r2",
            "acc_opex",
            PERIOD,
            "EUR",
            20_000,
            "{}",
            "{}",
            "warning",
            ["extreme_amount"],
        ),
        (
            "r3",
            "acc_opex",
            "2026-10",
            "EUR",
            1_000,
            '{"description":"October accrual"}',
            "{}",
            "accepted",
            [],
        ),
    ]
    writer.append_import_rows(
        rows, batch_id="b-actual", source_sha256="a" * 64, actor="test", now=NOW
    )
    yield ws
    ws.close()


def test_storage_quality_reports_measured_counts_and_missing_dimensions(workspace) -> None:
    rows = data_quality_from_reader(
        WorkspaceReader(workspace), {"actual": "b-actual"}, period=PERIOD
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.available is True
    assert (row.rows_read, row.accepted, row.warning, row.blocked) == (3, 2, 1, 0)
    assert row.status == "ok"
    # Storage cannot prove source-read/blocked counts; that is stated, not invented.
    assert row.source_counts_available is False
    assert any("source-level read counts are unavailable" in note for note in row.notes)
    # r2 has no dimension and r3 only a description: neither has a financial dimension.
    assert row.missing_dimensions == 2
    assert row.finding_counts == (("extreme_amount", 1),)
    # The selected period is present (r1/r2); October is simply not selected.
    assert row.missing_periods == ()


def test_unknown_batch_is_unavailable_with_null_counts(workspace) -> None:
    rows = data_quality_from_reader(
        WorkspaceReader(workspace), {"budget": "missing-batch"}, period=PERIOD
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.available is False
    assert row.status == "unavailable"
    assert row.rows_read is None
    assert row.accepted is None
    assert row.warning is None
    assert row.blocked is None
    assert row.missing_periods == ()
