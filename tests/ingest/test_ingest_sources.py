"""Unit tests for the CSV and XLSX source readers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from openpyxl import Workbook

from finagentos.ingest.errors import LimitsExceededError, SourceFileError, UnsafeWorkbookError
from finagentos.ingest.mapping import MappingSpec
from finagentos.ingest.sources import read_csv_rows, read_xlsx_rows

HEADER: tuple[str, ...] = ("Account code", "Month", "Amount (EUR)", "Currency", "Description")
ROWS: list[tuple[str, ...]] = [
    ("REV-SALES", "2026-01", "1200.00", "EUR", "Jan sales"),
    ("COGS-GOODS", "2026-01", "450.00", "EUR", ""),
]


def test_csv_reads_rows_with_explicit_mapping(
    tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """A UTF-8 comma CSV yields one SourceRow per data row, index-stable."""
    from tests.ingest.conftest import write_csv

    path = write_csv(tmp_path / "a.csv", HEADER, ROWS)
    mapping = mapping_loader("actuals_csv_1.0.0.json")
    rows = list(read_csv_rows(path.read_bytes(), mapping))
    assert [row.row_index for row in rows] == [1, 2]
    assert rows[0].cells["Account code"] == "REV-SALES"
    assert rows[0].cells["Amount (EUR)"] == "1200.00"
    assert rows[0].worksheet is None
    assert rows[1].cells["Description"] == ""


def test_csv_strips_utf8_bom(tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]) -> None:
    """A leading byte-order mark is file framing, not data."""
    from tests.ingest.conftest import write_csv

    path = write_csv(tmp_path / "b.csv", HEADER, ROWS)
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    mapping = mapping_loader("actuals_csv_1.0.0.json")
    rows = list(read_csv_rows(path.read_bytes(), mapping))
    assert rows[0].cells["Account code"] == "REV-SALES"


def test_csv_semicolon_and_latin1(
    tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """A European CSV with declared encoding and delimiter reads cleanly."""
    from tests.ingest.conftest import write_csv

    path = write_csv(
        tmp_path / "e.csv",
        ("Konto", "Monat", "Betrag", "Waehrung", "Beschreibung"),
        [("REV-SALES", "2026-01", "1.234,50", "EUR", "Umsätze")],
        encoding="latin-1",
        delimiter=";",
    )
    mapping = mapping_loader("actuals_csv_european_1.0.0.json")
    rows = list(read_csv_rows(path.read_bytes(), mapping))
    assert rows[0].cells["Betrag"] == "1.234,50"
    assert rows[0].cells["Beschreibung"] == "Umsätze"


def test_csv_missing_mapped_column_is_refused(
    tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """A header that lacks a mapped column is refused with its name."""
    from tests.ingest.conftest import write_csv

    path = write_csv(
        tmp_path / "c.csv",
        ("Account code", "Month", "Currency", "Description"),
        [("REV-SALES", "2026-01", "EUR", "")],
    )
    mapping = mapping_loader("actuals_csv_1.0.0.json")
    with pytest.raises(SourceFileError) as excinfo:
        list(read_csv_rows(path.read_bytes(), mapping))
    assert "Amount (EUR)" in str(excinfo.value)


def test_csv_row_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The declared row limit is enforced before any row is parsed."""
    from tests.ingest.conftest import write_csv

    from finagentos.ingest import sources

    monkeypatch.setattr(sources, "MAX_ROWS", 1)
    path = write_csv(
        tmp_path / "d.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "1", "EUR", ""),
            ("REV-SALES", "2026-02", "1", "EUR", ""),
        ],
    )
    from tests.ingest.conftest import MAPPINGS_DIR

    from finagentos.ingest.mapping import load_mapping

    spec = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    with pytest.raises(LimitsExceededError):
        list(read_csv_rows(path.read_bytes(), spec))


def test_xlsx_happy_path(tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]) -> None:
    """A clean XLSX yields one SourceRow per data row."""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    for account, month, amount, currency, description in [
        ("REV-SALES", "2026-01", 120000, "EUR", "Jan"),  # int cell: exact
        ("COGS-GOODS", "2026-01", 450.25, "EUR", ""),
    ]:
        sheet.append([account, month, amount, currency, description])
    path = tmp_path / "actuals.xlsx"
    workbook.save(path)
    mapping = mapping_loader("actuals_xlsx_1.0.0.json")
    rows = list(read_xlsx_rows(path.read_bytes(), mapping))
    assert [row.row_index for row in rows] == [1, 2]
    assert rows[0].cells["Amount (EUR)"] == "120000"
    assert rows[0].float_cells == frozenset()
    assert rows[1].float_cells == frozenset({"Amount (EUR)"})


def test_xlsx_formula_cell_is_detected(tmp_path: Path) -> None:
    """A formula cell is detected as a formula, never evaluated."""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    sheet.append(["REV-SALES", "2026-01", "=SUM(B2:B2)", "EUR", ""])
    path = tmp_path / "formula.xlsx"
    workbook.save(path)
    from tests.ingest.conftest import MAPPINGS_DIR

    from finagentos.ingest.mapping import load_mapping

    spec = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    rows = list(read_xlsx_rows(path.read_bytes(), spec))
    assert rows[0].formula_cells == frozenset({"Amount (EUR)"})
    # The formula string is carried as literal text, never computed.
    assert rows[0].cells["Amount (EUR)"] == "=SUM(B2:B2)"


def test_xlsx_missing_worksheet_is_refused(tmp_path: Path) -> None:
    """A workbook without the mapped worksheet is refused."""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Not Actuals"
    sheet.append(HEADER)
    path = tmp_path / "wrong.xlsx"
    workbook.save(path)
    from tests.ingest.conftest import MAPPINGS_DIR

    from finagentos.ingest.mapping import load_mapping

    spec = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    with pytest.raises(SourceFileError):
        list(read_xlsx_rows(path.read_bytes(), spec))


def test_xlsx_with_macros_is_refused_whole(tmp_path: Path) -> None:
    """A workbook carrying VBA macros is refused before any row is read."""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    path = tmp_path / "macro.xlsx"
    workbook.save(path)
    # Forge the macro entry into the archive: the reader must refuse the file.
    import zipfile

    forged = tmp_path / "forged.xlsx"
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(forged, "w") as target:
        for name in source.namelist():
            target.writestr(name, source.read(name))
        target.writestr("xl/vbaProject.bin", b"fake vba")
    from tests.ingest.conftest import MAPPINGS_DIR

    from finagentos.ingest.mapping import load_mapping

    spec = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    with pytest.raises(UnsafeWorkbookError):
        list(read_xlsx_rows(forged.read_bytes(), spec))


def test_xlsx_with_external_links_is_refused(tmp_path: Path) -> None:
    """A workbook with external links is refused whole."""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    sheet.cell(row=2, column=1).hyperlink = "http://example.invalid/data"
    path = tmp_path / "links.xlsx"
    workbook.save(path)
    from tests.ingest.conftest import MAPPINGS_DIR

    from finagentos.ingest.mapping import load_mapping

    spec = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    with pytest.raises(UnsafeWorkbookError):
        list(read_xlsx_rows(path.read_bytes(), spec))


def test_non_xlsx_file_is_refused(tmp_path: Path) -> None:
    """A file that is not a zip archive is refused as a source error."""
    path = tmp_path / "not.xlsx"
    path.write_bytes(b"definitely not a zip archive")
    from tests.ingest.conftest import MAPPINGS_DIR

    from finagentos.ingest.mapping import load_mapping

    spec = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    with pytest.raises(SourceFileError):
        list(read_xlsx_rows(path.read_bytes(), spec))


def test_source_files_are_never_modified(
    tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """Reading a source file leaves its bytes untouched (PRD §7.6)."""
    from tests.ingest.conftest import write_csv

    path = write_csv(tmp_path / "keep.csv", HEADER, ROWS)
    before = path.read_bytes()
    mapping = mapping_loader("actuals_csv_1.0.0.json")
    list(read_csv_rows(path.read_bytes(), mapping))
    assert path.read_bytes() == before
