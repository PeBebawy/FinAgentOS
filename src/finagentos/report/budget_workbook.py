"""FR-19 Excel budget/variance round-trip.

Export writes one professional workbook from authoritative kernel output:

* ``Metadata`` — workbook schema, workspace, snapshot, model version, currency
  and the exact reporting window;
* ``Budget & Variance`` — one row per P&L line and month.  Actual, budget,
  variance, percentage, favourability and missing-value reasons come from the
  kernel.  Budget cells are the editable input; everything else is calculated.
* exact canonical decimal columns — Excel stores numbers as binary doubles, so
  a machine-readable, exactly reproducible text form travels beside every
  monetary value.  Formatting never changes an authoritative value.

Import is deliberately narrow.  It validates the workbook schema, version,
workspace, snapshot, periods, accounts, currency, duplicates and precision;
it refuses formulas, macros, unexpected sheets and manipulated metadata; and
it returns *proposed* budget rows.  It never writes actuals or calculated
results.  Applying a proposal goes through the existing import pipeline as a
new budget dataset, so no historical row is overwritten.

Nothing here computes a financial value: values are copied from the kernel and
the import only parses and validates what the analyst typed.
"""

from __future__ import annotations

import contextlib
import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final, cast

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import Cell, MergedCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from finagentos.domain.canonical import canonical_decimal
from finagentos.ingest.limits import (
    MAX_ROWS,
    MAX_SOURCE_BYTES,
    MAX_XLSX_MEMBERS,
    MAX_XLSX_UNCOMPRESSED_BYTES,
)
from finagentos.kernel.aggregate import aggregate_metric
from finagentos.kernel.pnl import LineKind, pnl_lines
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import variance_lines

__all__ = [
    "BUDGET_WORKBOOK_KIND",
    "BUDGET_WORKBOOK_VERSION",
    "BudgetProposal",
    "BudgetProposalRow",
    "BudgetWorkbookError",
    "ProposalRow",
    "export_budget_workbook",
    "read_budget_workbook",
    "write_budget_csv",
]

BUDGET_WORKBOOK_KIND: Final[str] = "finagentos.budget_workbook"
BUDGET_WORKBOOK_VERSION: Final[str] = "1.0.0"

_SHEET_METADATA: Final[str] = "Metadata"
_SHEET_BUDGET: Final[str] = "Budget & Variance"
_METADATA_KEYS: Final[tuple[str, ...]] = (
    "kind",
    "version",
    "workspace_id",
    "snapshot_id",
    "model_version",
    "state_digest",
    "currency",
    "periods",
    "comparison_basis",
)
_HEADERS: Final[tuple[str, ...]] = (
    "Account code",
    "Account name",
    "Account type",
    "Month",
    "Currency",
    "Actual",
    "Budget (editable)",
    "Variance",
    "Variance %",
    "Favourability",
    "Missing reason",
    "Actual (exact decimal)",
    "Budget (exact decimal)",
    "Variance (exact decimal)",
)
_COLUMN: Final[dict[str, int]] = {name: index + 1 for index, name in enumerate(_HEADERS)}

MONEY_FORMAT: Final[str] = "#,##0.00;[Red]-#,##0.00"
PERCENT_FORMAT: Final[str] = "0.00%"
_HEADER_FILL: Final[PatternFill] = PatternFill("solid", fgColor="1F2937")
_HEADER_FONT: Final[Font] = Font(bold=True, color="FFFFFF")
_EDITABLE_FILL: Final[PatternFill] = PatternFill("solid", fgColor="FEF3C7")
_TOTAL_FILL: Final[PatternFill] = PatternFill("solid", fgColor="E5E7EB")
_MISSING_TEXT: Final[str] = "n/a"
_SAFE_PREFIX: Final[tuple[str, ...]] = ("=", "+", "-", "@", "\t", "\r")
#: A value Excel would treat as a formula.  A plain negative number starts with
#: ``-`` but is not a formula, so decimal parsing uses this narrower set.
_FORMULA_PREFIX: Final[tuple[str, ...]] = ("=", "+", "@")


class BudgetWorkbookError(ValueError):
    """The workbook is malformed, manipulated or outside the authorised scope."""


@dataclass(frozen=True, slots=True)
class ProposalRow:
    """One validated editable budget row from a workbook."""

    account_code: str
    account_name: str
    period: str
    currency: str
    amount_text: str

    @property
    def amount(self) -> Decimal:
        """Return the exact proposed amount."""
        return Decimal(self.amount_text)


@dataclass(frozen=True, slots=True)
class BudgetProposal:
    """A validated, non-authoritative set of proposed budget rows."""

    workspace_id: str
    snapshot_id: str
    currency: str
    periods: tuple[str, ...]
    rows: tuple[ProposalRow, ...]
    workbook_schema: str
    workbook_version: str

    def to_json(self) -> dict[str, object]:
        """Return a bounded JSON view of the proposal."""
        return {
            "kind": "finagentos.budget_proposal",
            "workspace_id": self.workspace_id,
            "snapshot_id": self.snapshot_id,
            "currency": self.currency,
            "periods": list(self.periods),
            "workbook_version": self.workbook_version,
            "row_count": len(self.rows),
            "rows": [
                {
                    "account_code": row.account_code,
                    "period": row.period,
                    "currency": row.currency,
                    "amount": row.amount_text,
                }
                for row in self.rows
            ],
            "limitations": (
                "Proposed budget values only. They are not financial data until they "
                "are imported through the budget pipeline as a new dataset."
            ),
        }


BudgetProposalRow = ProposalRow


def _safe_text(value: object) -> str:
    """Return a string that Excel cannot interpret as a formula."""
    text = "" if value is None else str(value)
    if text.startswith(_SAFE_PREFIX):
        return "'" + text
    return text


def _money_cell(cell: Cell, value: Decimal | None, *, editable: bool = False) -> None:
    """Write one exact monetary value and its number format."""
    if value is None:
        cell.value = _MISSING_TEXT
        cell.alignment = Alignment(horizontal="right")
        return
    cell.value = value
    cell.number_format = MONEY_FORMAT
    if editable:
        cell.fill = _EDITABLE_FILL


def _decimal_text(value: Decimal | None) -> str:
    """Return the canonical decimal string, or an empty string."""
    return "" if value is None else canonical_decimal(value)


def _exact_cell(cell: Cell, value: Decimal | None) -> None:
    """Write the exact canonical text representation of a value."""
    cell.value = _decimal_text(value)
    cell.number_format = "@"


def export_budget_workbook(
    snapshot: Snapshot,
    *,
    periods: tuple[str, ...],
    workspace_id: str,
    snapshot_id: str,
    output: Path,
    state_digest: str = "",
) -> dict[str, object]:
    """Write the budget/variance workbook for one explicit window.

    Returns a small summary (path, row count, total count) for the CLI/API.
    Raises :class:`BudgetWorkbookError` when the window or snapshot identity is
    invalid.
    """
    if not workspace_id or not snapshot_id:
        raise BudgetWorkbookError("the workbook needs a workspace and snapshot identity")
    if not periods:
        raise BudgetWorkbookError("the workbook needs an explicit reporting window")
    output = Path(output)
    if output.suffix.lower() != ".xlsx":
        raise BudgetWorkbookError("the budget workbook must be written as .xlsx")

    workbook = Workbook()
    metadata = workbook.active
    assert metadata is not None
    metadata.title = _SHEET_METADATA
    metadata_rows = {
        "kind": BUDGET_WORKBOOK_KIND,
        "version": BUDGET_WORKBOOK_VERSION,
        "workspace_id": workspace_id,
        "snapshot_id": snapshot_id,
        "model_version": snapshot.model_version,
        "state_digest": state_digest,
        "currency": snapshot.currency.code,
        "periods": ",".join(periods),
        "comparison_basis": f"{snapshot.actual_label}_vs_{snapshot.comparison_basis}",
    }
    metadata.append(["Field", "Value"])
    for key in _METADATA_KEYS:
        metadata.append([key, _safe_text(metadata_rows[key])])
    metadata.append(["budget_rows", ""])  # filled after the sheet is written
    metadata.column_dimensions["A"].width = 22
    metadata.column_dimensions["B"].width = 96
    for cell in metadata[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
    metadata.freeze_panes = "A2"

    sheet = workbook.create_sheet(_SHEET_BUDGET)
    sheet.append(list(_HEADERS))
    for cell in sheet[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.freeze_panes = "A2"

    row_count = 0
    for period in periods:
        statement = pnl_lines(snapshot, period)
        variances = {
            (variance.kind, variance.account_code): variance
            for variance in variance_lines(snapshot, period, statement)
        }
        for line in statement.lines:
            variance = variances.get((line.kind, line.account_code))
            row = [
                _safe_text(line.account_code or "OPERATING_RESULT"),
                _safe_text(line.account_name),
                _safe_text(line.account_type),
                period,
                statement.currency,
                None,
                None,
                None,
                None,
                _safe_text(
                    ""
                    if variance is None or variance.favourability is None
                    else variance.favourability.value
                ),
                _safe_text(
                    ""
                    if variance is None or variance.missing_reason is None
                    else variance.missing_reason
                ),
                "",
                "",
                "",
            ]
            sheet.append(row)
            excel_row = sheet.max_row
            _money_cell(
                sheet.cell(excel_row, _COLUMN["Actual"]),
                None if line.actual is None else line.actual.amount,
            )
            _money_cell(
                sheet.cell(excel_row, _COLUMN["Budget (editable)"]),
                None if line.budget is None else line.budget.amount,
                editable=line.kind is LineKind.LEAF,
            )
            _money_cell(
                sheet.cell(excel_row, _COLUMN["Variance"]),
                None if variance is None or variance.variance is None else variance.variance.amount,
            )
            pct_cell = sheet.cell(excel_row, _COLUMN["Variance %"])
            if variance is not None and variance.variance_pct is not None:
                pct_cell.value = variance.variance_pct
                pct_cell.number_format = PERCENT_FORMAT
            else:
                pct_cell.value = _MISSING_TEXT
                pct_cell.alignment = Alignment(horizontal="right")
            _exact_cell(
                sheet.cell(excel_row, _COLUMN["Actual (exact decimal)"]),
                None if line.actual is None else line.actual.amount,
            )
            _exact_cell(
                sheet.cell(excel_row, _COLUMN["Budget (exact decimal)"]),
                None if line.budget is None else line.budget.amount,
            )
            _exact_cell(
                sheet.cell(excel_row, _COLUMN["Variance (exact decimal)"]),
                None if variance is None or variance.variance is None else variance.variance.amount,
            )
            row_count += 1
            if row_count > MAX_ROWS:
                raise BudgetWorkbookError("the workbook exceeds the row limit")

    # Window totals are kernel aggregates, not a spreadsheet sum.
    totals_start = sheet.max_row + 2
    sheet.cell(totals_start, 1, "Window totals (kernel aggregate)").font = Font(bold=True)
    sheet.cell(totals_start + 1, 1, "Metric")
    sheet.cell(totals_start + 1, 2, "Actual")
    sheet.cell(totals_start + 1, 3, "Comparison")
    sheet.cell(totals_start + 1, 4, "Variance")
    for cell in sheet[totals_start + 1][:4]:
        cell.fill = _TOTAL_FILL
        cell.font = Font(bold=True)
    for offset, metric in enumerate(("revenue", "gross_profit", "operating_result"), start=2):
        result = aggregate_metric(snapshot, metric=metric, periods=periods)
        sheet.cell(totals_start + offset, 1, metric)
        for column, value in (
            (2, result.actual),
            (3, result.comparison),
            (4, result.variance),
        ):
            _money_cell(
                sheet.cell(totals_start + offset, column),
                None if value is None else value.amount,
            )

    widths = {
        "A": 22,
        "B": 34,
        "C": 14,
        "D": 10,
        "E": 9,
        "F": 16,
        "G": 18,
        "H": 16,
        "I": 12,
        "J": 15,
        "K": 24,
        "L": 26,
        "M": 26,
        "N": 26,
    }
    for column_letter, width in widths.items():
        sheet.column_dimensions[column_letter].width = width
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(_HEADERS))}{row_count + 1}"
    for row in metadata.iter_rows(min_row=1):
        if row[0].value == "budget_rows":
            cell = cast(Any, metadata.cell(row=row[0].row, column=2))
            cell.value = row_count

    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)
    return {
        "path": str(output),
        "kind": BUDGET_WORKBOOK_KIND,
        "version": BUDGET_WORKBOOK_VERSION,
        "rows": row_count,
        "periods": list(periods),
        "workspace_id": workspace_id,
        "snapshot_id": snapshot_id,
    }


def _check_archive(path: Path) -> None:
    """Apply the ingest size and archive-bomb limits before openpyxl runs."""
    if path.suffix.lower() != ".xlsx":
        raise BudgetWorkbookError("only .xlsx workbooks are accepted; macros are refused")
    if path.stat().st_size > MAX_SOURCE_BYTES:
        raise BudgetWorkbookError("the workbook exceeds the source size limit")
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
    except zipfile.BadZipFile as error:
        raise BudgetWorkbookError(f"the workbook is not a valid XLSX archive: {error}") from error
    if len(members) > MAX_XLSX_MEMBERS:
        raise BudgetWorkbookError("the workbook holds too many archive members")
    total = sum(member.file_size for member in members)
    if total > MAX_XLSX_UNCOMPRESSED_BYTES:
        raise BudgetWorkbookError("the workbook expands beyond the archive size limit")


def _metadata(rows: Iterable[tuple[object, object]]) -> dict[str, str]:
    """Read and validate the metadata sheet."""
    values: dict[str, str] = {}
    for key, value in rows:
        if key is None:
            break
        name = str(key)
        if name in values:
            raise BudgetWorkbookError(f"metadata field {name!r} appears twice")
        values[name] = "" if value is None else str(value)
    for key in _METADATA_KEYS:
        if key not in values:
            raise BudgetWorkbookError(f"the workbook metadata is missing {key!r}")
    if values["kind"] != BUDGET_WORKBOOK_KIND:
        raise BudgetWorkbookError(f"unexpected workbook kind {values['kind']!r}")
    if values["version"] != BUDGET_WORKBOOK_VERSION:
        raise BudgetWorkbookError(
            f"unsupported workbook version {values['version']!r}; "
            f"this build reads {BUDGET_WORKBOOK_VERSION}"
        )
    return values


def _decimal_of_cell(
    cell: Cell | MergedCell, *, label: str, allow_float: bool = False
) -> Decimal | None:
    """Return an exact decimal from one cell, refusing formulas.

    An editable budget cell may contain a number the analyst typed in Excel;
    openpyxl reads it as a binary float, so the *shortest round-tripping*
    decimal (``Decimal(str(value))``) is used and then checked against the
    currency exponent.  A canonical exact-text cell never accepts a float.
    """
    if cell.data_type == "f":
        raise BudgetWorkbookError(f"{label} is a formula; formulas are not accepted")
    value = cell.value
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise BudgetWorkbookError(f"{label} is not a number")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        if not allow_float:
            raise BudgetWorkbookError(
                f"{label} is a binary floating-point number; use the exact decimal column"
            )
        result = Decimal(str(value))
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.startswith(_FORMULA_PREFIX):
            raise BudgetWorkbookError(f"{label} contains a formula-like value")
        try:
            result = Decimal(text)
        except InvalidOperation as error:
            raise BudgetWorkbookError(f"{label} is not a decimal: {value!r}") from error
    else:
        raise BudgetWorkbookError(f"{label} has an unsupported type {type(value).__name__}")
    if not result.is_finite():
        raise BudgetWorkbookError(f"{label} is not finite")
    return result


def read_budget_workbook(
    path: Path,
    *,
    workspace_id: str,
    snapshot_id: str,
    currency: str,
    account_codes: Sequence[str],
    leaf_accounts: Sequence[str],
    derived_accounts: Sequence[str],
    allowed_periods: Sequence[str],
    exponent: int,
) -> BudgetProposal:
    """Validate a workbook and return proposed budget rows.

    Args:
        path: the workbook to read.
        workspace_id: the authorised workspace the workbook must claim.
        snapshot_id: the snapshot the workbook was exported from.
        currency: the workspace currency.
        account_codes: every account code the chart declares.
        leaf_accounts: the only accounts whose budget may be edited.
        allowed_periods: the periods the workbook may carry.
        exponent: the currency exponent, for minor-unit precision checks.

    Raises:
        BudgetWorkbookError: any schema, identity, precision or security rule
        is violated.
    """
    path = Path(path)
    _check_archive(path)
    try:
        workbook = load_workbook(
            io.BytesIO(path.read_bytes()),
            read_only=False,
            data_only=False,
            keep_vba=False,
        )
    except Exception as error:  # openpyxl raises several unrelated classes
        raise BudgetWorkbookError(f"the workbook cannot be opened: {error}") from error
    try:
        if workbook.sheetnames != [_SHEET_METADATA, _SHEET_BUDGET]:
            raise BudgetWorkbookError(
                f"unexpected workbook sheets {workbook.sheetnames!r}; "
                f"expected {[_SHEET_METADATA, _SHEET_BUDGET]!r}"
            )
        metadata = _metadata(
            (row[0], row[1]) if len(row) >= 2 else (row[0] if row else None, None)
            for row in workbook[_SHEET_METADATA].iter_rows(values_only=True)
        )
        if metadata["workspace_id"] != workspace_id:
            raise BudgetWorkbookError(
                "the workbook belongs to another workspace; cross-workspace import is refused"
            )
        if metadata["snapshot_id"] != snapshot_id:
            raise BudgetWorkbookError("the workbook was exported from another snapshot")
        if metadata["currency"] != currency:
            raise BudgetWorkbookError("the workbook currency differs from the workspace currency")
        declared = tuple(part for part in metadata["periods"].split(",") if part)
        if declared != tuple(allowed_periods):
            raise BudgetWorkbookError(
                "the workbook reporting window does not match the authorised window"
            )

        sheet = workbook[_SHEET_BUDGET]
        header = tuple(
            "" if cell.value is None else str(cell.value).strip()
            for cell in next(sheet.iter_rows(min_row=1, max_row=1))
        )
        if header[: len(_HEADERS)] != _HEADERS:
            raise BudgetWorkbookError(
                "the workbook budget sheet header does not match the documented schema"
            )
        known = set(account_codes)
        editable = set(leaf_accounts)
        calculated = set(derived_accounts) | {"OPERATING_RESULT"}
        seen: set[tuple[str, str]] = set()
        rows: list[ProposalRow] = []
        for row_number, row in enumerate(sheet.iter_rows(min_row=2), start=2):
            account = row[_COLUMN["Account code"] - 1]
            code = "" if account.value is None else str(account.value).strip()
            if not code:
                if all(cell.value in (None, "") for cell in row):
                    continue
                raise BudgetWorkbookError(f"row {row_number} has no account code")
            if code.startswith("Window totals"):
                break
            if code in calculated:
                # Derived subtotals are calculated outputs; they are never
                # imported, so a manipulated total row cannot change a value.
                continue
            if code not in known:
                raise BudgetWorkbookError(f"row {row_number} names unknown account {code!r}")
            if code not in editable:
                raise BudgetWorkbookError(
                    f"row {row_number} budgets a derived account {code!r}; only leaf "
                    "accounts are editable"
                )
            period = (
                ""
                if row[_COLUMN["Month"] - 1].value is None
                else str(row[_COLUMN["Month"] - 1].value).strip()
            )
            if period not in allowed_periods:
                raise BudgetWorkbookError(
                    f"row {row_number} carries period {period!r} outside the workbook window"
                )
            row_currency = (
                ""
                if row[_COLUMN["Currency"] - 1].value is None
                else str(row[_COLUMN["Currency"] - 1].value).strip()
            )
            if row_currency != currency:
                raise BudgetWorkbookError(f"row {row_number} carries currency {row_currency!r}")
            if (code, period) in seen:
                raise BudgetWorkbookError(f"duplicate budget row for {code!r} in {period!r}")
            seen.add((code, period))
            exact_budget = row[_COLUMN["Budget (exact decimal)"] - 1]
            editable_budget = row[_COLUMN["Budget (editable)"] - 1]
            if editable_budget.value in (None, "", _MISSING_TEXT) and exact_budget.value in (
                None,
                "",
            ):
                # The source budget has no value for this line; a workbook is
                # not allowed to invent one, so the row is not imported.
                continue
            # The editable budget column is the authoritative input; the
            # exact text column is the machine-readable fallback.
            budget = _decimal_of_cell(
                editable_budget,
                label=f"row {row_number} budget",
                allow_float=True,
            )
            if budget is None:
                budget = _decimal_of_cell(exact_budget, label=f"row {row_number} exact budget")
            if budget is None:
                raise BudgetWorkbookError(f"row {row_number} carries no budget value")
            scaled = budget.scaleb(exponent)
            if scaled != scaled.to_integral_value():
                raise BudgetWorkbookError(
                    f"row {row_number} budget {budget} carries more precision than "
                    f"the currency exponent {exponent}"
                )
            rows.append(
                ProposalRow(
                    account_code=code,
                    account_name="" if row[1].value is None else str(row[1].value),
                    period=period,
                    currency=row_currency,
                    amount_text=canonical_decimal(budget),
                )
            )
            if len(rows) > MAX_ROWS:
                raise BudgetWorkbookError("the workbook exceeds the row limit")
        if not rows:
            raise BudgetWorkbookError("the workbook carries no editable budget row")
        return BudgetProposal(
            workspace_id=workspace_id,
            snapshot_id=snapshot_id,
            currency=currency,
            periods=tuple(allowed_periods),
            rows=tuple(rows),
            workbook_schema=metadata["kind"],
            workbook_version=metadata["version"],
        )
    finally:
        with contextlib.suppress(Exception):
            workbook.close()


_CSV_HEADERS: Final[tuple[str, ...]] = (
    "Account code",
    "Month",
    "Amount (EUR)",
    "Currency",
    "Description",
)


def write_budget_csv(proposal: BudgetProposal, path: Path) -> Path:
    """Write validated proposal rows as the documented monthly budget CSV.

    The CSV is the input to the existing import pipeline; it is not financial
    data until that pipeline validates and commits it as a new budget dataset.
    """
    path = Path(path)
    lines = [",".join(_CSV_HEADERS)]
    for row in proposal.rows:
        description = _safe_text(row.account_name).replace('"', "'").replace(",", " ")
        lines.append(
            f"{row.account_code},{row.period},{row.amount_text},{row.currency},{description}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


_PERIOD_RE: Final[re.Pattern[str]] = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")
