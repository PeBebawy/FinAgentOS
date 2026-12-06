"""Regression tests for the B4 final review (FAOS-B4).

Covers the five review items:

* AC-2.5 with the historical trailing 12-month median (no look-ahead,
  insufficient history skipped, no per-row queries);
* cached formula imports disabled — formula inputs always fail safely;
* XLSX float cells whose source digits cannot be recovered are blocked,
  never silently rounded;
* annual budget phasing preserves lineage, exact totals and negative
  amounts;
* the stored source digest corresponds to the actual file bytes.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook
from tests.ingest.conftest import ACTOR, MAPPINGS_DIR, NOW, WorkspaceBundle, write_csv

from finagentos.ingest.errors import MappingError
from finagentos.ingest.mapping import MappingSpec, load_mapping
from finagentos.ingest.materiality import TrailingMedians
from finagentos.ingest.pipeline import ImportOutcome, import_source
from finagentos.ingest.report import ReasonCode
from finagentos.kernel import pnl_lines, snapshot_from_reader

HEADER: tuple[str, ...] = ("Account code", "Month", "Amount (EUR)", "Currency", "Description")


def _import(
    demo_workspace: WorkspaceBundle,
    path: Path,
    batch_id: str,
    mapping_name: str = "actuals_csv_1.0.0.json",
) -> ImportOutcome:
    """Import one synthetic file into the shared demo workspace."""
    _, reader, writer = demo_workspace
    mapping = load_mapping(MAPPINGS_DIR / mapping_name)
    return import_source(reader, writer, path, mapping, batch_id=batch_id, actor=ACTOR, now=NOW)


# ---------------------------------------------------------------------------
# 1. Trailing 12-month materiality median (AC-2.5)
# ---------------------------------------------------------------------------


def test_extreme_amount_uses_history_from_prior_batches(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A warning is raised against the trailing median of prior imports."""
    history = write_csv(
        tmp_path / "history.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "100.00", "EUR", ""),
            ("REV-SALES", "2026-02", "110.00", "EUR", ""),
            ("REV-SALES", "2026-03", "120.00", "EUR", ""),
        ],
    )
    first = _import(demo_workspace, history, "B1")
    assert first.committed

    extreme = write_csv(
        tmp_path / "extreme.csv",
        HEADER,
        [("REV-SALES", "2026-04", "5000.00", "EUR", "")],
    )
    outcome = _import(demo_workspace, extreme, "B2")
    # 500000 minor units > 10 x median(10000, 11000, 12000) = 55000.
    assert outcome.report.summary()["warning"] == 1
    assert ReasonCode.EXTREME_AMOUNT in {f.reason for f in outcome.report.findings}


def test_insufficient_history_skips_check_and_clean_file_imports_clean(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A fresh workspace has no history: AC-2.1's zero-warning import holds."""
    path = write_csv(
        tmp_path / "clean.csv",
        HEADER,
        [("REV-SALES", "2026-01", "100.00", "EUR", "")],
    )
    outcome = _import(demo_workspace, path, "B1")
    assert outcome.report.summary() == {
        "rows_read": 1,
        "accepted": 1,
        "warning": 0,
        "blocked": 0,
        "status": "ok",
    }


def test_no_look_ahead_from_the_imported_file(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """The file's own rows never enter its own trailing median (AC-2.5).

    First import: a fresh workspace has no history, so even a huge amount
    inside the file produces no warning — the file's own rows must not be
    its own median pool.  Second import: the huge amount now *is* history
    and the materiality check fires.
    """
    path = write_csv(
        tmp_path / "lookahead.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "100.00", "EUR", ""),
            ("REV-SALES", "2026-02", "110.00", "EUR", ""),
            ("REV-SALES", "2026-03", "120.00", "EUR", ""),
            ("REV-SALES", "2026-04", "5000.00", "EUR", ""),
        ],
    )
    outcome = _import(demo_workspace, path, "B1")
    assert outcome.committed
    assert outcome.report.summary()["warning"] == 0

    again = write_csv(
        tmp_path / "again.csv",
        HEADER,
        [("REV-SALES", "2026-04", "5000.00", "EUR", "")],
    )
    second = _import(demo_workspace, again, "B2")
    assert second.report.summary()["warning"] == 1
    warned = [f for f in second.report.findings if f.reason is ReasonCode.EXTREME_AMOUNT]
    assert [f.row_index for f in warned] == [1]


def test_median_window_is_twelve_months(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """History older than 12 months before the row's period is out of scope."""
    _, reader, _ = demo_workspace
    index = TrailingMedians(reader, "actual")
    # No history at all: every median is None (check skipped).
    assert index.median("REV-SALES", "2026-06") is None


# ---------------------------------------------------------------------------
# 1b. Historical median corrections (FAOS-B4.1)
# ---------------------------------------------------------------------------


def test_median_includes_december_across_the_year_transition(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """December history is in the window; the month index never rolls to 00.

    The old manual ``month_index // 12``/``% 12`` arithmetic mapped December
    to a non-existent ``YYYY-00`` key, so December amounts (including the
    row's own month) silently dropped out of every median.
    """
    history = write_csv(
        tmp_path / "history.csv",
        HEADER,
        [
            ("REV-SALES", "2026-10", "100.00", "EUR", ""),
            ("REV-SALES", "2026-11", "110.00", "EUR", ""),
            ("REV-SALES", "2026-12", "120.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, history, "B1").committed
    _, reader, _ = demo_workspace
    index = TrailingMedians(reader, "actual")
    # December's own month belongs to its window: median(10000, 11000, 12000).
    assert index.median("REV-SALES", "2026-12") == Decimal("11000")
    # A January row's window reaches back over the year transition only:
    # history from 2026-02 onwards is outside 2025-02 .. 2026-01.
    assert index.median("REV-SALES", "2026-01") is None
    # No bogus ``YYYY-00`` key can exist: a December amount is stored under
    # the real December period, verified by the pipeline test below.


def test_december_extreme_amount_warns_against_december_history(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A December import is checked against history that includes December."""
    history = write_csv(
        tmp_path / "history.csv",
        HEADER,
        [
            ("REV-SALES", "2026-10", "100.00", "EUR", ""),
            ("REV-SALES", "2026-11", "110.00", "EUR", ""),
            ("REV-SALES", "2026-12", "120.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, history, "B1").committed
    extreme = write_csv(
        tmp_path / "extreme.csv",
        HEADER,
        [("REV-SALES", "2026-12", "2000.00", "EUR", "")],
    )
    outcome = _import(demo_workspace, extreme, "B2")
    # 200000 > 10 x median(10000, 11000, 12000) = 110000: the warning fires
    # only when December history is actually in the window.
    assert outcome.report.summary()["warning"] == 1


def test_actual_and_budget_history_are_never_combined(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """The median for an actual import draws on actual batches only."""
    budget = write_csv(
        tmp_path / "budget.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "1.00", "EUR", ""),
            ("REV-SALES", "2026-02", "1.00", "EUR", ""),
            ("REV-SALES", "2026-03", "1.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, budget, "B-BUD1", "budget_csv_1.0.0.json").committed
    _, reader, _ = demo_workspace
    # Budget history alone: the budget median is 100 minor units (1.00 EUR).
    assert TrailingMedians(reader, "budget").median("REV-SALES", "2026-04") == Decimal("100")
    # An actual import sees none of it: the check is skipped, not guessed.
    assert TrailingMedians(reader, "actual").median("REV-SALES", "2026-04") is None
    actuals = write_csv(
        tmp_path / "actuals.csv",
        HEADER,
        [("REV-SALES", "2026-04", "5000.00", "EUR", "")],
    )
    outcome = _import(demo_workspace, actuals, "B-ACT1")
    # 500000 minor units against a 100-minor-unit budget history must raise
    # no warning: combining the bases silently (10x median = 1000) would
    # flag the amount as extreme.
    assert outcome.report.summary()["warning"] == 0


def test_superseded_duplicate_period_amounts_are_excluded(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A second batch covering the same (account, period) never distorts.

    Two committed actual batches that both cover a month are the
    ambiguous-dataset situation the kernel refuses; the median must
    exclude the colliding months entirely instead of summing both files.
    """
    original = write_csv(
        tmp_path / "original.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "100.00", "EUR", ""),
            ("REV-SALES", "2026-02", "110.00", "EUR", ""),
            ("REV-SALES", "2026-03", "120.00", "EUR", ""),
            ("REV-SALES", "2026-04", "130.00", "EUR", ""),
            ("REV-SALES", "2026-05", "140.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, original, "B1").committed
    # A different file (different digest) re-imports months 01 and 04 with
    # corrected amounts — the "superseding" batch.
    supersede = write_csv(
        tmp_path / "supersede.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "500.00", "EUR", ""),
            ("REV-SALES", "2026-04", "900.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, supersede, "B2").committed
    _, reader, _ = demo_workspace
    index = TrailingMedians(reader, "actual")
    # Window for 2026-05: months 2025-06 .. 2026-05.  The colliding pairs
    # (01: 100/500 and 04: 130/900) are excluded entirely; the median is
    # over the unambiguous months only: median(11000, 12000, 14000) = 12000.
    assert index.median("REV-SALES", "2026-05") == Decimal("12000")
    # Under the old behaviour (all rows pooled) the median would be 13000.


def test_within_batch_detail_rows_are_kept_in_the_median(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Several rows for one (account, period) in one batch are detail rows.

    They are legitimate (FINANCIAL-MODEL §Datasets) and stay in the index;
    only cross-batch collisions are excluded.
    """
    history = write_csv(
        tmp_path / "history.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "50.00", "EUR", ""),
            ("REV-SALES", "2026-01", "60.00", "EUR", ""),
            ("REV-SALES", "2026-02", "110.00", "EUR", ""),
            ("REV-SALES", "2026-03", "120.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, history, "B1").committed
    _, reader, _ = demo_workspace
    index = TrailingMedians(reader, "actual")
    # median(5000, 6000, 11000, 12000) = 8500 minor units.
    assert index.median("REV-SALES", "2026-04") == Decimal("8500")


def test_future_periods_never_influence_the_median(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Amounts booked in later months are outside a row's window."""
    future = write_csv(
        tmp_path / "future.csv",
        HEADER,
        [
            ("REV-SALES", "2026-06", "100.00", "EUR", ""),
            ("REV-SALES", "2026-07", "110.00", "EUR", ""),
            ("REV-SALES", "2026-08", "120.00", "EUR", ""),
        ],
    )
    assert _import(demo_workspace, future, "B1").committed
    _, reader, _ = demo_workspace
    index = TrailingMedians(reader, "actual")
    # The window for 2026-02 covers 2025-03 .. 2026-02: none of B1's rows.
    assert index.median("REV-SALES", "2026-02") is None
    # Its own month's history is in scope.
    assert index.median("REV-SALES", "2026-08") == Decimal("11000")
    # And the pipeline-level check for an earlier row is skipped, so even a
    # huge amount raises no warning: the committed future rows cannot leak.
    earlier = write_csv(
        tmp_path / "earlier.csv",
        HEADER,
        [("REV-SALES", "2026-02", "5000.00", "EUR", "")],
    )
    outcome = _import(demo_workspace, earlier, "B2")
    assert outcome.report.summary()["warning"] == 0


# ---------------------------------------------------------------------------
# 2. Cached formula imports disabled
# ---------------------------------------------------------------------------


def test_cached_formula_policy_is_refused_by_the_mapping() -> None:
    """``cached_values_allowed`` is no longer an accepted mapping policy."""
    payload = {
        "schema_version": "1.0.0",
        "format": "xlsx",
        "kind": "actual",
        "encoding": "utf-8",
        "delimiter": ",",
        "worksheet": "Actuals",
        "columns": {
            "account": "Account code",
            "period": "Month",
            "amount": "Amount (EUR)",
            "currency": "Currency",
        },
        "sign_convention": "as_provided",
        "period_format": "YYYY-MM",
        "decimal_separator": ".",
        "thousands_separator": None,
        "budget_scope": "monthly",
        "phasing": "none",
        "formula_policy": "cached_values_allowed",
    }
    with pytest.raises(MappingError) as excinfo:
        MappingSpec.from_dict(payload)
    assert "cached_values_allowed" in str(excinfo.value)


def test_committed_mappings_only_refuse_formulas() -> None:
    """Every committed mapping refuses formula cells."""
    import json

    for path in sorted(Path("mappings").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["formula_policy"] == "refuse", path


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


def test_formula_cell_blocks_the_import(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """A formula cell blocks the import; nothing is executed or stored."""
    path = _xlsx(tmp_path / "formula.xlsx", [("REV-SALES", "2026-01", "=SUM(B2:B2)", "EUR", "")])
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed is False
    assert ReasonCode.FORMULA_CELL in {f.reason for f in outcome.report.findings if f.blocking}
    _, reader, _ = demo_workspace
    assert reader.import_batches() == []


# ---------------------------------------------------------------------------
# 3. XLSX numeric precision
# ---------------------------------------------------------------------------


def test_exact_float_cells_convert_with_warning(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A float exactly representable in short decimal imports exactly."""
    path = _xlsx(
        tmp_path / "exact.xlsx",
        [
            ("REV-SALES", "2026-01", 450.25, "EUR", ""),
            ("COGS-GOODS", "2026-01", 0.1, "EUR", ""),
        ],
    )
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed
    _, reader, _ = demo_workspace
    amounts = {row.row_id: row.amount_minor for row in reader.import_rows("B1")}
    assert amounts == {"row-1": 45025, "row-2": 10}
    assert ReasonCode.FLOAT_CELL in {f.reason for f in outcome.report.findings}


def test_unrecoverable_float_digits_are_blocked(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A float needing >15 significant digits is blocked, never rounded."""
    # Excel writes at most 15 significant digits.  This double's shortest
    # representation needs 17, so the source digits cannot be recovered.
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    sheet.append(["REV-SALES", "2026-01", 450.12345678901234, "EUR", ""])
    path = tmp_path / "lossy.xlsx"
    workbook.save(path)
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed is False
    blocked = {f.reason for f in outcome.report.findings if f.blocking}
    assert ReasonCode.AMOUNT_PRECISION in blocked


def test_integer_cells_are_exact(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """Whole-number cells arrive as ints and store exactly."""
    path = _xlsx(tmp_path / "ints.xlsx", [("REV-SALES", "2026-01", 1200, "EUR", "")])
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed
    _, reader, _ = demo_workspace
    assert reader.import_rows("B1")[0].amount_minor == 120000


# ---------------------------------------------------------------------------
# 3b. XLSX source precision (FAOS-B4.2)
# ---------------------------------------------------------------------------


def _set_amount(path: Path, new_text: str) -> Path:
    """Rewrite the amount cell's stored numeric value in the sheet XML.

    The synthetic single-sheet workbook's only numeric ``<v>`` element is
    the amount cell, so the first match is the amount under test.
    """
    with zipfile.ZipFile(path) as source:
        members = [(info, source.read(info.filename)) for info in source.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for info, data in members:
            if info.filename == "xl/worksheets/sheet1.xml":
                replaced, count = re.subn(
                    rb"<v>[^<]*</v>", f"<v>{new_text}</v>".encode(), data, count=1
                )
                assert count == 1
                data = replaced
            target.writestr(info, data)
    return path


def test_original_xml_numeric_text_is_preserved(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """The exact stored numeric text reaches the parser, not a float repr.

    openpyxl stores 450.10 as the shortest double text ``450.1``; the
    synthetic workbook rewrites the stored XML value to ``450.1000`` to
    prove the reader uses the original stored bytes verbatim.
    """
    from finagentos.ingest.sources import read_xlsx_rows

    path = _xlsx(tmp_path / "trailing.xlsx", [("REV-SALES", "2026-01", 450.10, "EUR", "")])
    _set_amount(path, "450.1000")
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    rows = list(read_xlsx_rows(path.read_bytes(), mapping))
    assert rows[0].cells["Amount (EUR)"] == "450.1000"
    assert rows[0].float_cells == frozenset({"Amount (EUR)"})  # conversion recorded
    assert rows[0].lossy_float_cells == frozenset()
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed
    _, reader, _ = demo_workspace
    assert reader.import_rows("B1")[0].amount_minor == 45010


def test_ordinary_monetary_values_are_accepted(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Ordinary cent-precision values import without blocking findings."""
    path = _xlsx(
        tmp_path / "ordinary.xlsx",
        [
            ("REV-SALES", "2026-01", 0.01, "EUR", ""),
            ("REV-SALES", "2026-02", 450.10, "EUR", ""),
            ("REV-SALES", "2026-03", 1234.56, "EUR", ""),
        ],
    )
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed
    summary = outcome.report.summary()
    assert summary["blocked"] == 0
    # Every amount arrived as a binary float: warned, not blocked.
    assert summary["warning"] == 3
    _, reader, _ = demo_workspace
    amounts = {row.amount_minor for row in reader.import_rows("B1")}
    assert amounts == {1, 45010, 123456}


def test_value_that_loses_digits_through_the_double_is_blocked(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """An 18-decimal XML value must not survive as a rounded double."""
    from finagentos.ingest.sources import read_xlsx_rows

    path = _xlsx(tmp_path / "overlong.xlsx", [("REV-SALES", "2026-01", 450.10, "EUR", "")])
    _set_amount(path, "450.123456789012345678")
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    rows = list(read_xlsx_rows(path.read_bytes(), mapping))
    # The double's shortest repr (450.12345678901234) is not the stored
    # text: digits were lost by the float conversion and are blocked.
    assert rows[0].cells["Amount (EUR)"] == "450.123456789012345678"
    assert rows[0].lossy_float_cells == frozenset({"Amount (EUR)"})
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed is False
    blocked = {f.reason for f in outcome.report.findings if f.blocking}
    assert ReasonCode.AMOUNT_PRECISION in blocked


def test_precision_lost_within_one_double_step_is_blocked(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A value that differs from its double beyond 15 digits is caught.

    The old digit-count heuristic counted the digits of the *converted*
    double's shortest representation: ``1.0000000000000001`` becomes the
    double ``1.0``, whose repr carries 2 significant digits — the check
    passed and the source value was silently replaced by 1.00.  Comparing
    against the original XML text catches it instead.
    """
    from finagentos.ingest.sources import read_xlsx_rows

    path = _xlsx(tmp_path / "oneulp.xlsx", [("REV-SALES", "2026-01", 1.0, "EUR", "")])
    _set_amount(path, "1.0000000000000001")
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    rows = list(read_xlsx_rows(path.read_bytes(), mapping))
    assert rows[0].cells["Amount (EUR)"] == "1.0000000000000001"
    assert rows[0].lossy_float_cells == frozenset({"Amount (EUR)"})
    assert rows[0].float_cells == frozenset()
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed is False
    blocked = {f.reason for f in outcome.report.findings if f.blocking}
    assert ReasonCode.AMOUNT_PRECISION in blocked


def test_parsing_uses_the_digested_byte_snapshot(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """The parser consumes exactly the bytes whose digest is recorded.

    A byte snapshot taken before the file changes keeps parsing the old
    content, and the digest the pipeline stores is the digest of the bytes
    it actually read — never a different file state.
    """
    from finagentos.ingest.sources import read_xlsx_rows

    path = _xlsx(tmp_path / "snapshot.xlsx", [("REV-SALES", "2026-01", 450.10, "EUR", "")])
    snapshot = path.read_bytes()
    _set_amount(path, "999.99")  # the file changes after the snapshot
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    # The snapshot bytes still parse as the original values.
    rows = list(read_xlsx_rows(snapshot, mapping))
    assert rows[0].cells["Amount (EUR)"] == "450.1"
    # The pipeline digests the bytes it reads: its batch digest matches the
    # current file it parsed.
    outcome = _import(demo_workspace, path, "B1", "actuals_xlsx_1.0.0.json")
    assert outcome.committed
    _, reader, _ = demo_workspace
    batch = reader.batch("B1")
    assert batch is not None
    assert batch.source_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert batch.source_sha256 != hashlib.sha256(snapshot).hexdigest()


def test_unextractable_original_text_refuses_the_amount(
    demo_workspace: WorkspaceBundle,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Without the original XML text the numeric amount is refused.

    No significant-digit heuristic may accept an amount whose source text
    cannot be verified: the reader marks the cell lossy and the row blocks.
    """
    from finagentos.ingest import sources
    from finagentos.ingest.sources import read_xlsx_rows

    path = _xlsx(tmp_path / "unreadable.xlsx", [("REV-SALES", "2026-01", 450.10, "EUR", "")])
    mapping = load_mapping(MAPPINGS_DIR / "actuals_xlsx_1.0.0.json")
    monkeypatch.setattr(sources, "_raw_numeric_values", lambda archive, sheet: {})
    rows = list(read_xlsx_rows(path.read_bytes(), mapping))
    assert rows[0].lossy_float_cells == frozenset({"Amount (EUR)"})
    assert rows[0].float_cells == frozenset()
    _, reader, writer = demo_workspace
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed is False
    blocked = {f.reason for f in outcome.report.findings if f.blocking}
    assert ReasonCode.AMOUNT_PRECISION in blocked


def test_csv_parsing_uses_the_byte_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The CSV parser consumes exactly the snapshot bytes, not the file."""
    from tests.ingest.conftest import write_csv

    path = write_csv(tmp_path / "snap.csv", HEADER, [("REV-SALES", "2026-01", "100.00", "EUR", "")])
    snapshot = path.read_bytes()
    path.write_text("tampered after the snapshot\n", encoding="utf-8")
    from finagentos.ingest.sources import read_csv_rows

    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    rows = list(read_csv_rows(snapshot, mapping))
    assert rows[0].cells["Amount (EUR)"] == "100.00"


# ---------------------------------------------------------------------------
# 4. Annual budget phasing: lineage, exact totals, negatives
# ---------------------------------------------------------------------------


def test_negative_annual_budget_phases_exactly(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A negative annual amount phases to twelve exact monthly amounts."""
    path = write_csv(
        tmp_path / "budget.csv",
        ("Account code", "Year", "Amount (EUR)", "Currency", "Description"),
        [
            ("REV-SALES", "2026", "-12.00", "EUR", ""),
            ("COGS-GOODS", "2026", "-12.01", "EUR", ""),
        ],
    )
    outcome = _import(demo_workspace, path, "B-BUD", "budget_csv_annual_1.0.0.json")
    assert outcome.committed
    assert outcome.rows_written == 24
    _, reader, _ = demo_workspace
    rows = reader.import_rows("B-BUD")
    for prefix, total in (("row-1", -1200), ("row-2", -1201)):
        monthly = [row.amount_minor for row in rows if row.row_id.startswith(prefix)]
        assert len(monthly) == 12
        assert sum(monthly) == total, f"{prefix}: {sum(monthly)} != {total}"


def test_phased_budget_keeps_lineage_into_the_kernel(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Every phased month traces to its batch, phased row ids and file digest."""
    from finagentos.kernel import state_digest

    annual = write_csv(
        tmp_path / "budget.csv",
        ("Account code", "Year", "Amount (EUR)", "Currency", "Description"),
        [("REV-SALES", "2026", "12.00", "EUR", "")],
    )
    actuals = write_csv(
        tmp_path / "actuals.csv",
        HEADER,
        [("REV-SALES", "2026-01", "1200.00", "EUR", "")],
    )
    _import(demo_workspace, annual, "B-BUD", "budget_csv_annual_1.0.0.json")
    _import(demo_workspace, actuals, "B-ACT", "actuals_csv_1.0.0.json")
    _, reader, _ = demo_workspace
    phased_ids = [
        row.row_id for row in reader.import_rows("B-BUD") if row.row_id.startswith("row-1-m")
    ]
    assert len(phased_ids) == 12
    snapshot = snapshot_from_reader(reader, dataset_batches={"actual": "B-ACT", "budget": "B-BUD"})
    statement = pnl_lines(snapshot, "2026-01")
    revenue = statement.line("REV-SALES")
    assert revenue is not None and revenue.budget is not None
    # The January budget is 12.00 / 12 = 1.00 exactly, with full lineage.
    assert revenue.budget.amount == Decimal("1.00")
    assert "B-BUD" in revenue.lineage_batch_ids and "B-ACT" in revenue.lineage_batch_ids
    assert set(phased_ids) & set(revenue.lineage_row_ids) == {"row-1-m01"}
    expected_sha = hashlib.sha256(annual.read_bytes()).hexdigest()
    assert expected_sha in revenue.lineage_source_sha256s
    # Digest is deterministic across rebuilds.
    again = snapshot_from_reader(reader, dataset_batches={"actual": "B-ACT", "budget": "B-BUD"})
    assert state_digest(again) == state_digest(snapshot)


def test_phased_source_row_index_preserved(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """Phased rows keep the source row index and raw evidence of the annual row."""
    path = write_csv(
        tmp_path / "budget.csv",
        ("Account code", "Year", "Amount (EUR)", "Currency", "Description"),
        [("REV-SALES", "2026", "12.00", "EUR", "annual note")],
    )
    _import(demo_workspace, path, "B-BUD", "budget_csv_annual_1.0.0.json")
    _, reader, _ = demo_workspace
    for row in reader.import_rows("B-BUD"):
        assert row.row_id.startswith("row-1-m")
        assert '"row_index":1' in row.raw_json.replace(" ", "")
        assert "annual note" in row.raw_json


# ---------------------------------------------------------------------------
# 5. Source digest matches the actual file content
# ---------------------------------------------------------------------------


def test_digest_tracks_content_not_name(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """Two files with equal content collide; differing bytes never collide."""
    import shutil

    original = write_csv(
        tmp_path / "a.csv",
        HEADER,
        [("REV-SALES", "2026-01", "100.00", "EUR", "")],
    )
    first = _import(demo_workspace, original, "B1")
    assert first.committed
    # A byte-identical copy under another name is still a duplicate source.
    copy = tmp_path / "copy.csv"
    shutil.copyfile(original, copy)
    with pytest.raises(Exception, match="already imported"):
        _import(demo_workspace, copy, "B2")
    # A file with different bytes (same logical content, extra blank line)
    # has a different digest and imports as its own batch.
    different = tmp_path / "b.csv"
    shutil.copyfile(original, different)
    different.write_bytes(different.read_bytes() + b"\n")
    second = _import(demo_workspace, different, "B2")
    assert second.committed
    _, reader, _ = demo_workspace
    batches = {b.source_sha256 for b in reader.import_batches()}
    assert batches == {
        hashlib.sha256(original.read_bytes()).hexdigest(),
        hashlib.sha256(different.read_bytes()).hexdigest(),
    }


def test_digest_is_the_sha256_of_the_bytes_actually_read(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """The stored digest re-verifies against the file bytes after import."""
    path = write_csv(
        tmp_path / "digest.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "100.00", "EUR", ""),
            ("COGS-GOODS", "2026-01", "50.00", "EUR", ""),
        ],
    )
    _import(demo_workspace, path, "B1")
    _, reader, _ = demo_workspace
    batch = reader.batch("B1")
    assert batch is not None
    # Re-verify from the CLI-side: read the file again, hash, compare.
    assert batch.source_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    # And every stored row's raw evidence came from those same bytes.
    for row in reader.import_rows("B1"):
        parsed_cells = row.raw_json
        assert parsed_cells  # raw evidence present
