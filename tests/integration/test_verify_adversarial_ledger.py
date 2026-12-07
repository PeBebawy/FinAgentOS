"""Adversarial persistence tests for the claim ledger (B6.3)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord
from finagentos.data.snapshots import state_digest
from finagentos.data.workspace import create_workspace, open_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.currency import Currency
from finagentos.domain.periods import FiscalCalendar, Period
from finagentos.verify import (
    ClaimLedger,
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FactPack,
    FinancialClaim,
    LedgerError,
    Unit,
    UnitKind,
    Verdict,
    VerificationError,
    VerificationResult,
    fact_pack_from_snapshot,
    verify_claims,
)

NOW = "2026-11-30T12:00:00Z"
PERIOD = "2026-11"
SNAPSHOT = "snap-forged"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
CELL = "2026-11:leaf:REV-001:variance"
METRIC = f"pnl:leaf:REV-001:{PERIOD}"


@pytest.fixture
def workspace(tmp_path: Path):
    value = create_workspace(
        tmp_path / "ws",
        name="Forged Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version=MODEL_VERSION,
        applied_at=NOW,
    )
    yield value
    value.close()


def _record_snapshot(workspace) -> WorkspaceWriter:
    writer = WorkspaceWriter(workspace)
    writer.register_period(Period(2026, 11), FiscalCalendar(1), actor="test", now=NOW)
    writer.register_account(
        Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),
        account_id="REV-001",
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
    assert state_digest([cell])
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


def _claim(*, value: str = "200.00") -> FinancialClaim:
    return FinancialClaim(
        claim_id="c1",
        claim_type=ClaimType.FACT,
        text=f"Revenue variance was EUR {value}.",
        value=Decimal(value),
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


def test_mutated_claim_paired_with_a_genuine_verdict_is_refused(workspace) -> None:
    _record_snapshot(workspace)
    pack = fact_pack_from_snapshot(WorkspaceReader(workspace), SNAPSHOT)
    original = _claim(value="200.00")
    result = verify_claims([original], pack, registry_version=REGISTRY)
    assert result.is_authenticated
    mutated = _claim(value="999.99")
    with pytest.raises(LedgerError, match="differs from the payload"):
        ClaimLedger(workspace).record_verification([mutated], result, actor="attacker", now=NOW)
    assert ClaimLedger(workspace).entries() == ()


def test_trusted_run_persists_and_untrusted_run_does_not(workspace) -> None:
    _record_snapshot(workspace)
    pack = fact_pack_from_snapshot(WorkspaceReader(workspace), SNAPSHOT)
    ledger = ClaimLedger(workspace)
    entry = ledger.record_verified_run(
        [_claim()], pack, registry_version=REGISTRY, actor="verifier", now=NOW
    )[0]
    assert entry.original_verdict.status is ClaimStatus.VERIFIED


def test_forged_verified_result_is_refused(workspace) -> None:
    _record_snapshot(workspace)
    ledger = ClaimLedger(workspace)
    pack = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest="forged",
        model_version=MODEL_VERSION,
        cells=(),
    )
    del pack
    forged = VerificationResult(
        verdicts=(
            Verdict(
                claim_id="c1",
                claim_type=ClaimType.FACT,
                status=ClaimStatus.VERIFIED,
                reasons=(),
                snapshot_id=SNAPSHOT,
                fact_pack_digest="f" * 64,
                registry_version=REGISTRY,
            ),
        ),
        snapshot_id=SNAPSHOT,
        fact_pack_digest="f" * 64,
        registry_version=REGISTRY,
    )
    assert not forged.is_authenticated
    with pytest.raises(LedgerError):
        ledger.record_verification([_claim()], forged, actor="attacker", now=NOW)
    assert ledger.entries() == ()


def test_result_from_a_caller_pack_is_refused(workspace) -> None:
    _record_snapshot(workspace)
    caller_pack = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest="caller",
        model_version=MODEL_VERSION,
        cells=(),
    )
    result = verify_claims([_claim()], caller_pack, registry_version=REGISTRY)
    assert result.is_authenticated is False
    with pytest.raises(LedgerError):
        ClaimLedger(workspace).record_verification([_claim()], result, actor="attacker", now=NOW)


def test_production_run_refuses_a_caller_pack(workspace) -> None:
    _record_snapshot(workspace)
    caller_pack = FactPack.build(
        snapshot_id=SNAPSHOT,
        state_digest="caller",
        model_version=MODEL_VERSION,
        cells=(),
    )
    with pytest.raises(VerificationError):
        ClaimLedger(workspace).record_verified_run(
            [_claim()], caller_pack, registry_version=REGISTRY, actor="attacker", now=NOW
        )
    assert ClaimLedger(workspace).entries() == ()


def test_forged_result_survives_neither_reopen_nor_a_second_write(workspace) -> None:
    _record_snapshot(workspace)
    with pytest.raises(LedgerError):
        ClaimLedger(workspace).record_verification(
            [_claim()],
            VerificationResult(
                verdicts=(),
                snapshot_id=SNAPSHOT,
                fact_pack_digest="0" * 64,
                registry_version=REGISTRY,
            ),
            actor="attacker",
            now=NOW,
        )
    workspace.close()
    reopened = open_workspace(workspace.root)
    try:
        assert ClaimLedger(reopened).entries() == ()
    finally:
        reopened.close()
