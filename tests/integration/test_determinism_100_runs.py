"""Phase 5: 100 independent recomputations of one small financial fixture.

Each iteration rebuilds the kernel snapshot from its source rows and
recomputes the P&L, variance, margins, contributions, decompositions, the
trusted kernel fact pack and the stored-cell materialisation.  Nothing is
read back from a cache: the comparison is between 100 freshly computed
states, and the first state is not reused as a shortcut.

Nondeterministic execution metadata (timestamps, paths, log rows) is absent
from every compared artefact by construction.  The test is deliberately
small so it remains part of the fast regression suite.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from finagentos.app.materialize import materialize_cells
from finagentos.data.records import ImportBatchRecord
from finagentos.data.snapshots import state_digest as storage_digest
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel.contributions import contributions
from finagentos.kernel.decomposition import decompose
from finagentos.kernel.digest import state_digest as kernel_digest
from finagentos.kernel.margins import margin_lines
from finagentos.kernel.pnl import pnl_lines
from finagentos.kernel.snapshot import (
    Dataset,
    DriverAssumption,
    KernelRow,
    build_snapshot,
)
from finagentos.kernel.variance import variance_lines
from finagentos.verify.fact_pack_builder import fact_pack_from_kernel

RUNS = 100
PERIOD = "2026-11"
EUR = Currency.of("EUR")
_model_version = "0.6.0"

_ACCOUNTS = (
    Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account(
        "OPX-001",
        "People",
        AccountType.OPEX,
        category=AccountCategory.PEOPLE,
        ordinal=30,
    ),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, derived=True, ordinal=40),
)


def _rows() -> tuple[Dataset, ...]:
    """Return the same explicit datasets on every call, in a new tuple."""
    actual = (
        KernelRow(
            account_id="REV-001",
            period_id=PERIOD,
            currency="EUR",
            amount_minor=123_457,
            row_id="a-rev",
            batch_id="batch-actual",
            source_sha256="a" * 64,
        ),
        KernelRow(
            account_id="COGS-001",
            period_id=PERIOD,
            currency="EUR",
            amount_minor=51_111,
            row_id="a-cogs",
            batch_id="batch-actual",
            source_sha256="a" * 64,
        ),
        KernelRow(
            account_id="OPX-001",
            period_id=PERIOD,
            currency="EUR",
            amount_minor=20_003,
            row_id="a-opex",
            batch_id="batch-actual",
            source_sha256="a" * 64,
        ),
    )
    budget = (
        KernelRow(
            account_id="REV-001",
            period_id=PERIOD,
            currency="EUR",
            amount_minor=100_000,
            row_id="b-rev",
            batch_id="batch-budget",
            source_sha256="b" * 64,
        ),
        KernelRow(
            account_id="COGS-001",
            period_id=PERIOD,
            currency="EUR",
            amount_minor=60_000,
            row_id="b-cogs",
            batch_id="batch-budget",
            source_sha256="b" * 64,
        ),
        KernelRow(
            account_id="OPX-001",
            period_id=PERIOD,
            currency="EUR",
            amount_minor=25_000,
            row_id="b-opex",
            batch_id="batch-budget",
            source_sha256="b" * 64,
        ),
    )
    return (
        Dataset(label="actual", kind="actual", rows=actual),
        Dataset(label="budget", kind="budget", rows=budget),
    )


def _drivers() -> tuple[DriverAssumption, ...]:
    return (
        DriverAssumption(
            assumption_id="drv-actual-cogs",
            dataset_label="actual",
            account_id="COGS-001",
            period_id=PERIOD,
            quantity=Decimal("1011"),
            rate=Money(Decimal("50.555"), EUR),
            unit="units",
        ),
        DriverAssumption(
            assumption_id="drv-budget-cogs",
            dataset_label="budget",
            account_id="COGS-001",
            period_id=PERIOD,
            quantity=Decimal("1200"),
            rate=Money(Decimal("50.00"), EUR),
            unit="units",
        ),
    )


_BATCH_METADATA = {
    "batch-actual": ImportBatchRecord(
        id="batch-actual",
        workspace_id="local",
        kind="actual",
        source_path="actual.csv",
        source_sha256="a" * 64,
        format="csv",
        mapping_version="1.0.0",
        mapping_digest="c" * 64,
        row_count=3,
        imported_at="2026-12-01T00:00:00Z",
        status="accepted",
    ),
    "batch-budget": ImportBatchRecord(
        id="batch-budget",
        workspace_id="local",
        kind="budget",
        source_path="budget.csv",
        source_sha256="b" * 64,
        format="csv",
        mapping_version="1.0.0",
        mapping_digest="d" * 64,
        row_count=3,
        imported_at="2026-12-01T00:00:00Z",
        status="accepted",
    ),
}


def _snapshot():
    return build_snapshot(
        accounts=_ACCOUNTS,
        currency=EUR,
        datasets=_rows(),
        model_version=_model_version,
        comparison_basis="budget",
        drivers=_drivers(),
    )


def _financial_state() -> dict[str, Any]:
    """Compute every canonical artefact from a freshly built snapshot."""
    snapshot = _snapshot()
    statement = pnl_lines(snapshot, PERIOD)
    variances = variance_lines(snapshot, PERIOD, statement)
    gross, operating = margin_lines(snapshot, PERIOD, statement)
    ranking = contributions(snapshot, PERIOD, "operating_result")
    decomposition = decompose(snapshot, PERIOD, "COGS-001")
    pack = fact_pack_from_kernel(snapshot, period=PERIOD, snapshot_id="snap-det")
    cells = materialize_cells(
        snapshot,
        period=PERIOD,
        snapshot_id="snap-det",
        batch_metadata=_BATCH_METADATA,
        account_ids={
            "REV-001": "acc_rev",
            "COGS-001": "acc_cogs",
            "OPX-001": "acc_opex",
            "GP-001": "acc_gp",
        },
    )
    return {
        "kernel_digest": kernel_digest(snapshot),
        "storage_digest": storage_digest(cells),
        "fact_pack_digest": pack.digest,
        "pnl": [
            (line.cell_key, line.actual, line.budget, line.missing_reason)
            for line in statement.lines
        ],
        "variances": [
            (
                line.cell_key,
                line.variance,
                line.variance_pct,
                line.favourability,
                line.missing_reason,
            )
            for line in variances
        ],
        "margins": (gross.margin_actual, gross.margin_budget, operating.margin_actual),
        "ranking": [(row.rank, row.account_id, row.signed_contribution) for row in ranking.rows],
        "residual": ranking.rounding_residual,
        "decomposition": (
            decomposition.rate_variance,
            decomposition.volume_variance,
            decomposition.unexplained,
            decomposition.rounding_residual,
        ),
        "cells": [
            (cell.cell_key, cell.value_text, cell.value_minor, cell.value_reason) for cell in cells
        ],
    }


def test_one_hundred_recomputations_are_identical() -> None:
    baseline = _financial_state()
    for iteration in range(2, RUNS + 1):
        assert _financial_state() == baseline, f"financial state changed on run {iteration}"


def test_the_fixture_is_not_degenerate() -> None:
    """Guard against a vacuous determinism test: real values must be produced."""
    state = _financial_state()
    assert state["kernel_digest"] != state["storage_digest"]
    assert len(state["pnl"]) >= 5
    assert any(line[3] is not None for line in state["variances"])
    assert state["decomposition"][0] is not None
