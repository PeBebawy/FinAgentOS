"""FR-19 Excel budget/variance round-trip over a real workspace."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from finagentos.api.services import load_snapshot_view
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.ingest.mapping import load_mapping
from finagentos.ingest.pipeline import import_source
from finagentos.kernel.aggregate import aggregate_metric
from finagentos.kernel.snapshot import snapshot_from_reader
from finagentos.report.budget_workbook import (
    _COLUMN,
    _SHEET_BUDGET,
    export_budget_workbook,
    read_budget_workbook,
    write_budget_csv,
)

NOW = "2026-12-01T00:00:00Z"
MAPPINGS = Path(__file__).resolve().parents[3] / "mappings"


def _book_args(reader: WorkspaceReader, view, snapshot_id: str):
    accounts = reader.accounts()
    return {
        "workspace_id": "demo",
        "snapshot_id": snapshot_id,
        "currency": view.snapshot.currency.code,
        "account_codes": [account.code for account in accounts],
        "leaf_accounts": [account.code for account in accounts if not account.derived],
        "derived_accounts": [account.code for account in accounts if account.derived],
        "exponent": view.snapshot.currency.exponent,
    }


def test_budget_workbook_round_trip(api: dict[str, object], tmp_path: Path) -> None:
    root = Path(api["root"])  # type: ignore[arg-type]
    snapshot_id = str(api["snapshot_id"])
    workspace = open_workspace(root / "demo")
    try:
        reader = WorkspaceReader(workspace)
        writer = WorkspaceWriter(workspace)
        view = load_snapshot_view(reader, snapshot_id)
        periods = ("2026-11",)
        original_digest = view.header.state_digest
        book = tmp_path / "budget.xlsx"
        summary = export_budget_workbook(
            view.snapshot,
            periods=periods,
            workspace_id="demo",
            snapshot_id=snapshot_id,
            output=book,
            state_digest=original_digest,
        )
        assert summary["rows"]
        assert isinstance(summary["rows"], int) and summary["rows"] > 0

        args = _book_args(reader, view, snapshot_id)
        proposal = read_budget_workbook(book, allowed_periods=periods, **args)
        assert proposal.rows
        csv_one = write_budget_csv(proposal, tmp_path / "budget-1.csv")
        mapping = load_mapping(MAPPINGS / "budget_csv_1.0.0.json")
        outcome = import_source(
            reader,
            writer,
            csv_one,
            mapping,
            batch_id="excel-budget-1",
            actor="test",
            now=NOW,
        )
        assert outcome.committed and outcome.batch is not None

        # Baseline and re-imported budget produce the same canonical result.
        actual_batch = view.datasets["actual"]
        before = aggregate_metric(view.snapshot, metric="operating_result", periods=periods)
        unchanged = snapshot_from_reader(
            reader, dataset_batches={"actual": actual_batch, "budget": "excel-budget-1"}
        )
        same = aggregate_metric(unchanged, metric="operating_result", periods=periods)
        assert same.actual == before.actual
        assert same.comparison == before.comparison
        assert same.variance == before.variance

        # Modify one authorised budget value: +100.00 in the last period.
        target_period = periods[-1]
        target = next(
            row
            for row in proposal.rows
            if row.period == target_period and row.account_code == "REV-SUB"
        )
        workbook = load_workbook(book)
        sheet = workbook[_SHEET_BUDGET]
        for row in sheet.iter_rows(min_row=2):
            if (
                str(row[_COLUMN["Account code"] - 1].value) == target.account_code
                and str(row[_COLUMN["Month"] - 1].value) == target_period
            ):
                current = Decimal(target.amount_text)
                row[_COLUMN["Budget (editable)"] - 1].value = current + Decimal("100.00")
                break
        else:  # pragma: no cover - fixture guarantee
            pytest.fail("target budget row not found")
        modified = tmp_path / "budget-modified.xlsx"
        workbook.save(modified)

        changed = read_budget_workbook(modified, allowed_periods=periods, **args)
        changed_row = next(
            row
            for row in changed.rows
            if row.account_code == target.account_code and row.period == target_period
        )
        assert changed_row.amount == Decimal(target.amount_text) + Decimal("100.00")
        csv_two = write_budget_csv(changed, tmp_path / "budget-2.csv")
        second = import_source(
            reader,
            writer,
            csv_two,
            mapping,
            batch_id="excel-budget-2",
            actor="test",
            now=NOW,
        )
        assert second.committed and second.batch is not None

        updated = snapshot_from_reader(
            reader, dataset_batches={"actual": actual_batch, "budget": "excel-budget-2"}
        )
        after = aggregate_metric(updated, metric="operating_result", periods=periods)
        assert after.comparison is not None and before.comparison is not None
        assert after.comparison.amount - before.comparison.amount == Decimal("100.00")
        assert after.variance is not None and before.variance is not None
        assert after.variance.amount - before.variance.amount == Decimal("-100.00")

        # The original snapshot is untouched and still authenticates.
        assert reader.snapshot(snapshot_id).state_digest == original_digest  # type: ignore[union-attr]
        reader.verify_snapshot(snapshot_id)

        # The new result is independently recomputed from its inputs.
        from finagentos.verify.advanced import recompute_metric_window

        recomputed = recompute_metric_window(
            updated, period=target_period, window_type="month", metric="operating_result"
        )
        assert recomputed.complete
        assert recomputed.value == after.actual.amount  # type: ignore[union-attr]
        assert recomputed.variation == after.variance.amount
    finally:
        workspace.close()
