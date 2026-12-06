"""Performance checks for the import pipeline (NFR-8).

NFR-8 requires the import of a 100 000-row CSV without exhausting memory.
This suite generates a synthetic 100 000-row file, imports it end to end
and reports the measured wall time and peak allocated memory.  The timings
are informational: the hard gate is *no OOM and a bounded import*, not a
specific speed, which varies between machines.
"""

from __future__ import annotations

import time
import tracemalloc
from pathlib import Path

from tests.ingest.conftest import ACTOR, MAPPINGS_DIR, NOW, WorkspaceBundle

from finagentos.ingest.mapping import load_mapping
from finagentos.ingest.pipeline import import_source

ROWS: int = 100_000


def _big_csv(path: Path) -> Path:
    """Generate a synthetic 100 000-row CSV (deterministic content)."""
    lines = ["Account code,Month,Amount (EUR),Currency,Description"]
    for index in range(ROWS):
        month = 1 + index % 12
        account = ("REV-SALES", "COGS-GOODS", "OPEX-STAFF")[index % 3]
        lines.append(f"{account},2026-{month:02d},{(index % 900) + 1}.25,EUR,row {index}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_import_100k_rows_without_oom(demo_workspace: WorkspaceBundle, tmp_path: Path) -> None:
    """NFR-8: a 100 000-row CSV imports completely and without OOM."""
    _, reader, writer = demo_workspace
    mapping = load_mapping(MAPPINGS_DIR / "actuals_csv_1.0.0.json")
    path = _big_csv(tmp_path / "big.csv")

    tracemalloc.start()
    start = time.perf_counter()
    outcome = import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    elapsed = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert outcome.committed
    assert outcome.rows_written == ROWS
    batch = reader.batch("B1")
    assert batch is not None and batch.row_count == ROWS
    # Informational measurements, printed for the completion report:
    print(f"100k-row CSV import: {elapsed:.2f}s wall time, {peak / (1024 * 1024):.1f} MiB peak")
    assert elapsed < 120.0, f"import took {elapsed:.2f}s"
