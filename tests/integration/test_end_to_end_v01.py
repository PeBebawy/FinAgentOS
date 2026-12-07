"""Phase 7: end-to-end v0.1 validation on the synthetic demo company."""

from __future__ import annotations

import shutil
from decimal import Decimal

import pytest

from finagentos.app.compute import compute_period
from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.data.workspace import open_workspace
from finagentos.demo import run_demo
from finagentos.kernel.contributions import contributions
from finagentos.kernel.decomposition import decompose
from finagentos.kernel.margins import margin_lines
from finagentos.kernel.pnl import articulation_residual, pnl_lines
from finagentos.kernel.snapshot import snapshot_from_reader
from finagentos.kernel.variance import variance_lines


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("e2e") / "demo"
    return run_demo(root)


def test_complete_workflow_is_connected_and_reconstructible(demo) -> None:
    # 1-3: the demo created a workspace and imported both datasets.
    assert (demo.workspace_root / "workspace.db").exists()
    assert demo.cell_count > 50
    with open_workspace(demo.workspace_root) as workspace:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        batches = {batch.id: batch for batch in reader.import_batches()}
        assert set(batches) == {"demo-actual", "demo-budget"}
        assert batches["demo-actual"].row_count > 0
        assert batches["demo-budget"].row_count > 0

        # 4-9: compute, P&L, margins, variances, contributions, decomposition.
        kernel = snapshot_from_reader(
            reader, dataset_batches={"actual": "demo-actual", "budget": "demo-budget"}
        )
        statement = pnl_lines(kernel, "2026-11")
        assert articulation_residual(statement, "actual") == 0
        gross, operating = margin_lines(kernel, "2026-11", statement)
        assert gross.margin_actual is not None and operating.margin_actual is not None
        variances = variance_lines(kernel, "2026-11", statement)
        subscription = next(line for line in variances if line.account_code == "REV-SUB")
        assert subscription.variance is not None
        assert str(subscription.variance.amount) == "4100.00"
        ranking = contributions(kernel, "2026-11", "operating_result")
        assert ranking.rows[0].account_id == "REV-SUB"
        assert ranking.other is not None and ranking.other.is_other
        decomposition = decompose(kernel, "2026-11", "COGS-SUPP")
        assert decomposition.unexplained is not None
        assert str(decomposition.unexplained.amount) == "-300.00"

        # 10-11: the persisted snapshot reconstructs into an authenticated pack.
        header = reader.snapshot(demo.snapshot_id)
        assert header is not None and header.state_digest == demo.state_digest
        reader.verify_snapshot(demo.snapshot_id)

        # 12-14: verification results and the human annotation are durable.
        from finagentos.verify.ledger import ClaimLedger

        entries = {entry.claim.claim_id: entry for entry in ClaimLedger(workspace).entries()}
        assert entries["demo-correct"].effective_status.value == "verified"
        assert entries["demo-wrong-number"].effective_status.value == "unsupported"
        assert entries["demo-human-annotation"].effective_status.value == "human_annotated"
        assert entries["demo-human-annotation"].original_verdict.status.value == "unsupported"

        # 15-17: reports use the same model and recomputation matches.
        assert demo.recompute_status is RecomputeStatus.MATCH
        again = recompute_snapshot(workspace, demo.snapshot_id)
        assert again.status is RecomputeStatus.MATCH

    # 16: every export exists and Markdown/HTML share the same headline numbers.
    html = demo.html_path.read_text(encoding="utf-8")
    markdown = demo.markdown_path.read_text(encoding="utf-8")
    for value in ("4,100.00", "-1,000.00", "2,000.00", "1,500.00"):
        assert value in html, value
        assert value in markdown, value
    assert "zero_budget" in html and "zero_budget" in markdown
    assert demo.variance_csv_path.exists()
    assert demo.ledger_csv_path.exists()
    assert demo.quality_csv_path.exists()


def test_verified_claim_text_is_not_arbitrary_prose(demo) -> None:
    html = demo.html_path.read_text(encoding="utf-8")
    facts = html.split("11. Verified financial facts")[1].split("12.")[0]
    appendix = html[html.find("16. Verification appendix") :]
    assert "pnl:leaf:REV-SUB" in facts
    assert "Subscription revenue variance was EUR 4,100.00 favourable." in appendix


def test_missing_dataset_is_refused(demo) -> None:
    with (
        open_workspace(demo.workspace_root) as workspace,
        pytest.raises(Exception, match="does not exist"),
    ):
        compute_period(
            workspace,
            period="2026-11",
            dataset_batches={"actual": "demo-actual", "budget": "missing-batch"},
            actor="test",
            now="2026-12-01T00:00:00Z",
        )


def test_tampered_copy_is_detected_without_touching_the_original(demo, tmp_path) -> None:
    copy_root = tmp_path / "tampered"
    shutil.copytree(demo.workspace_root, copy_root)
    with open_workspace(copy_root) as workspace:
        workspace.connection.execute(
            "UPDATE import_row SET amount_minor = 999999 WHERE row_id LIKE '%' AND account_id = "
            "(SELECT id FROM account WHERE code = 'COGS-HOST') AND period_id = '2026-11'"
        )
        workspace.connection.commit()
        result = recompute_snapshot(workspace, demo.snapshot_id)
        assert result.status is RecomputeStatus.CHANGED_INPUT_DATA
        assert result.differences
    # The owner's demo snapshot is unchanged.
    with open_workspace(demo.workspace_root) as workspace:
        original = recompute_snapshot(workspace, demo.snapshot_id)
        assert original.status is RecomputeStatus.MATCH


def test_forged_verification_result_cannot_enter_the_ledger(demo) -> None:
    from finagentos.verify.ledger import ClaimLedger
    from finagentos.verify.verifier import ClaimStatus, Verdict, VerificationResult

    with open_workspace(demo.workspace_root) as workspace:
        forged = VerificationResult(
            verdicts=(
                Verdict(
                    claim_id="forged",
                    claim_type=None,
                    status=ClaimStatus.VERIFIED,
                    reasons=(),
                    snapshot_id=demo.snapshot_id,
                    fact_pack_digest="0" * 64,
                    registry_version="1.0.0",
                ),
            ),
            snapshot_id=demo.snapshot_id,
            fact_pack_digest="0" * 64,
            registry_version="1.0.0",
            fact_pack_authenticated=True,
        )
        with pytest.raises(Exception, match=r"manufactured|authenticated"):
            ClaimLedger(workspace).record_verification(
                [], forged, actor="test", now="2026-12-01T00:00:00Z"
            )


def test_export_injection_is_neutralised(demo, tmp_path) -> None:
    from finagentos.report import build_management_report, render_html, render_markdown
    from finagentos.verify.claims import (
        ClaimType,
        ComparisonBasis,
        ComparisonIdentity,
        Direction,
        Evidence,
        FinancialClaim,
        Unit,
        UnitKind,
    )
    from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot

    with open_workspace(demo.workspace_root) as workspace:
        from finagentos.data.reader import WorkspaceReader

        reader = WorkspaceReader(workspace)
        pack = fact_pack_from_snapshot(reader, demo.snapshot_id)
        kernel = snapshot_from_reader(
            reader, dataset_batches={"actual": "demo-actual", "budget": "demo-budget"}
        )
        claim = FinancialClaim(
            claim_id="injection",
            claim_type=ClaimType.RECOMMENDATION,
            text='<script>alert(1)</script> [x](https://evil.example) =HYPERLINK("y")',
            value=Decimal("0"),
            identity=ComparisonIdentity(
                metric_identity="pnl:leaf:REV-SUB:2026-11",
                account_id="REV-SUB",
                period="2026-11",
                currency="EUR",
                unit=Unit(UnitKind.CURRENCY),
                comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
                direction=Direction.FAVOURABLE,
            ),
            evidence=Evidence(cell_ids=()),
        )
        report = build_management_report(
            kernel,
            period="2026-11",
            registry_version="1.0.0",
            fact_pack=pack,
            claims=[claim],
        )
        html = render_html(report)
        markdown = render_markdown(report)
        assert "<script>" not in html
        assert "&lt;script&gt;" in html
        assert "](https://evil.example)" not in markdown
        assert "\\[x\\]" in markdown
        # HTML text is inert; the same text is neutralised in CSV by the
        # exporter when a cell begins with a formula marker (tested in B7).
