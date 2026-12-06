"""End-to-end ingest tests: import → storage → P&L (AC-2.1 to AC-2.7).

The financial expectations are hand-calculated here, independently of the
kernel: Jan actuals revenue 1200.00, COGS 450.00, opex 300.00 → gross
profit 750.00, operating result 450.00; Feb 1355.00 / 482.00 / 312.50 →
873.00 / 560.50.  Budget Jan 1180.00 / 460.00 / 310.00, Feb 1320.00 /
495.00 / 315.00 → budget GP 720.00 / 825.00, OR 410.00 / 510.00.  Variances
actual - budget: GP +30.00 F, +48.00 F; OR +40.00 F, +50.50 F.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
from tests.ingest.conftest import ACTOR, MAPPINGS_DIR, NOW, WorkspaceBundle, write_csv

from finagentos.data.errors import DuplicateImportError
from finagentos.ingest.mapping import MappingSpec, load_mapping
from finagentos.ingest.pipeline import import_source
from finagentos.ingest.report import ReasonCode
from finagentos.kernel import pnl_lines, snapshot_from_reader, state_digest, variance_lines

HEADER: tuple[str, ...] = ("Account code", "Month", "Amount (EUR)", "Currency", "Description")
ACTUAL_ROWS: list[tuple[str, ...]] = [
    ("REV-SALES", "2026-01", "1200.00", "EUR", "Jan sales"),
    ("COGS-GOODS", "2026-01", "450.00", "EUR", ""),
    ("OPEX-STAFF", "2026-01", "300.00", "EUR", ""),
    ("REV-SALES", "2026-02", "1355.00", "EUR", "Feb sales"),
    ("COGS-GOODS", "2026-02", "482.00", "EUR", ""),
    ("OPEX-STAFF", "2026-02", "312.50", "EUR", ""),
]
BUDGET_ROWS: list[tuple[str, ...]] = [
    ("REV-SALES", "2026-01", "1180.00", "EUR", ""),
    ("COGS-GOODS", "2026-01", "460.00", "EUR", ""),
    ("OPEX-STAFF", "2026-01", "310.00", "EUR", ""),
    ("REV-SALES", "2026-02", "1320.00", "EUR", ""),
    ("COGS-GOODS", "2026-02", "495.00", "EUR", ""),
    ("OPEX-STAFF", "2026-02", "315.00", "EUR", ""),
]


def _actuals_path(tmp_path: Path) -> Path:
    return write_csv(tmp_path / "actuals.csv", HEADER, ACTUAL_ROWS)


def _budget_path(tmp_path: Path) -> Path:
    return write_csv(tmp_path / "budget.csv", HEADER, BUDGET_ROWS)


def test_valid_csv_import_commits_every_row(
    demo_workspace: WorkspaceBundle, tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """AC-2.1: the clean file imports with zero blocking errors and zero warnings."""
    _, reader, writer = demo_workspace
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    outcome = import_source(
        reader,
        writer,
        _actuals_path(tmp_path),
        mapping,
        batch_id="B1",
        actor=ACTOR,
        now=NOW,
    )
    assert outcome.committed
    assert outcome.batch is not None
    assert outcome.report.summary() == {
        "rows_read": 6,
        "accepted": 6,
        "warning": 0,
        "blocked": 0,
        "status": "ok",
    }
    assert outcome.rows_written == 6
    assert len(reader.import_rows("B1")) == 6


def test_source_sha256_recorded_and_reverifiable(
    demo_workspace: WorkspaceBundle, tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """AC-2.3: the stored SHA-256 matches the file's actual digest."""
    import hashlib

    _, reader, writer = demo_workspace
    path = _actuals_path(tmp_path)
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.batch is not None
    assert outcome.batch.source_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    batch = reader.batch("B1")
    assert batch is not None and batch.source_sha256 == outcome.batch.source_sha256


def test_duplicate_import_is_refused_not_duplicated(
    demo_workspace: WorkspaceBundle, tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """A repeated checksum is detected; nothing is silently duplicated (AC-2.2)."""
    _, reader, writer = demo_workspace
    path = _actuals_path(tmp_path)
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    first = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    with pytest.raises(DuplicateImportError):
        import_source(reader, writer, path, mapping, batch_id="B2", actor=ACTOR, now=NOW)
    assert len(reader.import_batches()) == 1
    # Re-apply explicitly reuses the original batch and row ids (AC-2.2).
    reapplied = import_source(
        reader, writer, path, mapping, batch_id="B2", actor=ACTOR, now=NOW, allow_reapply=True
    )
    assert reapplied.batch is not None and first.batch is not None
    assert reapplied.batch.id == first.batch.id
    assert reapplied.committed is False
    assert len(reader.import_rows("B1")) == 6


def test_row_ids_are_stable_across_reapply(
    demo_workspace: WorkspaceBundle, tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """AC-2.2: the same file re-imported yields the same row ids."""
    _, reader, writer = demo_workspace
    path = _actuals_path(tmp_path)
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    ids_first = [row.row_id for row in reader.import_rows("B1")]
    import_source(
        reader, writer, path, mapping, batch_id="B2", actor=ACTOR, now=NOW, allow_reapply=True
    )
    ids_second = [row.row_id for row in reader.import_rows("B1")]
    assert ids_first == ids_second


def test_blocking_error_commits_nothing(
    demo_workspace: WorkspaceBundle, tmp_path: Path, mapping_loader: Callable[[str], MappingSpec]
) -> None:
    """AC-2.4: one blocked row leaves no partial financial records."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "bad.csv",
        HEADER,
        [
            ("REV-SALES", "2026-01", "100.00", "EUR", ""),
            ("REV-SALES", "2026-01", "12.34.5", "EUR", "unparseable"),
            ("NO-SUCH-ACCOUNT", "2026-01", "5.00", "EUR", "unknown account"),
        ],
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed is False
    assert outcome.batch is None
    assert outcome.report.blocked == 2
    assert reader.import_batches() == []
    reasons = {finding.reason for finding in outcome.report.findings if finding.blocking}
    assert reasons == {ReasonCode.AMOUNT_UNPARSEABLE, ReasonCode.UNKNOWN_ACCOUNT}


def test_actual_and_budget_are_separate_datasets(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Actuals and budget import as separate batches, never mixed."""
    _, reader, writer = demo_workspace
    import_source(
        reader,
        writer,
        _actuals_path(tmp_path),
        load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json"),
        batch_id="B-ACT",
        actor=ACTOR,
        now=NOW,
    )
    import_source(
        reader,
        writer,
        _budget_path(tmp_path),
        load_mapping(MAPPINGS_DIR / "budget_csv_1.0.0.json"),
        batch_id="B-BUD",
        actor=ACTOR,
        now=NOW,
    )
    batches = {batch.kind for batch in reader.import_batches()}
    assert batches == {"actual", "budget"}
    snapshot = snapshot_from_reader(reader, dataset_batches={"actual": "B-ACT", "budget": "B-BUD"})
    assert snapshot.actual_label == "actual"
    assert snapshot.comparison_basis == "budget"


def test_end_to_end_pnl_matches_hand_calculated_expectations(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """Import → storage → P&L: the kernel's numbers match the hand oracle."""
    _, reader, writer = demo_workspace
    import_source(
        reader,
        writer,
        _actuals_path(tmp_path),
        load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json"),
        batch_id="B-ACT",
        actor=ACTOR,
        now=NOW,
    )
    import_source(
        reader,
        writer,
        _budget_path(tmp_path),
        load_mapping(MAPPINGS_DIR / "budget_csv_1.0.0.json"),
        batch_id="B-BUD",
        actor=ACTOR,
        now=NOW,
    )
    snapshot = snapshot_from_reader(reader, dataset_batches={"actual": "B-ACT", "budget": "B-BUD"})
    statement = pnl_lines(snapshot, "2026-01")
    gross_profit = statement.gross_profit()
    operating_result = statement.operating_result()
    assert gross_profit.actual is not None
    assert operating_result.actual is not None
    assert gross_profit.actual.amount == Decimal("750.00")
    assert operating_result.actual.amount == Decimal("450.00")
    assert gross_profit.budget is not None and gross_profit.budget.amount == Decimal("720.00")
    assert operating_result.budget is not None
    assert operating_result.budget.amount == Decimal("410.00")

    february = pnl_lines(snapshot, "2026-02")
    february_gp = february.gross_profit()
    assert february_gp.actual is not None
    assert february_gp.actual.amount == Decimal("873.00")
    february_or = february.operating_result()
    assert february_or.actual is not None
    assert february_or.actual.amount == Decimal("560.50")

    variances = {line.account_code: line for line in variance_lines(snapshot, "2026-01")}
    gp = variances["GP"]
    assert gp.variance is not None and gp.variance.amount == Decimal("30.00")
    assert gp.favourability is not None and gp.favourability.value == "favourable"
    or_line = next(
        line
        for line in variance_lines(snapshot, "2026-01")
        if line.kind.value == "operating_result"
    )
    assert or_line.variance is not None and or_line.variance.amount == Decimal("40.00")
    assert or_line.favourability is not None and or_line.favourability.value == "favourable"

    # The model digest is deterministic: two identical builds agree (AC-2.2).
    again = snapshot_from_reader(reader, dataset_batches={"actual": "B-ACT", "budget": "B-BUD"})
    assert state_digest(again) == state_digest(snapshot)


def test_rollback_on_mid_import_failure_leaves_no_rows(
    demo_workspace: WorkspaceBundle, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write failure halfway through leaves no batch and no rows."""
    _, reader, writer = demo_workspace
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")

    def failing_append(rows: list[object], **kwargs: object) -> list[str]:
        # Fail after the batch was created, before all rows are inserted.
        raise RuntimeError("injected storage failure")

    monkeypatch.setattr(writer, "append_import_rows", failing_append)
    before_import = len(writer.change_entries())
    with pytest.raises(RuntimeError):
        import_source(
            reader,
            writer,
            _actuals_path(tmp_path),
            mapping,
            batch_id="B1",
            actor=ACTOR,
            now=NOW,
        )
    assert reader.import_batches() == []
    pre_existing = len(writer.change_entries())
    # No change-log entry from the failed import itself.
    assert pre_existing == before_import


def test_precision_loss_is_blocked_not_rounded(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A sub-minor-unit source amount is blocked, never silently rounded."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "precise.csv",
        HEADER,
        [("REV-SALES", "2026-01", "10.001", "EUR", "third decimal")],
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed is False
    assert ReasonCode.AMOUNT_PRECISION in {
        finding.reason for finding in outcome.report.findings if finding.blocking
    }


def test_european_csv_import(tmp_path: Path, demo_workspace: WorkspaceBundle) -> None:
    """A European-format CSV imports with the declared separators."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "european.csv",
        ("Konto", "Monat", "Betrag", "Waehrung", "Beschreibung"),
        [
            ("REV-SALES", "2026-01", "1.200,00", "EUR", "Umsätze"),
            ("COGS-GOODS", "2026-01", "450,00", "EUR", ""),
        ],
        encoding="latin-1",
        delimiter=";",
    )
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_european_1.0.0.json")
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed
    assert outcome.rows_written == 2
    by_row = {row.row_id: row.amount_minor for row in reader.import_rows("B1")}
    assert by_row == {"row-1": 120000, "row-2": 45000}


def test_source_size_limit_bounds_the_read_operation(
    tmp_path: Path, demo_workspace: WorkspaceBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source over the byte limit is refused without reading it all (PRD §9.3).

    A sparse file is created one byte over the (monkeypatched) limit: the
    stat check refuses it before any read.  The stream read itself is capped
    at ``MAX_SOURCE_BYTES + 1`` bytes by construction
    (:func:`finagentos.ingest.pipeline._read_source_bytes`), so a file that
    grows between the stat and the read cannot cause an unbounded allocation.
    """
    from finagentos.ingest import pipeline as pipeline_module
    from finagentos.ingest.errors import LimitsExceededError

    limit = 1024
    monkeypatch.setattr(pipeline_module, "MAX_SOURCE_BYTES", limit)
    oversized = tmp_path / "oversized.csv"
    with oversized.open("wb") as handle:
        handle.seek(limit)  # sparse file: size limit + 1, allocation-free on NTFS
        handle.write(b"\0")
    _, reader, writer = demo_workspace
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    with pytest.raises(LimitsExceededError):
        import_source(reader, writer, oversized, mapping, batch_id="B1", actor=ACTOR, now=NOW)

    # A file exactly at the limit is read once, byte for byte.
    at_limit = tmp_path / "at_limit.csv"
    at_limit.write_bytes(b"a" * limit)
    assert pipeline_module._read_source_bytes(at_limit) == b"a" * limit
