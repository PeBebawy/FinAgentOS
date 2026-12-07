"""Source readers for CSV and XLSX files.

Both readers are **read-only** over a source file that may live outside the
workspace (PRD §7.6): the file is opened, never written, and closed again.

Safety rules (PRD §9.3):

* the file size and the row count are bounded *before* parsing
  (:mod:`finagentos.ingest.limits`);
* an XLSX archive is inspected before openpyxl opens it: workbooks that
  carry macros are refused whole, and the total *uncompressed* archive size
  is bounded so a decompression bomb cannot exhaust memory;
* formulas are never executed.  A formula cell is a blocking condition —
  no owner approval exists for cached formula values;
* every cell value is untrusted data: it is carried through verbatim and
  never interpreted as an instruction.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import posixpath
import zipfile
from collections.abc import Iterator, Sequence
from decimal import Decimal, InvalidOperation
from typing import Final, cast
from xml.etree import ElementTree as ElementTree

from finagentos.ingest.errors import (
    LimitsExceededError,
    SourceFileError,
    UnsafeWorkbookError,
)
from finagentos.ingest.limits import (
    MAX_ROWS,
    MAX_SOURCE_BYTES,
    MAX_XLSX_MEMBERS,
    MAX_XLSX_UNCOMPRESSED_BYTES,
)
from finagentos.ingest.mapping import MappingSpec

__all__ = ["SourceRow", "read_csv_rows", "read_xlsx_rows"]

_MACROS_ENTRY: Final[str] = "xl/vbaProject.bin"

#: The SpreadsheetML namespace of the worksheet parts inside an XLSX archive.
_SHEETML_NS: Final[str] = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

#: The Office relationship namespace used by ``workbook.xml.rels``.
_REL_NS: Final[str] = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

_EXTERNAL_LINKS_PREFIX: Final[str] = "xl/externalLinks/"


@dataclasses.dataclass(frozen=True, slots=True)
class SourceRow:
    """One raw source row: its position, its cells and its evidence.

    Args:
        row_index: 1-based data-row position in the source (header excluded),
            stable for an unchanged file.
        worksheet: the worksheet the row came from (XLSX); ``None`` for CSV.
        cells: every cell of the row, keyed by header name, as raw text.
        float_cells: the header names whose values are a numeric cell whose
            *original* worksheet-XML text was recovered and is numerically
            equal to the parsed value.  The conversion is recorded as a
            warning.
        lossy_float_cells: the header names whose float cells could not be
            verified against their original XML text — either the original
            text was not extractable, or it differs from the double.  The
            validator blocks the row rather than importing a silently
            rounded amount.
        formula_cells: the header names whose cells hold a formula string.
            Never evaluated; the validator blocks them.
    """

    row_index: int
    worksheet: str | None
    cells: dict[str, str]
    float_cells: frozenset[str] = frozenset()
    lossy_float_cells: frozenset[str] = frozenset()
    formula_cells: frozenset[str] = frozenset()


def read_csv_rows(data: bytes, mapping: MappingSpec) -> Iterator[SourceRow]:
    """Yield the data rows of a CSV snapshot under an explicit mapping.

    ``data`` is the immutable byte snapshot the pipeline digested, so the
    parsed text and the recorded SHA-256 always describe the same content.
    The encoding and the delimiter come from the mapping.  A leading UTF-8
    byte-order mark is transparently stripped when the mapping declares
    ``utf-8`` (it is file framing, not data) and recorded as evidence.

    Raises:
        LimitsExceededError: the snapshot exceeds the declared size or row limit.
        SourceFileError: the snapshot cannot be decoded, or its header
            does not carry the mapped columns.
    """
    if mapping.format_name != "csv":
        raise SourceFileError(f"mapping format {mapping.format_name!r} is not csv")
    if len(data) > MAX_SOURCE_BYTES:
        raise LimitsExceededError(
            f"source snapshot is {len(data)} bytes; the limit is {MAX_SOURCE_BYTES}"
        )
    encoding = "utf-8-sig" if mapping.encoding == "utf-8" else mapping.encoding
    required = [
        mapping.columns.account,
        mapping.columns.period,
        mapping.columns.amount,
        mapping.columns.currency,
        *(header for _, header in mapping.dimensions),
    ]
    mapped = [name for name in _mapped_headers(mapping) if name is not None]
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as error:
        raise SourceFileError(
            f"source snapshot does not decode as {mapping.encoding}: {error}"
        ) from error
    handle = io.StringIO(text, newline="")
    reader = csv.reader(handle, delimiter=mapping.delimiter)
    fieldnames = next(reader, None)
    if fieldnames is None:
        raise SourceFileError("source snapshot holds no header row")
    _check_header(fieldnames, required)
    available = {name.strip() for name in fieldnames}
    extract = [name for name in mapped if name in available]
    # Same per-row semantics as csv.DictReader: header-name lookups (last
    # duplicate header wins), extra trailing fields ignored, missing fields
    # read as ``None``, blank rows (``[]``) skipped without consuming a
    # row index, a row of one empty field kept.
    positions: dict[str, int] = {}
    for position, name in enumerate(fieldnames):
        positions[name] = position
    indices = [(name, positions[name]) for name in extract]
    row_index = 0
    for record in reader:
        if record == []:
            continue
        row_index += 1
        if row_index > MAX_ROWS:
            raise LimitsExceededError(f"source snapshot exceeds the {MAX_ROWS}-row limit")
        cells: dict[str, str | None] = {
            name: (record[position] if position < len(record) else None)
            for name, position in indices
        }
        yield SourceRow(row_index=row_index, worksheet=None, cells=cast("dict[str, str]", cells))


def read_xlsx_rows(data: bytes, mapping: MappingSpec) -> Iterator[SourceRow]:
    """Yield the data rows of an XLSX worksheet snapshot under a mapping.

    ``data`` is the immutable byte snapshot the pipeline digested, so the
    archive security checks, the worksheet XML and openpyxl all parse the
    exact same content, and the recorded SHA-256 always describes it.

    The workbook is opened read-only with ``data_only=False`` so formulas
    stay formulas: nothing is evaluated here.  A formula cell in a mapped
    column is a blocking row condition (reported by the validator): no
    owner approval exists for cached formula values, so formula-based
    financial inputs always fail safely.

    Every numeric cell is additionally read from the worksheet XML's
    *original* numeric text (``<v>`` element).  When that text is available
    it is used verbatim, so the source value is preserved exactly —
    trailing decimals such as ``450.10`` survive — and a value the binary
    double cannot hold is detected by comparing against the original text.
    When the original text **cannot** be reliably extracted, the affected
    monetary input is **refused**: the reader falls back to no heuristic,
    so no unverified numeric amount is ever accepted.

    Raises:
        LimitsExceededError: the snapshot or its expanded archive exceeds
            the declared limits.
        UnsafeWorkbookError: the workbook carries macros or external links.
        SourceFileError: the worksheet or the mapped header is missing.
    """
    if mapping.format_name != "xlsx":
        raise SourceFileError(f"mapping format {mapping.format_name!r} is not xlsx")
    if mapping.worksheet is None:  # enforced by the mapping loader; defence in depth
        raise SourceFileError("an xlsx mapping must declare its worksheet")
    if len(data) > MAX_SOURCE_BYTES:
        raise LimitsExceededError(
            f"source snapshot is {len(data)} bytes; the limit is {MAX_SOURCE_BYTES}"
        )
    archive = _checked_xlsx_archive(data)
    raw_numeric = _raw_numeric_values(archive, mapping.worksheet)
    from openpyxl import load_workbook  # imported here: third-party, ingest-only

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    except (OSError, zipfile.BadZipFile) as error:
        raise SourceFileError(f"cannot read workbook: {error}") from error
    if getattr(workbook, "_external_links", None):
        workbook.close()
        raise UnsafeWorkbookError("workbook carries external links; refusing the import")
    try:
        if mapping.worksheet not in workbook.sheetnames:
            raise SourceFileError(f"workbook holds no worksheet {mapping.worksheet!r}")
        sheet = workbook[mapping.worksheet]
        rows = sheet.iter_rows()
        try:
            header_cells = next(rows)
        except StopIteration:
            raise SourceFileError(f"worksheet {mapping.worksheet!r} holds no header row") from None
        headers: dict[str, str] = {}
        for cell in header_cells:
            headers[cell.column_letter] = "" if cell.value is None else str(cell.value).strip()
        required = [
            mapping.columns.account,
            mapping.columns.period,
            mapping.columns.amount,
            mapping.columns.currency,
            *(header for _, header in mapping.dimensions),
        ]
        mapped = [name for name in _mapped_headers(mapping) if name is not None]
        _check_header(list(headers.values()), required)
        for index, record in enumerate(rows, start=1):
            if index > MAX_ROWS:
                raise LimitsExceededError(
                    f"worksheet {mapping.worksheet!r} exceeds the {MAX_ROWS}-row limit"
                )
            cells: dict[str, str] = {}
            float_cells: set[str] = set()
            lossy_cells: set[str] = set()
            formula_cells: set[str] = set()
            for cell in record:
                name = headers.get(cell.column_letter)
                if name is None or name not in mapped:
                    continue
                value = cell.value
                if value is None:
                    cells[name] = ""
                    continue
                if isinstance(value, str) and value.startswith("="):
                    formula_cells.add(name)
                    cells[name] = value
                    continue
                if isinstance(value, float):
                    cells[name] = _float_cell_text(
                        value,
                        raw_numeric.get(cell.row, {}).get(cell.column_letter),
                        float_cells,
                        lossy_cells,
                        name,
                    )
                elif isinstance(value, int) and not isinstance(value, bool):
                    cells[name] = str(value)
                else:
                    cells[name] = str(value)
            yield SourceRow(
                row_index=index,
                worksheet=mapping.worksheet,
                cells=cells,
                float_cells=frozenset(float_cells),
                lossy_float_cells=frozenset(lossy_cells),
                formula_cells=frozenset(formula_cells),
            )
    finally:
        workbook.close()


def _mapped_headers(mapping: MappingSpec) -> list[str]:
    """Return every mapped header name: the required roles first, then optionals."""
    columns = mapping.columns
    return [
        name
        for name in (
            columns.account,
            columns.period,
            columns.amount,
            columns.currency,
            columns.row_id,
            columns.description,
            *(header for _, header in mapping.dimensions),
        )
        if name is not None
    ]


def _check_header(found: Sequence[str], required: list[str]) -> None:
    """Refuse the snapshot unless every mapped column exists in the header."""
    available = {name.strip(): name for name in found}
    missing = [name for name in required if name not in available]
    if missing:
        raise SourceFileError(f"source misses the mapped column(s) {', '.join(missing)}")


def _float_cell_text(
    value: float,
    raw_text: str | None,
    float_cells: set[str],
    lossy_cells: set[str],
    name: str,
) -> str:
    """Return a numeric cell as text, recording binary-float conversions.

    The *original* numeric text from the worksheet XML is required: it is
    returned verbatim, so the source value is preserved exactly, including
    trailing decimals such as ``450.10``.  The cell is lossy when the text
    the file stores is **not numerically equal** to the shortest
    representation of the parsed double — i.e. the binary-float conversion
    changed the value — or when it is not a finite number.  Digit counting
    after the float conversion is never used as a proof of source precision.

    Without the original text the monetary input cannot be verified, so the
    cell is marked lossy and the row is blocked: no heuristic accepts an
    unverified amount.
    """
    if raw_text is None:
        # No reliable original text: the amount cannot be verified, so it
        # is refused rather than guessed from a converted double.
        lossy_cells.add(name)
        return repr(value)
    try:
        exact = Decimal(raw_text.strip())
    except InvalidOperation:
        lossy_cells.add(name)
        return raw_text.strip()
    if not exact.is_finite() or exact != Decimal(repr(value)):
        # The binary double does not represent the stored source value; the
        # lost digits cannot be recovered from the double, so the row is
        # blocked rather than silently rounded.
        lossy_cells.add(name)
    else:
        float_cells.add(name)
    return raw_text.strip()


def _raw_numeric_values(archive: zipfile.ZipFile, sheet_name: str) -> dict[int, dict[str, str]]:
    """Map row number -> column letter -> the original numeric cell text.

    The worksheet XML inside the (already limit-checked) archive is read
    for the ``<v>`` text of every numeric cell.  Unresolvable or malformed
    XML degrades to an empty map, in which case every numeric cell is
    unverifiable and will be refused: no heuristic ever accepts an amount
    whose source text is unknown.
    """
    sheet_target = _sheet_member(archive, sheet_name)
    if sheet_target is None:
        return {}
    try:
        sheet_xml = archive.read(sheet_target)
    except (KeyError, OSError, zipfile.BadZipFile):
        return {}
    row_tag = f"{_SHEETML_NS}row"
    cell_tag = f"{_SHEETML_NS}c"
    value_tag = f"{_SHEETML_NS}v"
    raw: dict[int, dict[str, str]] = {}
    try:
        for _, element in ElementTree.iterparse(io.BytesIO(sheet_xml), events=("end",)):
            if element.tag != row_tag:
                continue
            row_text = element.get("r")
            if row_text is None:
                continue
            try:
                row_number = int(row_text)
            except ValueError:
                continue
            cells: dict[str, str] = {}
            for cell in element:
                if cell.tag != cell_tag:
                    continue
                if cell.get("t") not in (None, "n"):
                    continue  # shared string, inline string, bool, error, formula string
                value = cell.find(value_tag)
                text = value.text if value is not None else None
                if not text:
                    continue
                reference = cell.get("r") or ""
                letters = "".join(char for char in reference if char.isalpha()).upper()
                if letters:
                    cells[letters] = text.strip()
            raw[row_number] = cells
            element.clear()
    except ElementTree.ParseError:
        return {}
    return raw


def _sheet_member(archive: zipfile.ZipFile, sheet_name: str) -> str | None:
    """Return the archive member path of a named worksheet, or ``None``.

    Resolves the sheet through ``xl/workbook.xml`` and its relationships.
    A target that escapes the ``xl/`` directory is refused by returning
    ``None`` — the reader then falls back to openpyxl's own resolution,
    which applies the same archive limits already enforced.
    """
    try:
        workbook_xml = archive.read("xl/workbook.xml")
        relationships_xml = archive.read("xl/_rels/workbook.xml.rels")
    except KeyError:
        return None
    try:
        root = ElementTree.fromstring(workbook_xml)
        relationship_id: str | None = None
        for sheet in root.iter(f"{_SHEETML_NS}sheet"):
            if (sheet.get("name") or "").strip() == sheet_name:
                relationship_id = sheet.get(f"{_REL_NS}id")
                break
        if relationship_id is None:
            return None
        for relationship in ElementTree.fromstring(relationships_xml):
            if relationship.get("Id") != relationship_id:
                continue
            if relationship.get("TargetMode") == "External":
                return None
            target = relationship.get("Target") or ""
            if target.startswith("/"):
                # Package-absolute target: resolved from the archive root.
                resolved = posixpath.normpath(target.lstrip("/"))
            else:
                resolved = posixpath.normpath(posixpath.join("xl", target))
            if resolved.startswith("..") or ":" in resolved:
                return None
            return resolved
    except ElementTree.ParseError:
        return None
    return None


def _checked_xlsx_archive(data: bytes) -> zipfile.ZipFile:
    """Inspect the XLSX archive snapshot and return it opened for reading.

    The archive security checks run over exactly the bytes the pipeline
    digested, so no other content can be inspected or parsed.

    Raises:
        UnsafeWorkbookError: the archive carries VBA macros.
        LimitsExceededError: the archive exceeds the member or expanded-size
            limits (zip-bomb protection).
        SourceFileError: the snapshot is not a readable zip archive.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        for entry in archive.namelist():
            normalised = entry.replace("\\", "/")
            if normalised == _MACROS_ENTRY:
                raise UnsafeWorkbookError("workbook carries VBA macros; refusing the import")
            if normalised.startswith(_EXTERNAL_LINKS_PREFIX):
                raise UnsafeWorkbookError("workbook carries external links; refusing the import")
            if normalised.endswith(".rels") and b'TargetMode="External"' in archive.read(entry):
                raise UnsafeWorkbookError("workbook carries external links; refusing the import")
        members = len(archive.namelist())
        if members > MAX_XLSX_MEMBERS:
            raise LimitsExceededError(
                f"workbook holds {members} archive members; the limit is {MAX_XLSX_MEMBERS}"
            )
        total = sum(info.file_size for info in archive.infolist())
        if total > MAX_XLSX_UNCOMPRESSED_BYTES:
            raise LimitsExceededError(
                f"workbook expands to {total} bytes; the limit is {MAX_XLSX_UNCOMPRESSED_BYTES}"
            )
        return archive
    except zipfile.BadZipFile as error:
        raise SourceFileError(f"source is not a readable xlsx archive: {error}") from error
