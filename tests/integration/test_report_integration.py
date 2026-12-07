"""End-to-end report integration through the durable claim ledger (B7.3)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.workspace import create_workspace, open_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.kernel import Dataset, DriverAssumption, KernelRow, build_snapshot
from finagentos.report import (
    build_management_report,
    render_claim_ledger_csv,
    render_html,
)
from finagentos.verify import (
    ClaimLedger,
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    Unit,
    UnitKind,
    fact_pack_from_snapshot,
)

NOW = "2026-11-30T12:00:00Z"
PERIOD = "2026-11"
SNAPSHOT = "snap-report-e2e"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
EUR = Currency.of("EUR")
CELL = "2026-11:leaf:REV-001:variance"
METRIC = f"pnl:leaf:REV-001:{PERIOD}"


def _kernel_snapshot():
    accounts = (
        Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
        Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
        Account(
            "OPX-001",
            "People",
            AccountType.OPEX,
            category=AccountCategory.PEOPLE,
            ordinal=30,
        ),
    )

    def row(account: str, amount: int, row_id: str, dataset: str) -> KernelRow:
        return KernelRow(account, PERIOD, "EUR", amount, row_id, f"batch-{dataset}")

    return build_snapshot(
        accounts=accounts,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    row("REV-001", 120_000, "a-rev", "actual"),
                    row("COGS-001", 50_000, "a-cogs", "actual"),
                    row("OPX-001", 20_000, "a-opex", "actual"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    row("REV-001", 100_000, "b-rev", "budget"),
                    row("COGS-001", 60_000, "b-cogs", "budget"),
                    row("OPX-001", 25_000, "b-opex", "budget"),
                ),
            ),
        ),
        drivers=(
            DriverAssumption(
                "d-a",
                "actual",
                "COGS-001",
                PERIOD,
                Decimal("1000"),
                Money.of(Decimal("0.50"), EUR),
                "units",
            ),
            DriverAssumption(
                "d-b",
                "budget",
                "COGS-001",
                PERIOD,
                Decimal("1200"),
                Money.of(Decimal("0.50"), EUR),
                "units",
            ),
        ),
        model_version=MODEL_VERSION,
    )


@pytest.fixture
def workspace(tmp_path: Path):
    value = create_workspace(
        tmp_path / "ws",
        name="Report Co",
        currency=EUR,
        fiscal_year_start_month=1,
        model_version=MODEL_VERSION,
        applied_at=NOW,
    )
    yield value
    value.close()


def _record_snapshot(workspace) -> WorkspaceWriter:
    writer = WorkspaceWriter(workspace)
    writer.register_period(Period(2026, 11), FiscalCalendar(1), actor="test", now=NOW)
    for account, ordinal in (("REV-001", 10), ("COGS-001", 20)):
        writer.register_account(
            Account(
                account,
                account,
                AccountType.REVENUE if account == "REV-001" else AccountType.COGS,
                ordinal=ordinal,
            ),
            account_id=account,
            actor="test",
            now=NOW,
        )
    lineage = json.dumps(
        {
            "snapshot_id": SNAPSHOT,
            "model_version": MODEL_VERSION,
            "import_batch_id": "batch-1",
            "source_sha256": "a" * 64,
            "row_ids": ["a-rev", "b-rev"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    cell = ModelCellRecord(
        snapshot_id=SNAPSHOT,
        cell_key=CELL,
        metric_identity=METRIC,
        account_id="REV-001",
        period_id=PERIOD,
        currency="EUR",
        unit_kind="currency",
        unit_scale=0,
        comparison_basis="actual_vs_budget",
        direction="favourable",
        value_text=canonical_decimal(Decimal("200.00")),
        value_minor=20_000,
        formula=None,
        lineage_json=lineage,
        ordinal=0,
    )
    writer.record_snapshot(
        SNAPSHOT,
        [cell],
        workspace_id="local",
        model_version=MODEL_VERSION,
        schema_versions={"data": 2},
        input_digest="c" * 64,
        mapping_digest="b" * 64,
        created_at=NOW,
        actor="test",
    )
    return writer


def _claim() -> FinancialClaim:
    return FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text="Revenue variance was EUR 200.00.",
        value=Decimal("200.00"),
        identity=ComparisonIdentity(
            metric_identity=METRIC,
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.CURRENCY),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=(CELL,), row_ids=("a-rev",)),
    )


def test_report_is_built_from_the_durable_ledger_and_survives_reopen(workspace) -> None:
    _record_snapshot(workspace)
    pack = fact_pack_from_snapshot(WorkspaceReader(workspace), SNAPSHOT)
    ledger = ClaimLedger(workspace)
    ledger.record_verified_run(
        [_claim()], pack, registry_version=REGISTRY, actor="verifier", now=NOW
    )
    workspace.close()

    reopened = open_workspace(workspace.root)
    try:
        entries = ClaimLedger(reopened).entries()
        assert len(entries) == 1
        assert entries[0].original_verdict.status is ClaimStatus.VERIFIED
        report = build_management_report(
            _kernel_snapshot(),
            period=PERIOD,
            registry_version=REGISTRY,
            fact_pack=pack,
            ledger_entries=entries,
        )
        assert [claim.claim_id for claim in report.verified_facts] == ["c1"]
        assert report.summary.verified == 1
        html = render_html(report)
        assert "c1" in html
        assert "Revenue variance was EUR 200.00." in html
        assert pack.digest in html
        csv_text = render_claim_ledger_csv(report.appendix, template_id=report.metadata.template_id)
        assert "c1,fact,verified,verified" in csv_text
        assert pack.digest in csv_text
    finally:
        reopened.close()
