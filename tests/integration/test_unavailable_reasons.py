"""Phase 1: exact unavailability reasons survive persistence and recomputation.

A ``zero_budget`` percentage used to read back from SQLite as the generic
``missing_value`` because the cell schema had no reason column.  These tests
exercise the full path — kernel fact pack → stored cell → trusted snapshot
fact pack → independent recomputation — and assert the reason is unchanged.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from finagentos.app.compute import compute_period
from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.snapshots import digest_matches_stored, state_digest
from finagentos.data.workspace import create_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.verify.fact_pack_builder import fact_pack_from_kernel, fact_pack_from_snapshot

NOW = "2026-12-01T00:00:00Z"
PERIOD = "2026-11"
CALENDAR = FiscalCalendar(start_month=1)
SELECTION = {"actual": "b-actual", "budget": "b-budget"}
REVENUE_PCT = "2026-11:leaf:REV-001:pct"
OPEX_PCT = "2026-11:leaf:OPX-001:pct"


def _seed(writer: WorkspaceWriter) -> None:
    writer.register_period(Period(2026, 11), CALENDAR, actor="test", now=NOW)
    for account, account_id in (
        (Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10), "acc_rev"),
        (Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20), "acc_cogs"),
        (
            Account(
                "OPX-001",
                "People",
                AccountType.OPEX,
                category=AccountCategory.PEOPLE,
                ordinal=30,
            ),
            "acc_opex",
        ),
        (
            Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, derived=True, ordinal=40),
            "acc_gp",
        ),
    ):
        writer.register_account(account, account_id=account_id, actor="test", now=NOW)

    def batch(batch_id: str, kind: str, sha: str, rows: list[tuple[str, str, int]]) -> None:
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
            [
                (row_id, account_id, PERIOD, "EUR", amount, "{}", "{}", "accepted", [])
                for row_id, account_id, amount in rows
            ],
            batch_id=batch_id,
            source_sha256=sha,
            actor="test",
            now=NOW,
        )

    batch(
        "b-actual",
        "actual",
        "a" * 64,
        [
            ("a-rev", "acc_rev", 120_000),
            ("a-cogs", "acc_cogs", 50_000),
            ("a-opex", "acc_opex", 20_000),
        ],
    )
    # Revenue budget is a genuine zero; the operating-expense budget row is
    # absent entirely.  Those are different unavailability causes and must not
    # collapse into one another after persistence.
    batch(
        "b-budget",
        "budget",
        "c" * 64,
        [("b-rev", "acc_rev", 0), ("b-cogs", "acc_cogs", 60_000)],
    )


@pytest.fixture
def workspace(tmp_path: Path):
    ws = create_workspace(
        tmp_path / "ws",
        name="Reasons Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.6.0",
        applied_at=NOW,
    )
    _seed(WorkspaceWriter(ws))
    yield ws
    ws.close()


def _compute(workspace):
    return compute_period(
        workspace,
        period=PERIOD,
        dataset_batches=SELECTION,
        actor="test",
        now=NOW,
    )


def test_zero_budget_and_missing_budget_survive_persistence(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    kernel = fact_pack_from_kernel(
        computed.snapshot, period=PERIOD, snapshot_id=computed.snapshot_id
    )
    persisted = fact_pack_from_snapshot(reader, computed.snapshot_id)

    for key, expected in ((REVENUE_PCT, "zero_budget"), (OPEX_PCT, "missing_budget")):
        kernel_cell = kernel.cell(key)
        stored_cell = persisted.cell(key)
        assert kernel_cell is not None and stored_cell is not None
        assert kernel_cell.value is None
        assert stored_cell.value is None
        assert kernel_cell.value_reason == expected
        assert stored_cell.value_reason == expected

    # Every cell's reason agrees between the kernel pack and the reloaded pack.
    for key in sorted({cell.cell_key for cell in kernel.cells}):
        left = kernel.cell(key)
        right = persisted.cell(key)
        assert left is not None and right is not None
        assert right.value_reason == left.value_reason, key


def test_reason_is_stored_in_the_row_and_the_recompute_still_matches(workspace) -> None:
    computed = _compute(workspace)
    reader = WorkspaceReader(workspace)
    stored = {cell.cell_key: cell for cell in reader.cells(computed.snapshot_id)}
    assert stored[REVENUE_PCT].value_text == ""
    assert stored[REVENUE_PCT].value_reason == "zero_budget"
    assert stored[OPEX_PCT].value_reason == "missing_budget"

    result = recompute_snapshot(workspace, computed.snapshot_id)
    assert result.status is RecomputeStatus.MATCH
    assert result.recomputed_digest == result.stored_digest


def test_report_from_the_persisted_pack_keeps_the_exact_reason(workspace) -> None:
    from finagentos.report import (
        build_management_report,
        render_html,
        render_markdown,
        render_variance_csv,
    )

    computed = _compute(workspace)
    persisted = fact_pack_from_snapshot(WorkspaceReader(workspace), computed.snapshot_id)
    report = build_management_report(
        computed.snapshot,
        period=PERIOD,
        registry_version="1.0.0",
        fact_pack=persisted,
    )
    html = render_html(report)
    markdown = render_markdown(report)
    csv_text = render_variance_csv(report)
    for text in (html, markdown, csv_text):
        assert "zero_budget" in text
        assert "missing_budget" in text


def _cell(*, reason: str | None) -> ModelCellRecord:
    return ModelCellRecord(
        snapshot_id="snap-x",
        cell_key="2026-11:leaf:REV-001:pct",
        metric_identity="pnl:leaf:REV-001:2026-11:pct",
        account_id="REV-001",
        period_id=PERIOD,
        currency="EUR",
        unit_kind="percent",
        unit_scale=0,
        comparison_basis="actual_vs_budget",
        direction="na",
        value_text="",
        value_minor=None,
        formula=None,
        lineage_json="{}",
        ordinal=0,
        value_reason=reason,
    )


def test_digest_covers_the_reason_and_keeps_a_legacy_view() -> None:
    with_reason = _cell(reason="zero_budget")
    without_reason = _cell(reason=None)

    assert state_digest([with_reason]) != state_digest([without_reason])
    # The legacy view ignores the reason, so a pre-v3 snapshot keeps its digest.
    assert state_digest([with_reason], include_value_reasons=False) == state_digest(
        [without_reason], include_value_reasons=False
    )
    assert digest_matches_stored(
        [with_reason], state_digest([with_reason]), recorded_schema_version=3
    ) == state_digest([with_reason])
    legacy_digest = state_digest([without_reason])
    # A snapshot recorded before v3 may still match its historical digest...
    assert (
        digest_matches_stored([with_reason], legacy_digest, recorded_schema_version=2)
        == legacy_digest
    )
    # ...but a v3 snapshot may never be downgraded to the legacy view.
    assert digest_matches_stored([with_reason], legacy_digest, recorded_schema_version=3) is None
    assert digest_matches_stored([without_reason], "f" * 64, recorded_schema_version=3) is None
