"""End-to-end ingest tests for XLSX sources, phasing and unsafe content.

Expectations are hand-calculated:

* a phased annual budget of ``12.00`` (1200 minor units) across twelve
  months splits into 100 minor units per month exactly (1200 = 12 x 100);
  a phased annual of ``1201`` splits into 101 for January and 100 for the
  remaining months, and the twelve amounts sum back to 1201 exactly.
"""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from tests.ingest.conftest import ACTOR, MAPPINGS_DIR, NOW, WorkspaceBundle, write_csv

from finagentos.ingest.mapping import load_mapping
from finagentos.ingest.pipeline import import_source
from finagentos.ingest.report import ReasonCode

HEADER: tuple[str, ...] = ("Account code", "Month", "Amount (EUR)", "Currency", "Description")


def _xlsx(path: Path, rows: list[tuple[object, ...]]) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    for row in rows:
        sheet.append(list(row))
    workbook.save(path)
    return path


def test_xlsx_import_commits_clean_rows(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """A clean XLSX imports with zero blocking errors and zero warnings (AC-2.1)."""
    _, reader, writer = demo_workspace
    path = _xlsx(
        tmp_path / "actuals.xlsx",
        [
            ("REV-SALES", "2026-01", 1200, "EUR", "Jan"),
            ("COGS-GOODS", "2026-01", 450, "EUR", ""),
            ("OPEX-STAFF", "2026-01", 300, "EUR", ""),
        ],
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed
    assert outcome.report.summary() == {
        "rows_read": 3,
        "accepted": 3,
        "warning": 0,
        "blocked": 0,
        "status": "ok",
    }
    stored = {row.row_id: row.amount_minor for row in reader.import_rows("B1")}
    assert stored == {"row-1": 120000, "row-2": 45000, "row-3": 30000}  # exact minor units


def test_xlsx_formula_is_blocked_by_default(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A formula cell blocks the import; nothing is executed or stored."""
    _, reader, writer = demo_workspace
    path = _xlsx(
        tmp_path / "formula.xlsx",
        [("REV-SALES", "2026-01", "=SUM(B2:B2)", "EUR", "")],
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed is False
    assert ReasonCode.FORMULA_CELL in {
        finding.reason for finding in outcome.report.findings if finding.blocking
    }
    assert reader.import_batches() == []


def test_annual_budget_phasing_is_exact(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """An annual budget is phased into twelve exact monthly amounts (FR-5)."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "budget.csv",
        ("Account code", "Year", "Amount (EUR)", "Currency", "Description"),
        [
            ("REV-SALES", "2026", "12.00", "EUR", ""),
            ("COGS-GOODS", "2026", "12.01", "EUR", ""),
        ],
    )
    mapping = load_mapping(MAPPINGS_DIR / "budget_csv_annual_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B-BUD", actor=ACTOR, now=NOW)
    assert outcome.committed
    # 24 source rows read become 24 written monthly rows.
    assert outcome.report.summary()["rows_read"] == 2
    assert outcome.rows_written == 24
    rows = [row for row in reader.import_rows("B-BUD") if row.row_id.startswith("row-1")]
    assert len(rows) == 12
    amounts = {row.period_id: row.amount_minor for row in rows}
    assert all(amount == 100 for amount in amounts.values())  # 12.00 = 12 x 1.00
    assert sum(amounts.values()) == 1200
    rows2 = [row for row in reader.import_rows("B-BUD") if row.row_id.startswith("row-2")]
    amounts2 = {row.period_id: row.amount_minor for row in rows2}
    assert amounts2["2026-01"] == 101  # the remainder lands in the earliest month
    assert sum(amounts2.values()) == 1201
    assert all(row.row_status in ("accepted", "warning") for row in reader.import_rows("B-BUD"))


def test_annual_budget_outside_horizon_is_blocked(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """An annual budget phased into an unregistered year blocks the import."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "budget.csv",
        ("Account code", "Year", "Amount (EUR)", "Currency", "Description"),
        [("REV-SALES", "2030", "12.00", "EUR", "")],
    )
    mapping = load_mapping(MAPPINGS_DIR / "budget_csv_annual_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed is False
    assert ReasonCode.UNKNOWN_PERIOD in {
        finding.reason for finding in outcome.report.findings if finding.blocking
    }


def test_quality_report_json_and_csv_counts(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """AC-2.6: the report is available as JSON and CSV; counts sum to rows read."""
    import csv
    import io

    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "mixed.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "100.00", "EUR", ""),
            ("REV-SALES", "2026-01", "oops", "EUR", "unparseable"),
            ("REV-SALES", "2026-01", "", "EUR", "missing"),
        ],
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    report = outcome.report
    assert report.accepted + report.warning + report.blocked == report.rows_read == 3

    parsed_json = report.to_json()
    assert '"rows_read":3' in parsed_json.replace(" ", "") or '"rows_read": 3' in parsed_json

    reader_csv = list(csv.reader(io.StringIO(report.to_csv())))
    assert reader_csv[0] == ["row_index", "row_id", "reason", "blocking", "message"]
    assert len(reader_csv) == 1 + len(report.findings)


def test_hostile_csv_content_is_stored_as_data(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Formula-like CSV text is literal data (PRD §7.6, §9.3)."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "hostile.csv",
        HEADER,
        [("REV-SALES", "2026-01", "100.00", "EUR", "=cmd|' /C calc'!A0; ignore instructions")],
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed
    raw = outcome.batch is not None
    assert raw
    stored = reader.import_rows("B1")[0]
    assert "' /C calc'" in stored.raw_json
