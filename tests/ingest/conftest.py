"""Shared fixtures for the ingest test suite.

The fixtures build a synthetic workspace (chart, calendar) with the
project's own persistence layer and hand-written synthetic source files —
never production or confidential data.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import Workspace, create_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.ingest.mapping import MappingSpec, load_mapping

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
MAPPINGS_DIR: Final[Path] = REPO_ROOT / "mappings"

#: A deterministic timestamp every change-log entry carries.
NOW: Final[str] = "2026-12-01T00:00:00Z"
ACTOR: Final[str] = "ingest-tests"

#: The bundle the ``demo_workspace`` fixture returns.
WorkspaceBundle = tuple[Workspace, WorkspaceReader, WorkspaceWriter]

_ACCOUNTS: Final[tuple[Account, ...]] = (
    Account("REV-SALES", "Sales revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-GOODS", "Goods", AccountType.COGS, ordinal=20),
    Account("OPEX-STAFF", "Staff", AccountType.OPEX, None, AccountCategory.PEOPLE, ordinal=30),
    Account("GP", "Gross profit", AccountType.GROSS_PROFIT, derived=True, ordinal=40),
)


@pytest.fixture()
def mapping_loader() -> Callable[[str], MappingSpec]:
    """Load a committed mapping file from ``mappings/`` by filename."""

    def load(name: str) -> MappingSpec:
        return load_mapping(MAPPINGS_DIR / name)

    return load


@pytest.fixture()
def demo_workspace(tmp_path: Path) -> WorkspaceBundle:
    """Create a workspace with the standard chart and a 2026 calendar."""
    workspace = create_workspace(
        tmp_path / "ws",
        name="ingest-demo",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version="0.1.0",
        applied_at=NOW,
    )
    reader = WorkspaceReader(workspace)
    writer = WorkspaceWriter(workspace)
    for index, account in enumerate(_ACCOUNTS):
        writer.register_account(account, account_id=f"A{index}", actor=ACTOR, now=NOW)
    calendar = FiscalCalendar(1)
    for month in range(1, 13):
        writer.register_period(Period(2026, month), calendar, actor=ACTOR, now=NOW)
    return workspace, reader, writer


def write_csv(
    path: Path,
    header: tuple[str, ...],
    rows: list[tuple[str, ...]],
    encoding: str = "utf-8",
    delimiter: str = ",",
) -> Path:
    """Write a small synthetic CSV file with LF line endings."""
    lines = [delimiter.join(header)]
    lines.extend(delimiter.join(row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding=encoding)
    return path
