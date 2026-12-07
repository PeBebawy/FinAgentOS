"""Dimension ingestion tests: CSV, XLSX and end-to-end source evidence.

The financial expectations are hand-calculated: actual revenue 1000.00 vs
budget 900.00 gives a +100.00 variance, and actual COGS 400.00 vs budget
380.00 gives a +20.00 cost variance.  Dimensions are evidence only; they
must never change either amount.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook
from tests.ingest.conftest import ACTOR, NOW, WorkspaceBundle, write_csv

from finagentos.data.reader import WorkspaceReader
from finagentos.ingest.errors import SourceFileError
from finagentos.ingest.mapping import MappingSpec
from finagentos.ingest.pipeline import import_source
from finagentos.kernel import contributions, drill_through, snapshot_from_reader

DIMENSIONS = {
    "cost_centre": "Cost centre",
    "vendor": "Vendor",
    "department": "Dept",
    "project": "Project",
    "region": "Region",
}

HEADER: tuple[str, ...] = (
    "Account code",
    "Month",
    "Amount (EUR)",
    "Currency",
    "Description",
    "Cost centre",
    "Vendor",
    "Dept",
    "Project",
    "Region",
)


def _mapping(
    *, format_name: str = "csv", dimensions: dict[str, str] | None = DIMENSIONS
) -> MappingSpec:
    payload: dict[str, object] = {
        "schema_version": "1.0.0",
        "format": format_name,
        "kind": "actual",
        "encoding": "utf-8",
        "delimiter": ",",
        "worksheet": None if format_name == "csv" else "Actuals",
        "columns": {
            "account": "Account code",
            "period": "Month",
            "amount": "Amount (EUR)",
            "currency": "Currency",
            "row_id": None,
            "description": "Description",
        },
        "sign_convention": "as_provided",
        "period_format": "YYYY-MM",
        "decimal_separator": ".",
        "thousands_separator": None,
        "budget_scope": "monthly",
        "phasing": "none",
        "formula_policy": "refuse",
    }
    if dimensions is not None:
        payload["dimensions"] = dimensions
    return MappingSpec.from_dict(payload)


def _stored_dimensions(reader: WorkspaceReader, batch_id: str) -> dict[str, dict[str, str]]:
    rows = reader.import_rows(batch_id)
    return {row.row_id: json.loads(row.dimension_json) for row in rows}


def test_csv_maps_named_dimensions_and_omits_missing_values(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """CSV dimensions keep text identifiers, leading zeros and gaps."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "actuals.csv",
        HEADER,
        [
            (
                "REV-SALES",
                "2026-01",
                "1000.00",
                "EUR",
                "Jan sales",
                "CC-001",
                "00042",
                "Sales",
                "P-9",
                "north",
            ),
            ("COGS-GOODS", "2026-01", "400.00", "EUR", "", "", "V-7", "", "", ""),
        ],
    )
    outcome = import_source(reader, writer, path, _mapping(), batch_id="B1", actor=ACTOR, now=NOW)
    assert outcome.committed
    dimensions = _stored_dimensions(reader, "B1")
    assert dimensions["row-1"] == {
        "cost_centre": "CC-001",
        "department": "Sales",
        "description": "Jan sales",
        "project": "P-9",
        "region": "north",
        "vendor": "00042",
    }
    # Empty cells are missing dimensions, never empty strings.
    assert dimensions["row-2"] == {"vendor": "V-7"}
    stored = {row.row_id: json.loads(row.raw_json) for row in reader.import_rows("B1")}
    assert stored["row-1"]["cells"]["Vendor"] == "00042"


def test_a_declared_dimension_column_must_exist_in_the_source(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """A mapping that names an absent dimension column is refused whole."""
    _, reader, writer = demo_workspace
    path = write_csv(
        tmp_path / "actuals.csv",
        ("Account code", "Month", "Amount (EUR)", "Currency", "Description"),
        [("REV-SALES", "2026-01", "1000.00", "EUR", "Jan")],
    )
    mapping = _mapping(dimensions={"cost_centre": "Cost centre"})
    with pytest.raises(SourceFileError, match="misses the mapped column"):
        import_source(reader, writer, path, mapping, batch_id="B1", actor=ACTOR, now=NOW)
    assert reader.import_batches() == []


def test_xlsx_maps_dimensions_and_preserves_text_identifiers(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """XLSX dimension columns deliver their text identifiers unchanged."""
    _, reader, writer = demo_workspace
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Actuals"
    sheet.append(HEADER)
    sheet.append(["REV-SALES", "2026-01", 1000, "EUR", "Jan", "CC-002", "00008", "Ops", "P-1", ""])
    sheet.append(["COGS-GOODS", "2026-01", 400, "EUR", "", "", "", "", "", ""])
    path = tmp_path / "actuals.xlsx"
    workbook.save(path)

    outcome = import_source(
        reader,
        writer,
        path,
        _mapping(format_name="xlsx"),
        batch_id="B1",
        actor=ACTOR,
        now=NOW,
    )
    assert outcome.committed
    dimensions = _stored_dimensions(reader, "B1")
    assert dimensions["row-1"] == {
        "cost_centre": "CC-002",
        "department": "Ops",
        "description": "Jan",
        "project": "P-1",
        "vendor": "00008",
    }
    assert dimensions["row-2"] == {}


def test_imported_dimensions_reach_contribution_drill_through(
    demo_workspace: WorkspaceBundle, tmp_path: Path
) -> None:
    """AC-5.2: imported dimensions survive storage into source-row evidence."""
    _, reader, writer = demo_workspace
    actuals = write_csv(
        tmp_path / "actuals.csv",
        HEADER,
        [
            (
                "REV-SALES",
                "2026-01",
                "1000.00",
                "EUR",
                "Jan sales",
                "CC-100",
                "00042",
                "Sales",
                "P-9",
                "",
            ),
            ("COGS-GOODS", "2026-01", "400.00", "EUR", "", "CC-200", "", "Ops", "", ""),
        ],
    )
    budget = write_csv(
        tmp_path / "budget.csv",
        HEADER,
        [
            (
                "REV-SALES",
                "2026-01",
                "900.00",
                "EUR",
                "Jan plan",
                "CC-900",
                "V-1",
                "",
                "",
                "south",
            ),
            ("COGS-GOODS", "2026-01", "380.00", "EUR", "", "", "", "", "", ""),
        ],
    )
    actual_mapping = _mapping()
    budget_payload = actual_mapping.to_dict()
    budget_payload["kind"] = "budget"
    budget_mapping = MappingSpec.from_dict(budget_payload)

    import_source(reader, writer, actuals, actual_mapping, batch_id="B-ACT", actor=ACTOR, now=NOW)
    import_source(reader, writer, budget, budget_mapping, batch_id="B-BUD", actor=ACTOR, now=NOW)

    snapshot = snapshot_from_reader(reader, dataset_batches={"actual": "B-ACT", "budget": "B-BUD"})
    ranking = contributions(snapshot, "2026-01", "REV-SALES")
    row = drill_through(ranking, "2026-01:contribution:REV-SALES:REV-SALES")

    assert row.actual is not None and row.actual.amount == Decimal("1000.00")
    assert row.budget is not None and row.budget.amount == Decimal("900.00")
    assert row.variance is not None and row.variance.amount == Decimal("100.00")
    assert [(e.dataset_label, e.dimension_map) for e in row.evidence] == [
        (
            "actual",
            {
                "cost_centre": "CC-100",
                "department": "Sales",
                "description": "Jan sales",
                "project": "P-9",
                "vendor": "00042",
            },
        ),
        (
            "budget",
            {
                "cost_centre": "CC-900",
                "description": "Jan plan",
                "region": "south",
                "vendor": "V-1",
            },
        ),
    ]
    # Lineage is intact: each evidence row names its batch and source hash.
    batches = {batch.id: batch for batch in reader.import_batches()}
    assert [e.batch_id for e in row.evidence] == ["B-ACT", "B-BUD"]
    assert [e.source_sha256 for e in row.evidence] == [
        batches["B-ACT"].source_sha256,
        batches["B-BUD"].source_sha256,
    ]
