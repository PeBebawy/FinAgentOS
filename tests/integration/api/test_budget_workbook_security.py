"""FR-19 workbook security: schema, identity, formulas, duplicates, precision."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import cast

import pytest
from openpyxl import Workbook, load_workbook

from finagentos.api.services import load_snapshot_view
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_workspace
from finagentos.report.budget_workbook import (
    _COLUMN,
    _SHEET_BUDGET,
    _SHEET_METADATA,
    BudgetWorkbookError,
    export_budget_workbook,
    read_budget_workbook,
)

PERIODS = ("2026-11",)


def _args(reader: WorkspaceReader, view, snapshot_id: str) -> dict[str, object]:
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


@pytest.fixture(scope="module")
def workbook_fixture(api: dict[str, object], tmp_path_factory: pytest.TempPathFactory):
    """Export one real workbook and the validation arguments for it."""
    root = Path(cast(str | Path, api["root"]))
    snapshot_id = str(api["snapshot_id"])
    tmp = tmp_path_factory.mktemp("workbook")
    workspace = open_workspace(root / "demo")
    try:
        reader = WorkspaceReader(workspace)
        view = load_snapshot_view(reader, snapshot_id)
        path = tmp / "base.xlsx"
        export_budget_workbook(
            view.snapshot,
            periods=PERIODS,
            workspace_id="demo",
            snapshot_id=snapshot_id,
            output=path,
            state_digest=view.header.state_digest,
        )
        return {"path": path, "args": _args(reader, view, snapshot_id), "root": tmp}
    finally:
        workspace.close()


def _mutated(source: Path, target: Path, mutate) -> Path:
    workbook = load_workbook(source)
    mutate(workbook)
    workbook.save(target)
    return target


def _first_budget_row(sheet):
    for row in sheet.iter_rows(min_row=2):
        if row[_COLUMN["Budget (editable)"] - 1].value not in (None, "", "n/a"):
            return row
    raise AssertionError("fixture has no budget row")


def test_baseline_workbook_is_accepted(workbook_fixture) -> None:
    proposal = read_budget_workbook(
        workbook_fixture["path"],
        allowed_periods=PERIODS,
        **workbook_fixture["args"],
    )
    assert proposal.rows


def test_formula_in_budget_cell_is_refused(workbook_fixture) -> None:
    target = workbook_fixture["root"] / "formula.xlsx"
    _mutated(
        workbook_fixture["path"],
        target,
        lambda book: _first_budget_row(book[_SHEET_BUDGET])[
            _COLUMN["Budget (editable)"] - 1
        ].__setattr__("value", "=1+1"),
    )
    with pytest.raises(BudgetWorkbookError, match="formula"):
        read_budget_workbook(
            target,
            allowed_periods=PERIODS,
            **workbook_fixture["args"],
        )


def test_unexpected_sheet_is_refused(workbook_fixture) -> None:
    target = workbook_fixture["root"] / "extra-sheet.xlsx"
    _mutated(
        workbook_fixture["path"],
        target,
        lambda book: book.create_sheet("Payload"),
    )
    with pytest.raises(BudgetWorkbookError, match="sheets"):
        read_budget_workbook(
            target,
            allowed_periods=PERIODS,
            **workbook_fixture["args"],
        )


def test_cross_workspace_metadata_is_refused(workbook_fixture) -> None:
    target = workbook_fixture["root"] / "cross.xlsx"

    def mutate(book: Workbook) -> None:
        sheet = book[_SHEET_METADATA]
        for row in sheet.iter_rows(min_row=2):
            if row[0].value == "workspace_id":
                sheet.cell(row=row[0].row, column=2).value = "another-workspace"
                return
        raise AssertionError("metadata row missing")

    _mutated(workbook_fixture["path"], target, mutate)
    with pytest.raises(BudgetWorkbookError, match="workspace"):
        read_budget_workbook(
            target,
            allowed_periods=PERIODS,
            **workbook_fixture["args"],
        )


def test_wrong_window_is_refused(workbook_fixture) -> None:
    with pytest.raises(BudgetWorkbookError, match="window"):
        read_budget_workbook(
            workbook_fixture["path"],
            allowed_periods=("2026-12",),
            **workbook_fixture["args"],
        )


def test_duplicate_budget_row_is_refused(workbook_fixture) -> None:
    target = workbook_fixture["root"] / "duplicate.xlsx"

    def mutate(book: Workbook) -> None:
        sheet = book[_SHEET_BUDGET]
        row = _first_budget_row(sheet)
        values = [cell.value for cell in row]
        sheet.insert_rows(3)
        for column, value in enumerate(values, start=1):
            sheet.cell(row=3, column=column).value = value

    _mutated(workbook_fixture["path"], target, mutate)
    with pytest.raises(BudgetWorkbookError, match="duplicate"):
        read_budget_workbook(
            target,
            allowed_periods=PERIODS,
            **workbook_fixture["args"],
        )


def test_sub_minor_unit_precision_is_refused(workbook_fixture) -> None:
    target = workbook_fixture["root"] / "precision.xlsx"

    def mutate(book: Workbook) -> None:
        _first_budget_row(book[_SHEET_BUDGET])[_COLUMN["Budget (editable)"] - 1].value = Decimal(
            "1.001"
        )

    _mutated(workbook_fixture["path"], target, mutate)
    with pytest.raises(BudgetWorkbookError, match="precision"):
        read_budget_workbook(
            target,
            allowed_periods=PERIODS,
            **workbook_fixture["args"],
        )


def test_macro_suffix_is_refused(workbook_fixture) -> None:
    target = workbook_fixture["root"] / "book.xlsm"
    target.write_bytes(workbook_fixture["path"].read_bytes())
    with pytest.raises(BudgetWorkbookError, match="xlsx"):
        read_budget_workbook(
            target,
            allowed_periods=PERIODS,
            **workbook_fixture["args"],
        )
