"""The deterministic local demo workflow (B8, Phase 5.4).

One call initialises a fresh workspace, imports the synthetic actuals and
budget, computes and persists November 2026, verifies the demonstration
claims against the persisted snapshot, records one human annotation,
generates HTML/Markdown/CSV reports and independently recomputes the result.

No API key, no network access and no AI provider are used.  Every timestamp
is supplied by the caller; the workflow itself never reads the clock.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from finagentos.app.chart import register_chart
from finagentos.app.compute import compute_period
from finagentos.app.errors import ValidationFailure
from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import Workspace, create_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.demo import claims as demo_claims
from finagentos.demo import company
from finagentos.ingest.mapping import MappingSpec
from finagentos.ingest.pipeline import import_source
from finagentos.report import (
    build_management_report,
    data_quality_from_reader,
    render_claim_ledger_csv,
    render_data_quality_csv,
    render_html,
    render_markdown,
    render_variance_csv,
)
from finagentos.report.model import ManagementReport
from finagentos.verify.claims import parse_claim
from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot
from finagentos.verify.ledger import ClaimLedger
from finagentos.verify.review import ReviewDecision
from finagentos.verify.verifier import (
    ClaimStatus,
    VerificationResult,
    verify_claims_authenticated,
)

__all__ = ["DEMO_NOW", "DemoResult", "run_demo"]

DEMO_NOW: Final[str] = "2026-12-01T00:00:00Z"
REGISTRY_VERSION: Final[str] = "1.0.0"
ACTOR: Final[str] = "demo"
ACTUAL_BATCH: Final[str] = "demo-actual"
BUDGET_BATCH: Final[str] = "demo-budget"

_COLUMNS: Final[tuple[str, ...]] = (
    "Account code",
    "Month",
    "Amount (EUR)",
    "Currency",
    "Description",
    "Cost centre",
    "Vendor",
    "Department",
    "Project",
)


@dataclass(frozen=True, slots=True)
class DemoResult:
    """What the demo executed, with real paths and observed verdicts."""

    workspace_root: Path
    snapshot_id: str
    state_digest: str
    cell_count: int
    claims_verified: int
    claims_unsupported: int
    claims_unverifiable: int
    html_path: Path
    markdown_path: Path
    variance_csv_path: Path
    ledger_csv_path: Path
    quality_csv_path: Path
    recompute_status: RecomputeStatus


def _mapping(kind: str) -> MappingSpec:
    """Return the versioned mapping used by both demo imports."""
    return MappingSpec.from_dict(
        {
            "schema_version": "1.0.0",
            "format": "csv",
            "kind": kind,
            "encoding": "utf-8",
            "delimiter": ",",
            "worksheet": None,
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
            "dimensions": {
                "cost_centre": "Cost centre",
                "vendor": "Vendor",
                "department": "Department",
                "project": "Project",
            },
        }
    )


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    """Write one deterministic CSV source file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in _COLUMNS})


def _register_drivers(writer: WorkspaceWriter, now: str) -> None:
    """Register the demo driver assumptions."""
    for entry in company.driver_assumptions():
        dataset = str(entry["dataset"])
        code = str(entry["account_id"])
        rate_minor = entry["rate_minor"]
        if not isinstance(rate_minor, int):
            raise ValidationFailure("demo driver rate is not an integer minor-unit amount")
        writer.add_driver_assumption(
            assumption_id=f"demo-driver-{dataset}-{code}",
            account_id=code,
            period_scope=company.DEMO_PERIOD,
            driver_key=dataset,
            quantity_text=str(entry["quantity"]),
            rate_minor=rate_minor,
            unit=str(entry["unit"]),
            effective_from="2026-11-01",
            actor=ACTOR,
            now=now,
        )


def _write_reports(
    workspace: Workspace, report: ManagementReport, directory: Path
) -> dict[str, Path]:
    """Write every supported export format under the report directory."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = {
        "html": directory / "management-report.html",
        "markdown": directory / "management-report.md",
        "variance": directory / "variance.csv",
        "ledger": directory / "claim-ledger.csv",
        "quality": directory / "data-quality.csv",
    }
    paths["html"].write_text(render_html(report), encoding="utf-8", newline="\n")
    paths["markdown"].write_text(render_markdown(report), encoding="utf-8", newline="\n")
    paths["variance"].write_text(render_variance_csv(report), encoding="utf-8", newline="\n")
    paths["ledger"].write_text(
        render_claim_ledger_csv(report.appendix, template_id=report.metadata.template_id),
        encoding="utf-8",
        newline="\n",
    )
    paths["quality"].write_text(render_data_quality_csv(report), encoding="utf-8", newline="\n")
    return paths


def _expectations(verification: VerificationResult) -> None:
    """Fail the demo when an observed verdict differs from its expectation."""
    observed = {verdict.claim_id: verdict for verdict in verification.verdicts}
    problems: list[str] = []
    for scenario in demo_claims.DEMO_CLAIMS:
        claim_id = str(scenario.payload["claim_id"])
        verdict = observed.get(claim_id)
        if verdict is None:
            problems.append(f"{claim_id}: no verdict")
            continue
        if verdict.status.value != scenario.expected_status:
            problems.append(
                f"{claim_id}: expected {scenario.expected_status}, got {verdict.status.value}"
            )
            continue
        reason = None if verdict.reason is None else verdict.reason.value
        if reason != scenario.expected_reason:
            problems.append(f"{claim_id}: expected reason {scenario.expected_reason}, got {reason}")
    if problems:
        raise ValidationFailure("demo claim expectations failed: " + "; ".join(problems))


def run_demo(root: Path, *, now: str = DEMO_NOW) -> DemoResult:
    """Run the complete deterministic demo in a fresh workspace.

    Args:
        root: a path that does not exist (or an empty directory).
        now: the caller-supplied timestamp recorded in the change log.

    Raises:
        ValidationFailure: the workspace is not fresh, an import is blocked,
            a demo expectation fails, or recomputation does not match.
    """
    root = root.resolve()
    if root.exists() and any(root.iterdir()):
        raise ValidationFailure(
            f"demo workspace {root} is not empty; choose a fresh directory",
            code="E_DEMO_WORKSPACE",
        )
    if root.exists():
        root.rmdir()
    workspace = create_workspace(
        root,
        name=company.COMPANY_NAME,
        currency=company.DEMO_CURRENCY,
        fiscal_year_start_month=1,
        model_version=company.DEMO_MODEL_VERSION,
        applied_at=now,
    )
    try:
        chart = company.chart_definition()
        register_chart(workspace, chart, actor=ACTOR, now=now)
        reader = WorkspaceReader(workspace)
        writer = WorkspaceWriter(workspace)

        sources = root / "demo_sources"
        actual_path = sources / "actuals.csv"
        budget_path = sources / "budget.csv"
        _write_csv(actual_path, company.rows_for(kind="actual"))
        _write_csv(budget_path, company.rows_for(kind="budget"))
        for name, spec in (("actuals", _mapping("actual")), ("budget", _mapping("budget"))):
            (sources / f"{name}-mapping.json").write_text(
                json.dumps(spec.to_dict(), indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        (sources / "claims.json").write_text(
            json.dumps(
                [scenario.payload for scenario in demo_claims.DEMO_CLAIMS],
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )

        actual_import = import_source(
            reader,
            writer,
            actual_path,
            _mapping("actual"),
            batch_id=ACTUAL_BATCH,
            actor=ACTOR,
            now=now,
        )
        if not actual_import.committed:
            raise ValidationFailure("demo actual import was blocked")
        budget_import = import_source(
            reader,
            writer,
            budget_path,
            _mapping("budget"),
            batch_id=BUDGET_BATCH,
            actor=ACTOR,
            now=now,
        )
        if not budget_import.committed:
            raise ValidationFailure("demo budget import was blocked")
        _register_drivers(writer, now)

        computed = compute_period(
            workspace,
            period=company.DEMO_PERIOD,
            dataset_batches={"actual": ACTUAL_BATCH, "budget": BUDGET_BATCH},
            actor=ACTOR,
            now=now,
        )
        pack = fact_pack_from_snapshot(reader, computed.snapshot_id)
        claim_objects = [parse_claim(scenario.payload) for scenario in demo_claims.DEMO_CLAIMS]
        verification = verify_claims_authenticated(
            claim_objects, pack, registry_version=REGISTRY_VERSION
        )
        _expectations(verification)

        ledger = ClaimLedger(workspace)
        ledger.record_verified_run(
            claim_objects,
            pack,
            registry_version=REGISTRY_VERSION,
            actor=ACTOR,
            now=now,
        )
        ledger.record_review(
            demo_claims.ANNOTATED_CLAIM_ID,
            ReviewDecision.ANNOTATE,
            demo_claims.ANNOTATION_REASON,
            review_id="demo-review-1",
            reviewer="demo-controller",
            actor=ACTOR,
            now=now,
        )
        entries = ledger.entries()

        quality = data_quality_from_reader(
            reader,
            {"actual": ACTUAL_BATCH, "budget": BUDGET_BATCH},
            period=company.DEMO_PERIOD,
        )
        report = build_management_report(
            computed.snapshot,
            period=company.DEMO_PERIOD,
            registry_version=REGISTRY_VERSION,
            fact_pack=pack,
            ledger_entries=entries,
            data_quality_rows=quality,
            title="Northwind Analytics — November 2026 management report",
            snapshot_id=computed.snapshot_id,
        )
        paths = _write_reports(workspace, report, root / "reports")

        recomputed = recompute_snapshot(workspace, computed.snapshot_id)
        if recomputed.status is not RecomputeStatus.MATCH:
            raise ValidationFailure(
                f"demo recomputation did not match: {recomputed.status.value} "
                f"({recomputed.detail or 'no detail'})"
            )

        counts = {
            ClaimStatus.VERIFIED.value: 0,
            ClaimStatus.UNSUPPORTED.value: 0,
            ClaimStatus.UNVERIFIABLE.value: 0,
        }
        for verdict in verification.verdicts:
            if verdict.status.value in counts:
                counts[verdict.status.value] += 1
        return DemoResult(
            workspace_root=root,
            snapshot_id=computed.snapshot_id,
            state_digest=computed.storage_digest,
            cell_count=len(computed.cells),
            claims_verified=counts[ClaimStatus.VERIFIED.value],
            claims_unsupported=counts[ClaimStatus.UNSUPPORTED.value],
            claims_unverifiable=counts[ClaimStatus.UNVERIFIABLE.value],
            html_path=paths["html"],
            markdown_path=paths["markdown"],
            variance_csv_path=paths["variance"],
            ledger_csv_path=paths["ledger"],
            quality_csv_path=paths["quality"],
            recompute_status=recomputed.status,
        )
    finally:
        workspace.close()
