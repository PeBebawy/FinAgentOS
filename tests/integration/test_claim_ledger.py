"""Integration tests for trusted evidence and the durable claim ledger (B6.2).

These tests use a real workspace, a persisted snapshot and its file
artefacts.  They prove persistence across reopen, transaction rollback,
deterministic serialization, append-only reviewer history and the refusal of
stale or unrelated evidence.
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.data.errors import ConstraintViolationError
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
    FactPackError,
    FinancialClaim,
    LedgerError,
    ReviewDecision,
    Unit,
    UnitKind,
    fact_pack_from_snapshot,
    verify_claim,
    verify_claims,
)

NOW = "2026-11-30T12:00:00Z"
PERIOD = "2026-11"
SNAPSHOT = "snap-ledger"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"


@pytest.fixture
def workspace(tmp_path: Path):
    value = create_workspace(
        tmp_path / "ws",
        name="Ledger Co",
        currency=Currency.of("EUR"),
        fiscal_year_start_month=1,
        model_version=MODEL_VERSION,
        applied_at=NOW,
    )
    yield value
    value.close()


def _lineage(row_ids: tuple[str, ...]) -> str:
    """Record lineage without the self-referential snapshot digest.

    ``state_digest`` is a digest *over* the cells, so it cannot be embedded
    in a cell before it exists.  The trusted builder falls back to the
    authenticated header value when the field is absent.
    """
    return json.dumps(
        {
            "snapshot_id": SNAPSHOT,
            "model_version": MODEL_VERSION,
            "import_batch_id": "batch-1",
            "source_sha256": "a" * 64,
            "row_ids": list(row_ids),
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _cell(
    *,
    cell_key: str,
    account_id: str,
    value: str,
    rows: tuple[str, ...],
    ordinal: int,
) -> ModelCellRecord:
    return ModelCellRecord(
        snapshot_id=SNAPSHOT,
        cell_key=cell_key,
        metric_identity=f"pnl:leaf:{account_id}:{PERIOD}",
        account_id=account_id,
        period_id=PERIOD,
        currency="EUR",
        unit_kind="currency",
        unit_scale=0,
        comparison_basis="actual_vs_budget",
        direction="favourable",
        value_text=canonical_decimal(Decimal(value)),
        value_minor=int(Decimal(value) * 100),
        formula=None,
        lineage_json=_lineage(rows),
        ordinal=ordinal,
    )


def _record_snapshot(workspace) -> WorkspaceWriter:
    writer = WorkspaceWriter(workspace)
    writer.register_period(Period(2026, 11), FiscalCalendar(1), actor="test", now=NOW)
    for account_id in ("REV-001", "COGS-001"):
        writer.register_account(
            Account(
                code=account_id,
                name=f"{account_id} line",
                account_type=(AccountType.REVENUE if account_id == "REV-001" else AccountType.COGS),
                ordinal=10 if account_id == "REV-001" else 20,
            ),
            account_id=account_id,
            actor="test",
            now=NOW,
        )
    cells = [
        _cell(
            cell_key="2026-11:leaf:REV-001:variance",
            account_id="REV-001",
            value="200.00",
            rows=("a-rev", "b-rev"),
            ordinal=0,
        ),
        _cell(
            cell_key="2026-11:leaf:COGS-001:variance",
            account_id="COGS-001",
            value="100.00",
            rows=("a-cogs", "b-cogs"),
            ordinal=1,
        ),
    ]
    assert state_digest(cells)
    writer.record_snapshot(
        SNAPSHOT,
        cells,
        workspace_id="local",
        model_version=MODEL_VERSION,
        schema_versions={"data": 2},
        input_digest="c" * 64,
        mapping_digest="b" * 64,
        created_at=NOW,
        actor="test",
    )
    return writer


def _claim(
    *,
    claim_id: str,
    cell_key: str,
    account_id: str,
    value: str,
    rows: tuple[str, ...],
) -> FinancialClaim:
    return FinancialClaim(
        claim_id=claim_id,
        claim_type=ClaimType.FACT,
        text=f"Variance was EUR {value}.",
        value=Decimal(value),
        identity=ComparisonIdentity(
            metric_identity=f"pnl:leaf:{account_id}:{PERIOD}",
            account_id=account_id,
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.CURRENCY),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=(cell_key,), row_ids=rows),
    )


def test_fact_pack_is_built_from_the_verified_stored_snapshot(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    pack = fact_pack_from_snapshot(reader, SNAPSHOT)
    assert pack.snapshot_id == SNAPSHOT
    assert pack.state_digest == reader.snapshot(SNAPSHOT).state_digest  # type: ignore[union-attr]
    assert pack.model_version == MODEL_VERSION
    assert pack.rows_for_cell("2026-11:leaf:REV-001:variance") == frozenset({"a-rev", "b-rev"})
    variance_cell = pack.cell("2026-11:leaf:REV-001:variance")
    assert variance_cell is not None
    assert variance_cell.lineage_batch_ids == ("batch-1",)
    assert variance_cell.lineage_source_sha256s == ("a" * 64,)
    assert pack.cell("2026-11:leaf:COGS-001:variance") is not None


def test_unrelated_source_row_is_refused_by_the_stored_pack(workspace) -> None:
    _record_snapshot(workspace)
    pack = fact_pack_from_snapshot(WorkspaceReader(workspace), SNAPSHOT)
    claim = _claim(
        claim_id="unrelated",
        cell_key="2026-11:leaf:REV-001:variance",
        account_id="REV-001",
        value="200.00",
        rows=("a-cogs",),
    )
    verdict = verify_claim(claim, pack, registry_version=REGISTRY)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_row_id"


def test_tampered_or_stale_snapshot_is_refused(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    workspace.connection.execute(
        "UPDATE model_cell SET lineage_json = ? WHERE cell_key = ?",
        (
            _lineage(("forged-row",)).replace(SNAPSHOT, "other-snapshot"),
            "2026-11:leaf:REV-001:variance",
        ),
    )
    workspace.connection.commit()
    with pytest.raises(FactPackError):
        fact_pack_from_snapshot(reader, SNAPSHOT)


def test_verification_ledger_survives_reopen(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    pack = fact_pack_from_snapshot(reader, SNAPSHOT)
    claim = _claim(
        claim_id="c1",
        cell_key="2026-11:leaf:REV-001:variance",
        account_id="REV-001",
        value="200.00",
        rows=("a-rev",),
    )
    result = verify_claims([claim], pack, registry_version=REGISTRY)
    ledger = ClaimLedger(workspace)
    stored = ledger.record_verification([claim], result, actor="verifier", now=NOW)
    assert len(stored) == 1
    workspace.close()

    reopened = open_workspace(workspace.root)
    try:
        entries = ClaimLedger(reopened).entries()
        assert len(entries) == 1
        entry = entries[0]
        assert entry.claim.claim_id == "c1"
        assert entry.original_verdict.status is ClaimStatus.VERIFIED
        assert entry.effective_status is ClaimStatus.VERIFIED
        record = WorkspaceReader(reopened).claim("c1")
        assert record is not None
        assert record.fact_pack_digest == pack.digest
        assert record.verification_version == REGISTRY
        assert record.reasons_json == "[]"
    finally:
        reopened.close()


def test_failed_batch_rolls_back_every_claim(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    pack = fact_pack_from_snapshot(reader, SNAPSHOT)
    first = _claim(
        claim_id="c1",
        cell_key="2026-11:leaf:REV-001:variance",
        account_id="REV-001",
        value="200.00",
        rows=("a-rev",),
    )
    second = _claim(
        claim_id="c2",
        cell_key="2026-11:leaf:COGS-001:variance",
        account_id="COGS-001",
        value="100.00",
        rows=("a-cogs",),
    )
    ledger = ClaimLedger(workspace)
    ledger.record_verification(
        [first], verify_claims([first], pack, registry_version=REGISTRY), actor="v", now=NOW
    )
    # The duplicate id is the second insert in the batch; the first must roll back.
    with pytest.raises(ConstraintViolationError):
        ledger.record_verification(
            [second, first],
            verify_claims([second, first], pack, registry_version=REGISTRY),
            actor="v",
            now=NOW,
        )
    assert reader.claim("c2") is None


def test_reviewer_action_is_append_only_and_never_verifies(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    pack = fact_pack_from_snapshot(reader, SNAPSHOT)
    claim = _claim(
        claim_id="unsupported",
        cell_key="2026-11:leaf:REV-001:variance",
        account_id="REV-001",
        value="999.99",
        rows=("a-rev",),
    )
    result = verify_claims([claim], pack, registry_version=REGISTRY)
    ledger = ClaimLedger(workspace)
    ledger.record_verification([claim], result, actor="v", now=NOW)
    entry = ledger.record_review(
        "unsupported",
        ReviewDecision.ANNOTATE,
        "Accepted for commentary only",
        review_id="r1",
        reviewer="controller",
        actor="controller",
        now="2026-12-01T09:00:00Z",
    )
    assert entry.effective_status is ClaimStatus.HUMAN_ANNOTATED
    assert entry.original_verdict.status is ClaimStatus.UNSUPPORTED
    record = reader.claim("unsupported")
    assert record is not None
    assert record.status == "unsupported"
    assert record.reason_code == "value_mismatch"
    assert reader.claim_reviews("unsupported")[0].decision == "annotate"


def test_reviewer_cannot_annotate_a_verified_claim(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    pack = fact_pack_from_snapshot(reader, SNAPSHOT)
    claim = _claim(
        claim_id="verified",
        cell_key="2026-11:leaf:REV-001:variance",
        account_id="REV-001",
        value="200.00",
        rows=("a-rev",),
    )
    ledger = ClaimLedger(workspace)
    ledger.record_verification(
        [claim], verify_claims([claim], pack, registry_version=REGISTRY), actor="v", now=NOW
    )
    with pytest.raises(LedgerError):
        ledger.record_review(
            "verified",
            ReviewDecision.ANNOTATE,
            "Looks good",
            review_id="r1",
            reviewer="controller",
            actor="controller",
            now=NOW,
        )
    assert ledger.entry("verified").effective_status is ClaimStatus.VERIFIED


def test_ledger_tables_refuse_updates(workspace) -> None:
    _record_snapshot(workspace)
    reader = WorkspaceReader(workspace)
    pack = fact_pack_from_snapshot(reader, SNAPSHOT)
    claim = _claim(
        claim_id="c1",
        cell_key="2026-11:leaf:REV-001:variance",
        account_id="REV-001",
        value="200.00",
        rows=("a-rev",),
    )
    ClaimLedger(workspace).record_verification(
        [claim], verify_claims([claim], pack, registry_version=REGISTRY), actor="v", now=NOW
    )
    with pytest.raises(sqlite3.IntegrityError):
        workspace.connection.execute("UPDATE claim SET status = 'verified' WHERE id = 'c1'")
    workspace.connection.rollback()


def test_ledger_serialization_is_deterministic_across_workspaces(tmp_path: Path) -> None:
    records: list[tuple[str, str]] = []
    for name in ("a", "b"):
        ws = create_workspace(
            tmp_path / name,
            name="Deterministic",
            currency=Currency.of("EUR"),
            fiscal_year_start_month=1,
            model_version=MODEL_VERSION,
            applied_at=NOW,
        )
        try:
            _record_snapshot(ws)
            reader = WorkspaceReader(ws)
            pack = fact_pack_from_snapshot(reader, SNAPSHOT)
            claim = _claim(
                claim_id="c1",
                cell_key="2026-11:leaf:REV-001:variance",
                account_id="REV-001",
                value="200.00",
                rows=("a-rev",),
            )
            ClaimLedger(ws).record_verification(
                [claim],
                verify_claims([claim], pack, registry_version=REGISTRY),
                actor="v",
                now=NOW,
            )
            record = reader.claim("c1")
            assert record is not None
            records.append((record.typed_json, record.evidence_json))
        finally:
            ws.close()
    assert records[0] == records[1]
