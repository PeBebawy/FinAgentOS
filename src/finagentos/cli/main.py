"""The ``finagentos`` command-line application (B8).

Uses only the Python standard library (``argparse``) so the financial core
needs no extra CLI dependency.  Every command is non-interactive, accepts
``--format json`` and maps failures onto the documented exit codes.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import sys
import uuid
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from finagentos import __version__
from finagentos.app.chart import load_chart, register_chart
from finagentos.app.compute import compute_period
from finagentos.app.errors import (
    EXIT_USAGE,
    AppError,
    UsageError,
    ValidationFailure,
)
from finagentos.app.money_input import parse_money
from finagentos.app.recompute import RecomputeStatus, recompute_snapshot
from finagentos.audit import evidence_pack_markdown, run_controls
from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.schema import CURRENT_SCHEMA_VERSION, read_schema_version
from finagentos.data.workspace import Workspace, create_workspace, open_workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.demo import run_agent_demo, run_demo
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.errors import DomainError
from finagentos.domain.money import Money
from finagentos.ingest.errors import IngestError
from finagentos.ingest.mapping import load_mapping
from finagentos.ingest.pipeline import import_source
from finagentos.kernel.aggregate import aggregate_margin, aggregate_metric, period_window
from finagentos.kernel.contributions import contributions, drill_through
from finagentos.kernel.decomposition import decompose
from finagentos.kernel.errors import KernelError
from finagentos.kernel.forecast import ForecastAssumption, driver_forecast
from finagentos.kernel.mix import mix_analysis
from finagentos.kernel.pnl import PnlStatement, pnl_lines
from finagentos.kernel.scenario import compare_datasets
from finagentos.kernel.snapshot import Snapshot, snapshot_from_reader
from finagentos.kernel.variance import VarianceLine, variance_lines
from finagentos.report import (
    build_management_report,
    data_quality_from_reader,
    render_claim_ledger_csv,
    render_data_quality_csv,
    render_html,
    render_markdown,
    render_variance_csv,
)
from finagentos.report.errors import ReportError
from finagentos.report.formatting import format_money, format_percentage
from finagentos.report.model import ManagementReport
from finagentos.verify.claims import FinancialClaim, parse_claim
from finagentos.verify.errors import VerificationError
from finagentos.verify.fact_pack_builder import fact_pack_from_snapshot
from finagentos.verify.ledger import ClaimLedger
from finagentos.verify.review import ReviewDecision
from finagentos.verify.verifier import (
    ClaimStatus,
    verify_claim_payloads_authenticated,
)

__all__ = ["main"]

SCHEMA_VERSION: Final[str] = "1.0.0"
REGISTRY_VERSION: Final[str] = "1.0.0"
_HASH_CHUNK: Final[int] = 1024 * 1024
#: Fixed timestamp for deterministic offline fixtures.  A genuine live run
#: must never inherit it: the live path replaces it with actual UTC time.
_DEMO_NOW: Final[str] = "2026-12-01T00:00:00Z"


def _live_timestamp(supplied: str | None) -> str:
    """Return a real UTC timestamp for a live run.

    The common ``--now`` option defaults to the deterministic demo value.
    A live execution ignores that default and records actual UTC time; an
    explicitly supplied non-default timestamp is honoured so a test can pin
    it.
    """
    if supplied and supplied != _DEMO_NOW:
        return supplied
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _live_identity(prefix: str) -> str:
    """Return a unique, non-financial identity for one live run."""
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


class _Parser(argparse.ArgumentParser):
    """Parser that raises a usage error with the documented exit code."""

    def error(self, message: str) -> None:  # type: ignore[override]
        """Report a usage error instead of exiting with status 2."""
        raise UsageError(message)


def _workspace_path(args: argparse.Namespace) -> Path:
    """Return the workspace path from the flag or the documented env var."""
    raw = getattr(args, "workspace", None) or os.environ.get("FINAGENTOS_WORKSPACE")
    if not raw:
        raise UsageError(
            "a workspace is required: pass --workspace PATH or set FINAGENTOS_WORKSPACE"
        )
    path = Path(raw).expanduser()
    if not path.exists():
        raise UsageError(f"workspace {path} does not exist")
    if not path.is_dir():
        raise UsageError(f"workspace path {path} is not a directory")
    return path


@contextlib.contextmanager
def _open(args: argparse.Namespace) -> Iterator[Workspace]:
    """Open the selected workspace and always close it."""
    workspace = open_workspace(_workspace_path(args))
    try:
        yield workspace
    finally:
        workspace.close()


def _selection(args: argparse.Namespace) -> dict[str, str]:
    """Return the explicit actual/budget batch selection."""
    actual = getattr(args, "actual_batch", None)
    budget = getattr(args, "budget_batch", None)
    if not actual or not budget:
        raise UsageError("select both datasets explicitly with --actual-batch and --budget-batch")
    return {"actual": actual, "budget": budget}


def _json_default(value: object) -> object:
    """Serialise a value that json cannot encode directly."""
    dynamic: Any = value
    if hasattr(dynamic, "amount"):
        return canonical_decimal(dynamic.amount)
    if hasattr(dynamic, "value"):
        return dynamic.value
    return str(value)


def _emit(args: argparse.Namespace, command: str, data: dict[str, Any], text: list[str]) -> None:
    """Emit the JSON envelope or human-readable text."""
    if args.format == "json":
        envelope = {"schema_version": SCHEMA_VERSION, "command": command, "data": data}
        print(json.dumps(envelope, sort_keys=True, default=_json_default))
    else:
        for line in text:
            print(line)


def _money(value: Money | None, exponent: int) -> str:
    """Render a Money amount as a numeric string, or ``n/a``."""
    return "n/a" if value is None else format_money(value.amount, exponent)


def _file_sha256(path: Path) -> str:
    """Return the SHA-256 of a file, read in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


# -- workspace -------------------------------------------------------------


def _cmd_workspace_create(args: argparse.Namespace) -> int:
    """Create a fresh workspace from a chart document."""
    path = Path(args.path).expanduser().resolve()
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise ValidationFailure(
            f"workspace path {path} already exists and is not empty",
            code="E_WORKSPACE_EXISTS",
        )
    if path.exists():
        path.rmdir()
    chart = load_chart(Path(args.chart))
    workspace = create_workspace(
        path,
        name=chart.name,
        currency=chart.currency,
        fiscal_year_start_month=chart.fiscal_year_start_month,
        model_version=chart.model_version,
        applied_at=args.now,
    )
    try:
        register_chart(workspace, chart, actor=args.actor, now=args.now)
        data = {
            "path": str(path),
            "name": chart.name,
            "currency": chart.currency.code,
            "model_version": chart.model_version,
            "schema_version": CURRENT_SCHEMA_VERSION,
            "accounts": len(chart.accounts),
            "periods": [period.key for period in chart.periods],
        }
    finally:
        workspace.close()
    _emit(
        args,
        "workspace create",
        data,
        [
            f"Workspace created at {path}",
            f"Name: {chart.name}",
            f"Currency: {chart.currency.code} | Model version: {chart.model_version}",
            f"Accounts: {len(chart.accounts)} | Periods: {len(chart.periods)}",
        ],
    )
    return 0


def _cmd_workspace_list(args: argparse.Namespace) -> int:
    """List workspace directories under a root."""
    root = Path(args.root).expanduser()
    found: list[str] = []
    if root.is_dir():
        for entry in sorted(root.iterdir()):
            if entry.is_dir() and (entry / "workspace.db").exists():
                found.append(str(entry.relative_to(root)))
    _emit(
        args,
        "workspace list",
        {"root": str(root), "workspaces": found},
        [*found] if found else ["No workspaces found."],
    )
    return 0


def _workspace_summary(workspace: Workspace) -> dict[str, Any]:
    """Return the configuration and counts of an open workspace."""
    reader = WorkspaceReader(workspace)
    config = reader.workspace_config()
    return {
        "name": config.name,
        "currency": config.currency.code,
        "currency_exponent": config.currency.exponent,
        "fiscal_year_start_month": config.fiscal_year_start_month,
        "model_version": config.model_version,
        "created_at": config.created_at,
        "schema_version": read_schema_version(workspace.connection),
        "accounts": [account.code for account in reader.accounts()],
        "periods": [period.id for period in reader.periods()],
        "batches": [
            {"id": batch.id, "kind": batch.kind, "rows": batch.row_count}
            for batch in reader.import_batches()
        ],
        "snapshots": [
            {
                "id": header.id,
                "model_version": header.model_version,
                "state_digest": header.state_digest,
                "created_at": header.created_at,
            }
            for header in reader.snapshots()
        ],
    }


def _cmd_workspace_show(args: argparse.Namespace) -> int:
    """Show workspace configuration, datasets and snapshots."""
    with _open(args) as workspace:
        data = _workspace_summary(workspace)
    _emit(
        args,
        "workspace show",
        data,
        [
            f"Workspace: {data['name']} ({data['currency']})",
            f"Model version: {data['model_version']} | Schema version: {data['schema_version']}",
            f"Accounts: {len(data['accounts'])} | Periods: {len(data['periods'])}",
            f"Import batches: {len(data['batches'])} | Snapshots: {len(data['snapshots'])}",
            *[
                f"  batch {batch['id']} ({batch['kind']}, {batch['rows']} rows)"
                for batch in data["batches"]
            ],
            *[
                f"  snapshot {snapshot['id']} ({snapshot['model_version']})"
                for snapshot in data["snapshots"]
            ],
        ],
    )
    return 0


def _cmd_workspace_validate(args: argparse.Namespace) -> int:
    """Validate schema compatibility and every stored snapshot artefact."""
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        config = reader.workspace_config()
        problems: list[str] = []
        if read_schema_version(workspace.connection) != CURRENT_SCHEMA_VERSION:
            problems.append("workspace schema version is not current")
        if args.model_version is not None and config.model_version != args.model_version:
            problems.append(
                f"workspace model version {config.model_version!r} differs from "
                f"the expected {args.model_version!r}"
            )
        checked = 0
        for header in reader.snapshots():
            checked += 1
            try:
                reader.verify_snapshot(header.id)
            except DataError as error:
                problems.append(f"snapshot {header.id}: {error}")
        data = {
            "ok": not problems,
            "schema_version": read_schema_version(workspace.connection),
            "model_version": config.model_version,
            "snapshots_checked": checked,
            "problems": problems,
        }
    _emit(
        args,
        "workspace validate",
        data,
        [("OK" if data["ok"] else "INVALID"), *problems],
    )
    return 0 if data["ok"] else 1


# -- imports ---------------------------------------------------------------


def _cmd_import(args: argparse.Namespace) -> int:
    """Import one CSV or XLSX source through the normal pipeline."""
    expected = "actual" if args.command == "import actuals" else "budget"
    mapping = load_mapping(Path(args.mapping))
    if mapping.kind != expected:
        raise UsageError(
            f"mapping declares kind {mapping.kind!r} but the command imports {expected!r} data"
        )
    source = Path(args.file)
    if not source.is_file():
        raise UsageError(f"source file {source} does not exist")
    sha = _file_sha256(source)
    batch_id = args.batch_id or f"{expected}-{sha[:12]}"
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        writer = WorkspaceWriter(workspace)
        outcome = import_source(
            reader,
            writer,
            source,
            mapping,
            batch_id=batch_id,
            actor=args.actor,
            now=args.now,
        )
        summary = outcome.report.summary()
        data = {
            "batch_id": None if outcome.batch is None else outcome.batch.id,
            "committed": outcome.committed,
            "rows_written": outcome.rows_written,
            "source_sha256": sha,
            "mapping_digest": mapping.digest(),
            "quality": {str(key): value for key, value in summary.items()},
        }
    lines = [
        f"Batch: {data['batch_id'] or 'not committed'}",
        f"Rows written: {data['rows_written']}",
        f"Quality: {summary['accepted']} accepted, {summary['warning']} warning, "
        f"{summary['blocked']} blocked of {summary['rows_read']} read",
    ]
    _emit(args, args.command, data, lines)
    return 0 if outcome.committed else 1


def _cmd_validate_batch(args: argparse.Namespace) -> int:
    """Show the stored dispositions of one import batch."""
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        batch = reader.batch(args.batch)
        if batch is None:
            raise ValidationFailure(f"unknown import batch {args.batch!r}")
        rows = reader.import_rows(batch.id)
        data = {
            "batch_id": batch.id,
            "kind": batch.kind,
            "source_sha256": batch.source_sha256,
            "mapping_digest": batch.mapping_digest,
            "rows": len(rows),
            "accepted": sum(1 for row in rows if row.row_status == "accepted"),
            "warning": sum(1 for row in rows if row.row_status == "warning"),
            "blocked": sum(1 for row in rows if row.row_status == "blocked"),
        }
    _emit(
        args,
        "validate",
        data,
        [
            f"Batch {data['batch_id']} ({data['kind']}): {data['rows']} stored rows",
            f"Accepted {data['accepted']} | Warning {data['warning']} | Blocked {data['blocked']}",
            f"Source SHA-256: {data['source_sha256']}",
        ],
    )
    return 0


# -- computation -----------------------------------------------------------


def _cmd_compute(args: argparse.Namespace) -> int:
    """Compute one period and persist its snapshot."""
    with _open(args) as workspace:
        computed = compute_period(
            workspace,
            period=args.period,
            dataset_batches=_selection(args),
            actor=args.actor,
            now=args.now,
            snapshot_id=args.snapshot_id,
            actual_label=args.actual_label,
            comparison_basis=args.comparison_basis,
            contribution_account=args.contribution_account,
        )
    data = {
        "snapshot_id": computed.snapshot_id,
        "created": computed.created,
        "state_digest": computed.storage_digest,
        "kernel_digest": computed.kernel_digest,
        "input_digest": computed.input_digest,
        "model_version": computed.snapshot.model_version,
        "cells": len(computed.cells),
    }
    _emit(
        args,
        "compute",
        data,
        [
            f"Snapshot: {data['snapshot_id']} ({'created' if data['created'] else 'reused'})",
            f"Cells: {data['cells']} | Model version: {data['model_version']}",
            f"State digest: {data['state_digest']}",
            f"Input digest: {data['input_digest']}",
        ],
    )
    return 0


def _statement(args: argparse.Namespace, workspace: Workspace) -> tuple[Snapshot, PnlStatement]:
    """Build the kernel statement for the explicit selection."""
    reader = WorkspaceReader(workspace)
    snapshot = snapshot_from_reader(reader, dataset_batches=_selection(args))
    return snapshot, pnl_lines(snapshot, args.period)


def _snapshot(args: argparse.Namespace, workspace: Workspace) -> Snapshot:
    """Build the kernel snapshot for the explicit selection."""
    reader = WorkspaceReader(workspace)
    return snapshot_from_reader(reader, dataset_batches=_selection(args))


def _opt_money(value: Money | None) -> str | None:
    """Serialise an optional amount as a canonical decimal string."""
    return None if value is None else canonical_decimal(value.amount)


def _cmd_advanced(args: argparse.Namespace) -> int:
    """Run one B14 advanced-FP&A command (aggregate, margin, mix, scenario)."""
    with _open(args) as workspace:
        snapshot = _snapshot(args, workspace)
        command = args.advanced_command
        if command == "aggregate":
            result = aggregate_metric(
                snapshot,
                metric=args.metric,
                periods=period_window(args.start, args.end),
                comparison_label=args.basis,
            )
            data = {
                "metric": result.metric,
                "metric_identity": result.metric_identity,
                "status": result.status.value,
                "window": [result.window_start, result.window_end],
                "actual": _opt_money(result.actual),
                "comparison": _opt_money(result.comparison),
                "variance": _opt_money(result.variance),
                "variance_pct_presented": (
                    None
                    if result.variance_pct_presented is None
                    else canonical_decimal(result.variance_pct_presented)
                ),
                "favourability": result.favourability,
                "missing_reason": result.missing_reason,
                "missing_actual_periods": list(result.missing_actual_periods),
                "missing_comparison_periods": list(result.missing_comparison_periods),
                "periods": list(result.periods),
            }
            _emit(
                args,
                "advanced.aggregate",
                data,
                [
                    f"Aggregate {result.metric} {result.window_start}..{result.window_end}: "
                    f"{result.status.value}",
                    f"  actual={data['actual'] or 'n/a'} comparison={data['comparison'] or 'n/a'} "
                    f"variance={data['variance'] or 'n/a'}",
                ],
            )
            return 0
        if command == "margin":
            margin = aggregate_margin(
                snapshot,
                kind=args.kind,
                periods=period_window(args.start, args.end),
                comparison_label=args.basis,
            )
            data = {
                "kind": margin.kind,
                "metric_identity": margin.metric_identity,
                "status": margin.status.value,
                "actual_ratio": (
                    None if margin.actual_ratio is None else canonical_decimal(margin.actual_ratio)
                ),
                "comparison_ratio": (
                    None
                    if margin.comparison_ratio is None
                    else canonical_decimal(margin.comparison_ratio)
                ),
                "difference_presented": (
                    None
                    if margin.difference_presented is None
                    else canonical_decimal(margin.difference_presented)
                ),
                "missing_reason": margin.missing_reason,
            }
            _emit(
                args,
                "advanced.margin",
                data,
                [
                    f"{margin.kind} {margin.window_start}..{margin.window_end}: "
                    f"{margin.status.value}",
                    f"  actual={data['actual_ratio'] or 'n/a'} "
                    f"comparison={data['comparison_ratio'] or 'n/a'} "
                    f"difference={data['difference_presented'] or 'n/a'}",
                ],
            )
            return 0
        if command == "mix":
            codes = tuple(part.strip() for part in args.accounts.split(",") if part.strip())
            mix = mix_analysis(snapshot, period=args.period, accounts=codes)
            data = {
                "metric_identity": mix.metric_identity,
                "status": mix.status.value,
                "total_variance": _opt_money(mix.total_variance),
                "rate_variance": _opt_money(mix.rate_variance),
                "volume_variance": _opt_money(mix.volume_variance),
                "mix_variance": _opt_money(mix.mix_variance),
                "unexplained": _opt_money(mix.unexplained),
                "missing_reason": mix.missing_reason,
                "group": list(mix.group),
            }
            _emit(
                args,
                "advanced.mix",
                data,
                [
                    f"Mix {mix.period_id} {mix.status.value}:",
                    f"  rate={data['rate_variance'] or 'n/a'}",
                    f"  volume={data['volume_variance'] or 'n/a'}",
                    f"  mix={data['mix_variance'] or 'n/a'}",
                ],
            )
            return 0
        if command == "scenario":
            comparison = compare_datasets(
                snapshot,
                left_label=args.left_label,
                right_label=args.right_label,
                periods=period_window(args.start, args.end),
            )
            data = {
                "left_label": comparison.left_label,
                "right_label": comparison.right_label,
                "status": comparison.status.value,
                "total_difference": (
                    None
                    if comparison.total_difference is None
                    else canonical_decimal(comparison.total_difference.amount)
                ),
                "missing_periods": list(comparison.missing_periods),
                "periods": list(comparison.periods),
            }
            _emit(
                args,
                "advanced.scenario",
                data,
                [
                    f"Scenario {comparison.left_label} vs {comparison.right_label}: "
                    f"{comparison.status.value}",
                    f"  total difference={data['total_difference'] or 'n/a'}",
                ],
            )
            return 0
    raise UsageError(f"unknown advanced command {command!r}")


def _cmd_forecast(args: argparse.Namespace) -> int:
    """Run a deterministic driver-based forecast from an assumptions file."""
    assumptions_payload = json.loads(Path(args.assumptions).read_text(encoding="utf-8"))
    if not isinstance(assumptions_payload, list):
        raise UsageError("the assumptions file must contain a JSON list")
    assumptions = tuple(
        ForecastAssumption(
            account_id=str(item["account"]),
            quantity_factor=Decimal(str(item["quantity_factor"])),
            rate_factor=Decimal(str(item["rate_factor"])),
        )
        for item in assumptions_payload
        if isinstance(item, dict)
    )
    with _open(args) as workspace:
        snapshot = _snapshot(args, workspace)
        result = driver_forecast(
            snapshot,
            target_period=args.target,
            base_period=args.base,
            base_dataset=args.base_dataset,
            assumptions=assumptions,
            scenario_id=args.scenario,
            scenario_version=args.version,
        )
        data = {
            "scenario_id": result.scenario_id,
            "scenario_version": result.scenario_version,
            "kind": result.kind,
            "status": result.status.value,
            "target_period": result.target_period,
            "base_period": result.base_period,
            "base_dataset": result.base_dataset,
            "total_base": (
                None if result.total_base is None else canonical_decimal(result.total_base.amount)
            ),
            "total_forecast": (
                None
                if result.total_forecast is None
                else canonical_decimal(result.total_forecast.amount)
            ),
            "missing_accounts": list(result.missing_accounts),
        }
        _emit(
            args,
            "advanced.forecast",
            data,
            [
                f"Forecast {result.scenario_id} v{result.scenario_version} "
                f"{result.target_period}: {result.status.value}",
                f"  base={data['total_base'] or 'n/a'} forecast={data['total_forecast'] or 'n/a'}",
            ],
        )
        return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    """Run deterministic audit controls and optionally export the evidence pack."""
    with _open(args) as workspace:
        snapshot = _snapshot(args, workspace)
        report = run_controls(
            snapshot,
            snapshot_id=args.snapshot_id,
            periods=period_window(args.start, args.end),
            required_dimension=args.dimension,
        )
        if args.advanced_command == "export":
            markdown = evidence_pack_markdown(report, snapshot)
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(markdown, encoding="utf-8", newline="\n")
            _emit(
                args,
                "audit.export",
                {
                    "snapshot_id": report.snapshot_id,
                    "input_digest": report.input_digest,
                    "out": str(Path(args.out).name),
                    "findings": len(report.findings),
                },
                [f"Audit evidence pack written to {Path(args.out).name}"],
            )
            return 0
        data = {
            "snapshot_id": report.snapshot_id,
            "input_digest": report.input_digest,
            "counts": report.counts,
            "limitations": report.limitations,
            "controls": [
                {
                    "control_id": control.definition.control_id,
                    "version": control.definition.version,
                    "status": control.status.value,
                    "evaluated": control.evaluated,
                    "findings": [
                        {
                            "finding_id": finding.finding_id,
                            "period": finding.period_id,
                            "account_code": finding.account_code,
                            "classification": finding.classification.value,
                            "observed": finding.observed,
                            "expected": finding.expected,
                            "reason": finding.reason,
                            "evidence_row_ids": list(finding.evidence_row_ids),
                        }
                        for finding in control.findings
                    ],
                }
                for control in report.controls
            ],
        }
        lines = [f"Audit controls {report.snapshot_id}: {report.counts}"]
        for control in report.controls:
            lines.append(f"  {control.definition.control_id} {control.status.value}")
            for finding in control.findings:
                lines.append(f"    - {finding.period_id} {finding.reason}")
        _emit(args, "audit.controls", data, lines)
        return 0


def _cmd_audit_persist(args: argparse.Namespace) -> int:
    """Persist one deterministic control run and its immutable findings."""
    from finagentos.app.audit_service import control_set_version, persist_report

    with _open(args) as workspace:
        writer = WorkspaceWriter(workspace)
        snapshot = _snapshot(args, workspace)
        report = run_controls(
            snapshot,
            snapshot_id=args.snapshot_id,
            periods=period_window(args.start, args.end),
            required_dimension=args.dimension,
        )
        run = persist_report(
            writer,
            report,
            workspace_id=workspace.root.name,
            dimension=args.dimension,
            now=args.now,
        )
        payload = {
            "run_id": run,
            "snapshot_id": report.snapshot_id,
            "findings": len(report.findings),
            "counts": report.counts,
            "control_set_version": control_set_version(),
        }
    _emit(
        args,
        "audit.persist",
        payload,
        [f"Run: {run}", f"Findings: {len(report.findings)}"],
    )
    return 0


def _cmd_audit_review(args: argparse.Namespace) -> int:
    """Append one authorised human review action to a stored finding."""
    from finagentos.app.audit_service import (
        current_state,
        finding_reviews,
        record_review,
    )

    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        writer = WorkspaceWriter(workspace)
        record = reader.audit_finding(args.finding)
        if record is None:
            raise ValidationFailure(f"unknown audit finding {args.finding!r}")
        allowed = tuple(sorted({header.id for header in reader.snapshots()}))
        existing = reader.audit_reviews(args.finding)
        review_id = record_review(
            writer,
            finding_id=args.finding,
            finding_snapshot_id=record.snapshot_id,
            allowed_snapshot_ids=allowed,
            existing=existing,
            decision=args.decision,
            reason=args.reason,
            reviewer=args.reviewer,
            now=args.now,
        )
        history = reader.audit_reviews(args.finding)
        payload = {
            "review_id": review_id,
            "finding_id": args.finding,
            "review_state": current_state(history).value,
            "control_status": record.status,
            "review_history": [item.to_json() for item in finding_reviews(history)],
            "note": (
                "The deterministic control outcome is unchanged; a resolved review "
                "is not a passed control."
            ),
        }
    _emit(
        args,
        "audit.review",
        payload,
        [f"Finding {args.finding}: {payload['review_state']} (control: {record.status})"],
    )
    return 0


def _cmd_budget_export(args: argparse.Namespace) -> int:
    """Export the FR-19 budget/variance workbook for a persisted snapshot."""
    from finagentos.kernel.snapshot import snapshot_from_reader
    from finagentos.report.budget_workbook import export_budget_workbook

    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        header = reader.snapshot(args.snapshot_id)
        if header is None:
            raise ValidationFailure(f"unknown snapshot {args.snapshot_id!r}")
        reader.verify_snapshot(args.snapshot_id)
        manifest = json.loads(header.manifest_json)
        datasets = (manifest.get("input") or {}).get("datasets")
        if not isinstance(datasets, dict) or not datasets:
            raise ValidationFailure("the snapshot does not record its datasets")
        snapshot = snapshot_from_reader(reader, dataset_batches=datasets)
        periods = period_window(args.start, args.end)
        summary = export_budget_workbook(
            snapshot,
            periods=periods,
            workspace_id=workspace.root.name,
            snapshot_id=args.snapshot_id,
            output=Path(args.out),
            state_digest=header.state_digest,
        )
    _emit(
        args,
        "budget-export",
        summary,
        [
            f"Workbook: {summary['path']}",
            f"Rows: {summary['rows']}",
            f"Window: {periods[0]}..{periods[-1]}",
        ],
    )
    return 0


def _cmd_budget_import(args: argparse.Namespace) -> int:
    """Validate a budget workbook and import its proposed rows as a new dataset."""
    from finagentos.ingest.mapping import load_mapping
    from finagentos.ingest.pipeline import import_source
    from finagentos.report.budget_workbook import read_budget_workbook, write_budget_csv

    source = Path(args.file)
    if not source.is_file():
        raise UsageError(f"workbook {source} does not exist")
    mapping = load_mapping(Path(args.mapping))
    if mapping.kind != "budget":
        raise UsageError("the mapping must declare budget data")
    periods = period_window(args.start, args.end)
    csv_path = Path(args.csv_out) if args.csv_out else source.with_suffix(".budget.csv")
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        writer = WorkspaceWriter(workspace)
        header = reader.snapshot(args.snapshot_id)
        if header is None:
            raise ValidationFailure(f"unknown snapshot {args.snapshot_id!r}")
        reader.verify_snapshot(args.snapshot_id)
        accounts = reader.accounts()
        config = reader.workspace_config()
        proposal = read_budget_workbook(
            source,
            workspace_id=workspace.root.name,
            snapshot_id=args.snapshot_id,
            currency=config.currency.code,
            account_codes=[account.code for account in accounts],
            leaf_accounts=[account.code for account in accounts if not account.derived],
            derived_accounts=[account.code for account in accounts if account.derived],
            allowed_periods=periods,
            exponent=config.currency.exponent,
        )
        write_budget_csv(proposal, csv_path)
        batch_id = args.batch_id or f"budget-excel-{_file_sha256(source)[:12]}"
        outcome = import_source(
            reader,
            writer,
            csv_path,
            mapping,
            batch_id=batch_id,
            actor=args.actor,
            now=args.now,
        )
        payload = {
            "proposal": {
                "workspace_id": proposal.workspace_id,
                "snapshot_id": proposal.snapshot_id,
                "row_count": len(proposal.rows),
                "periods": list(proposal.periods),
            },
            "csv_path": str(csv_path),
            "batch_id": None if outcome.batch is None else outcome.batch.id,
            "committed": outcome.committed,
            "rows_written": outcome.rows_written,
            "quality": {str(key): value for key, value in outcome.report.summary().items()},
            "limitations": proposal.to_json()["limitations"],
        }
    _emit(
        args,
        "budget-import",
        payload,
        [
            f"Proposed rows: {len(proposal.rows)}",
            f"Batch: {payload['batch_id'] or 'not committed'}",
            f"Rows written: {payload['rows_written']}",
        ],
    )
    return 0 if outcome.committed else 1


def _cmd_pnl(args: argparse.Namespace) -> int:
    """Print the P&L statement of one period."""
    with _open(args) as workspace:
        snapshot, statement = _statement(args, workspace)
        rows = [
            {
                "line": line.account_name,
                "type": line.account_type,
                "kind": line.kind.value,
                "actual": None if line.actual is None else canonical_decimal(line.actual.amount),
                "budget": None if line.budget is None else canonical_decimal(line.budget.amount),
            }
            for line in statement.lines
        ]
        data = {"period": args.period, "currency": snapshot.currency.code, "rows": rows}
    _emit(
        args,
        "pnl",
        data,
        [
            f"P&L {args.period} ({snapshot.currency.code})",
            *[
                f"{row['line']:<34} {row['actual'] or 'n/a':>14} {row['budget'] or 'n/a':>14}"
                for row in rows
            ],
        ],
    )
    return 0


def _variance_pct_text(row: dict[str, Any], line: VarianceLine) -> str:
    """Render the variance percentage column without recomputing it."""
    if row["variance_pct"] is None:
        return "n/a"
    return format_percentage(line.variance_pct)


def _cmd_variance(args: argparse.Namespace) -> int:
    """Print the budget-vs-actual variance table."""
    with _open(args) as workspace:
        snapshot, statement = _statement(args, workspace)
        lines = variance_lines(snapshot, args.period, statement)
        rows = [
            {
                "line": line.account_name,
                "account": line.account_code,
                "actual": None if line.actual is None else canonical_decimal(line.actual.amount),
                "budget": None if line.budget is None else canonical_decimal(line.budget.amount),
                "variance": None
                if line.variance is None
                else canonical_decimal(line.variance.amount),
                "variance_pct": None
                if line.variance_pct is None
                else canonical_decimal(line.variance_pct),
                "direction": "n/a" if line.favourability is None else line.favourability.value,
                "reason": line.missing_reason
                if line.missing_reason
                else ("zero_budget" if line.zero_budget else None),
            }
            for line in lines
        ]
        data = {"period": args.period, "currency": snapshot.currency.code, "rows": rows}
    _emit(
        args,
        "variance",
        data,
        [
            f"Variance {args.period} ({snapshot.currency.code})",
            *[
                f"{row['line']:<30} {row['variance'] or 'n/a':>14} "
                f"{_variance_pct_text(row, line):>10} "
                f"{row['direction']}"
                for row, line in zip(rows, lines, strict=True)
            ],
        ],
    )
    return 0


def _cmd_drivers(args: argparse.Namespace) -> int:
    """Print the contribution ranking, a decomposition or drill-through rows."""
    with _open(args) as workspace:
        snapshot, _statement_obj = _statement(args, workspace)
        exponent = snapshot.currency.exponent
        data: dict[str, Any]
        text: list[str]
        if args.drivers_command == "ranking":
            ranking = contributions(
                snapshot,
                args.period,
                args.account,
                materiality_threshold=None
                if args.materiality is None
                else parse_money(args.materiality, snapshot.currency),
            )
            rows = [
                {
                    "rank": row.rank,
                    "contribution_id": row.contribution_id,
                    "account": row.account_id,
                    "name": row.account_name,
                    "signed_impact": canonical_decimal(row.signed_contribution.amount),
                    "favourability": row.favourability.value,
                    "is_other": row.is_other,
                    "evidence_rows": [item.row_id for item in row.evidence],
                }
                for row in ranking.rows
            ]
            data = {
                "status": ranking.status.value,
                "reason": ranking.missing_reason,
                "materiality_threshold": None
                if ranking.materiality_threshold is None
                else canonical_decimal(ranking.materiality_threshold.amount),
                "rounding_residual": None
                if ranking.rounding_residual is None
                else canonical_decimal(ranking.rounding_residual.amount),
                "rows": rows,
            }
            text = [
                f"Contribution ranking {args.period} / {args.account}",
                *[
                    f"{row['rank'] if row['rank'] is not None else '-':>3} "
                    f"{row['name']:<30} {row['signed_impact']:>14} {row['favourability']}"
                    for row in rows
                ],
            ]
        elif args.drivers_command == "decomposition":
            item = decompose(snapshot, args.period, args.account)
            data = {
                "account": item.account_code,
                "has_drivers": item.has_drivers,
                "total": None
                if item.total_variance is None
                else canonical_decimal(item.total_variance.amount),
                "rate": None
                if item.rate_variance is None
                else canonical_decimal(item.rate_variance.amount),
                "volume": None
                if item.volume_variance is None
                else canonical_decimal(item.volume_variance.amount),
                "unexplained": None
                if item.unexplained is None
                else canonical_decimal(item.unexplained.amount),
                "rounding_residual": None
                if item.rounding_residual is None
                else canonical_decimal(item.rounding_residual.amount),
                "unit": item.unit,
                "reason": item.missing_reason,
            }
            text = [
                f"Decomposition {args.period} / {args.account}",
                f"Total: {_money(item.total_variance, exponent)} | "
                f"Rate: {_money(item.rate_variance, exponent)} | "
                f"Volume: {_money(item.volume_variance, exponent)} | "
                f"Unexplained: {_money(item.unexplained, exponent)}",
            ]
        else:
            ranking = contributions(snapshot, args.period, args.account)
            row = drill_through(ranking, args.contribution)
            data = {
                "contribution": row.contribution_id,
                "account": row.account_id,
                "evidence": [
                    {
                        "dataset": item.dataset_label,
                        "row_id": item.row_id,
                        "amount": canonical_decimal(item.amount.amount),
                        "dimensions": item.dimension_map,
                    }
                    for item in row.evidence
                ],
            }
            text = [
                f"Contribution {row.contribution_id}",
                *[
                    f"{item.row_id} {item.dataset_label} {item.amount.amount!s:>12} "
                    f"{item.dimension_map}"
                    for item in row.evidence
                ],
            ]
    _emit(args, f"drivers {args.drivers_command}", data, text)
    return 0


def _cmd_data_quality(args: argparse.Namespace) -> int:
    """Print the storage-derived data-quality summary."""
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        rows = data_quality_from_reader(reader, _selection(args), period=args.period)
        data = {
            "period": args.period,
            "datasets": [
                {
                    "dataset": row.dataset_label,
                    "rows_read": row.rows_read,
                    "accepted": row.accepted,
                    "warning": row.warning,
                    "blocked": row.blocked,
                    "status": row.status,
                    "source_counts_available": row.source_counts_available,
                    "missing_dimensions": row.missing_dimensions,
                    "missing_periods": list(row.missing_periods),
                    "findings": [[code, count] for code, count in row.finding_counts],
                    "notes": list(row.notes),
                }
                for row in rows
            ],
        }
    _emit(
        args,
        "data-quality",
        data,
        [
            f"Data quality {args.period}",
            *[
                f"{item['dataset']}: {item['rows_read']} rows, {item['accepted']} accepted, "
                f"{item['warning']} warning, {item['blocked']} blocked ({item['status']})"
                for item in data["datasets"]
            ],
        ],
    )
    return 0


# -- verification ----------------------------------------------------------


def _cmd_verify_claims(args: argparse.Namespace) -> int:
    """Verify structured claim payloads against a persisted snapshot."""
    payloads = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if isinstance(payloads, dict):
        payloads = [payloads]
    if not isinstance(payloads, list):
        raise UsageError("claims input must be a JSON object or list of claim objects")
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        if reader.snapshot(args.snapshot) is None:
            raise ValidationFailure(f"unknown snapshot {args.snapshot!r}")
        pack = fact_pack_from_snapshot(reader, args.snapshot)
        result = verify_claim_payloads_authenticated(
            payloads, pack, registry_version=REGISTRY_VERSION
        )
        recorded = False
        claims: list[FinancialClaim] = []
        if args.record and len(result.verdicts) == len(payloads):
            try:
                claims = [
                    payload if isinstance(payload, FinancialClaim) else parse_claim(payload)
                    for payload in payloads
                ]
                if len(claims) == len(payloads):
                    ClaimLedger(workspace).record_verification(
                        claims,
                        result,
                        actor=args.actor,
                        now=args.now,
                    )
                    recorded = True
            except Exception:
                recorded = False
        data: dict[str, Any] = {
            "snapshot_id": result.snapshot_id,
            "fact_pack_digest": result.fact_pack_digest,
            "verified": result.verified_count,
            "recorded": recorded,
            "verdicts": [
                {
                    "claim_id": verdict.claim_id,
                    "status": verdict.status.value,
                    "reasons": [reason.value for reason in verdict.reasons],
                }
                for verdict in result.verdicts
            ],
        }
    lines = [
        f"Verified {data['verified']} of {len(data['verdicts'])} claim(s) "
        f"against {data['snapshot_id']}",
        *[
            f"{verdict['claim_id']}: {verdict['status']}"
            + (f" ({', '.join(verdict['reasons'])})" if verdict["reasons"] else "")
            for verdict in data["verdicts"]
        ],
    ]
    _emit(args, "verify claims", data, lines)
    failed = any(
        verdict.status in (ClaimStatus.UNSUPPORTED, ClaimStatus.UNVERIFIABLE)
        for verdict in result.verdicts
    )
    return 2 if args.strict and failed else 0


def _cmd_verify_recompute(args: argparse.Namespace) -> int:
    """Independently recompute a persisted snapshot."""
    with _open(args) as workspace:
        result = recompute_snapshot(workspace, args.snapshot)
    data = {
        "snapshot_id": result.snapshot_id,
        "status": result.status.value,
        "matches": result.matches,
        "stored_digest": result.stored_digest,
        "recomputed_digest": result.recomputed_digest,
        "model_version": result.model_version,
        "differences": [
            {
                "cell_key": difference.cell_key,
                "stored": difference.stored,
                "recomputed": difference.recomputed,
            }
            for difference in result.differences
        ],
        "detail": result.detail,
    }
    lines = [
        f"Recomputation {result.snapshot_id}: {result.status.value}",
        f"Stored digest: {result.stored_digest}",
        f"Recomputed digest: {result.recomputed_digest or 'n/a'}",
    ]
    if result.detail:
        lines.append(result.detail)
    for difference in result.differences[:20]:
        lines.append(
            f"  {difference.cell_key}: stored {difference.stored or 'n/a'}, "
            f"recomputed {difference.recomputed or 'n/a'}"
        )
    _emit(args, "verify recompute", data, lines)
    return 0 if result.status is RecomputeStatus.MATCH else 1


def _cmd_review(args: argparse.Namespace) -> int:
    """Record an annotation or rejection; never a verification."""
    decision = (
        ReviewDecision.ANNOTATE if args.review_command == "annotate" else ReviewDecision.REJECT
    )
    with _open(args) as workspace:
        ledger = ClaimLedger(workspace)
        entry = ledger.record_review(
            args.claim,
            decision,
            args.reason,
            review_id=f"review-{args.claim}-{len(ledger.entry(args.claim).reviews) + 1}",
            reviewer=args.reviewer,
            actor=args.actor,
            now=args.now,
        )
    data = {
        "claim_id": entry.claim.claim_id,
        "decision": decision.value,
        "status": entry.effective_status.value,
        "original_status": entry.original_verdict.status.value,
    }
    _emit(
        args,
        f"review {args.review_command}",
        data,
        [
            f"Claim {data['claim_id']}: {data['original_status']} -> {data['status']}",
            "Reviewer actions never produce a verified status.",
        ],
    )
    return 0


# -- export ----------------------------------------------------------------


def _csv_payloads(report: ManagementReport) -> dict[str, str]:
    """Return the three documented CSV exports of one report."""
    return {
        "variance.csv": render_variance_csv(report),
        "claim-ledger.csv": render_claim_ledger_csv(
            report.appendix, template_id=report.metadata.template_id
        ),
        "data-quality.csv": render_data_quality_csv(report),
    }


def _cmd_export(args: argparse.Namespace) -> int:
    """Generate a management report in HTML, Markdown or CSV."""
    out = Path(args.out).expanduser()
    if out.exists() and not out.is_dir():
        raise UsageError(f"output path {out} is not a directory")
    with _open(args) as workspace:
        reader = WorkspaceReader(workspace)
        if reader.snapshot(args.snapshot) is None:
            raise ValidationFailure(f"unknown snapshot {args.snapshot!r}")
        pack = fact_pack_from_snapshot(reader, args.snapshot)
        selection = _selection(args)
        snapshot = snapshot_from_reader(reader, dataset_batches=selection)
        entries = tuple(
            entry
            for entry in ClaimLedger(workspace).entries()
            if entry.original_verdict.snapshot_id == args.snapshot
        )
        quality = data_quality_from_reader(reader, selection, period=args.period)
        report = build_management_report(
            snapshot,
            period=args.period,
            registry_version=REGISTRY_VERSION,
            fact_pack=pack,
            ledger_entries=entries,
            data_quality_rows=quality,
            title=args.title,
            snapshot_id=args.snapshot,
        )
        out.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        if args.export_format == "html":
            path = out / "management-report.html"
            path.write_text(render_html(report), encoding="utf-8", newline="\n")
            written.append(str(path))
        elif args.export_format == "markdown":
            path = out / "management-report.md"
            path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
            written.append(str(path))
        elif args.export_format == "csv":
            for name, text in _csv_payloads(report).items():
                path = out / name
                path.write_text(text, encoding="utf-8", newline="\n")
                written.append(str(path))
        else:  # pragma: no cover - argparse restricts the choices
            raise UsageError(f"unsupported export format {args.export_format!r}")
    _emit(
        args,
        "export",
        {
            "snapshot_id": args.snapshot,
            "format": args.export_format,
            "verified_facts": report.summary.verified,
            "unsupported": report.summary.unsupported,
            "files": written,
        },
        [f"Wrote {path}" for path in written],
    )
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    """Run the deterministic synthetic demo."""
    root = Path(args.workspace).expanduser() if args.workspace else Path("finagentos-demo")
    result = run_demo(root, now=args.now)
    data = {
        "workspace": str(result.workspace_root),
        "snapshot_id": result.snapshot_id,
        "state_digest": result.state_digest,
        "cells": result.cell_count,
        "claims_verified": result.claims_verified,
        "claims_unsupported": result.claims_unsupported,
        "claims_unverifiable": result.claims_unverifiable,
        "recompute": result.recompute_status.value,
        "files": [
            str(result.html_path),
            str(result.markdown_path),
            str(result.variance_csv_path),
            str(result.ledger_csv_path),
            str(result.quality_csv_path),
        ],
    }
    _emit(
        args,
        "demo",
        data,
        [
            f"Demo workspace: {result.workspace_root}",
            f"Snapshot: {result.snapshot_id} | Cells: {result.cell_count}",
            f"Claims: {result.claims_verified} verified, {result.claims_unsupported} unsupported, "
            f"{result.claims_unverifiable} unverifiable",
            f"Recompute: {result.recompute_status.value}",
            f"HTML report: {result.html_path}",
            f"Markdown report: {result.markdown_path}",
            f"CSV exports: {result.variance_csv_path.parent}",
        ],
    )
    return 0


def _cmd_nordvik_workspace(args: argparse.Namespace) -> int:
    """Create the independent Nordvik acceptance workspace."""
    from finagentos.evaluation import nordvik

    root = Path(args.path).expanduser()
    result = nordvik.build_workspace(root, now=args.now)
    data = {
        "workspace": str(result.workspace),
        "snapshot_id": result.snapshot_id,
        "state_digest": result.state_digest,
        "dataset": "evaluation/dataset/v2/nordvik-2027-06.json",
        "currency": nordvik.CURRENCY.code,
        "period": nordvik.PERIOD,
        "cases": 20,
    }
    _emit(
        args,
        "nordvik-workspace",
        data,
        [
            f"Nordvik workspace: {result.workspace}",
            f"Snapshot: {result.snapshot_id}",
            f"Digest: {result.state_digest}",
            f"Currency {nordvik.CURRENCY.code} · period {nordvik.PERIOD} · 20 acceptance cases",
            "This workspace is synthetic and offline; it is not a second Northwind answer key.",
        ],
    )
    return 0


def _cmd_agent_demo(args: argparse.Namespace) -> int:
    """Run the deterministic offline agent demonstration."""
    result = run_agent_demo(Path(args.path), now=args.now)
    data = result.to_json()
    lines = [
        "FinAgentOS B10 offline agent demonstration",
        "Provider: scripted-fake (simulated; not a real LLM)",
        f"Workspace: {result.workspace_root}",
        f"Snapshot: {result.snapshot_id}",
        "",
    ]
    for scenario in result.scenarios:
        lines.append(f"Q [{scenario.key}] {scenario.question}")
        for name, arguments in scenario.tool_calls:
            lines.append(f"  tool: {name} {json.dumps(arguments, sort_keys=True)}")
        for summary in scenario.tool_summaries:
            lines.append(f"    {summary}")
        observations = scenario.to_json().get("kernel_observations")
        if isinstance(observations, list):
            for observation in observations:
                if isinstance(observation, str):
                    lines.append(f"    observed: {observation}")
        lines.append(f"  proposed claims: {', '.join(scenario.proposed_claims) or 'none'}")
        for fact in scenario.verified_facts:
            lines.append(f"  VERIFIED: {fact}")
        for claim_id, reasons in scenario.unsupported_claims:
            lines.append(f"  UNSUPPORTED: {claim_id} ({', '.join(reasons)})")
        for claim_id, reasons in scenario.rejected_claims:
            lines.append(f"  REJECTED: {claim_id} ({', '.join(reasons)})")
        lines.append(f"  final: {scenario.final_summary}")
        lines.append(
            f"  budget: {scenario.model_calls} model calls, "
            f"{scenario.tool_call_count} tool calls, "
            f"{scenario.charged_tokens} charged tokens, "
            f"{scenario.payload_bytes} payload bytes"
        )
        lines.append(f"  audit: {scenario.audit_run_id}")
        lines.append("")
    lines.append(f"Audit records: {result.audit_paths[0].parent}")
    _emit(args, "agent-demo", data, lines)
    return 0


def _cmd_eval_dataset(args: argparse.Namespace) -> int:
    """Validate a versioned evaluation dataset and report its contents."""
    from finagentos.evaluation.dataset import (
        canonical_dataset_digest,
        default_dataset_path,
        load_dataset,
    )

    repository_root = Path(__file__).resolve().parents[3]
    path = Path(args.dataset) if args.dataset else default_dataset_path(repository_root)
    dataset = load_dataset(path)
    categories: dict[str, int] = {}
    for scenario in dataset.scenarios:
        categories[scenario.category] = categories.get(scenario.category, 0) + 1
    data = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.dataset_version,
        "scenarios": len(dataset.scenarios),
        "required_facts": dataset.required_fact_total,
        "categories": dict(sorted(categories.items())),
        "digest": canonical_dataset_digest(dataset),
    }
    lines = [
        f"Dataset {dataset.dataset_id} v{dataset.dataset_version}",
        f"Scenarios: {len(dataset.scenarios)} | required facts: {dataset.required_fact_total}",
        "Categories: "
        + ", ".join(f"{name} ({count})" for name, count in sorted(categories.items())),
        f"Digest: {data['digest']}",
    ]
    _emit(args, "eval-dataset", data, lines)
    return 0


def _cmd_eval_offline(args: argparse.Namespace) -> int:
    """Run the dataset against deterministic offline fixtures (no model)."""
    from finagentos.demo import run_demo
    from finagentos.evaluation.dataset import default_dataset_path, load_dataset
    from finagentos.evaluation.fixtures import fixture_factory
    from finagentos.evaluation.harness import evaluate_dataset, write_evaluation

    repository_root = Path(__file__).resolve().parents[3]
    dataset_path = Path(args.dataset) if args.dataset else default_dataset_path(repository_root)
    dataset = load_dataset(dataset_path)
    output = Path(args.out).expanduser()
    workspace = Path(args.path).expanduser()

    demo = run_demo(workspace)
    outputs: dict[str, Any] = {}
    lines: list[str] = []
    for behaviour in ("oracle", "adversary"):
        if behaviour == "adversary":
            only = [
                scenario.scenario_id for scenario in dataset.scenarios if scenario.probe is not None
            ]
        else:
            # The honest baseline does not submit a known-false probe claim;
            # the adversarial subset is measured by its own fixture above.
            only = [
                scenario.scenario_id for scenario in dataset.scenarios if scenario.probe is None
            ]
        run = evaluate_dataset(
            dataset,
            root=workspace,
            snapshot_id=demo.snapshot_id,
            provider_factory=fixture_factory(behaviour),
            mode="offline-fixture",
            scenario_ids=only,
        )
        target = write_evaluation(run, output / f"{dataset.dataset_id}.{behaviour}.json")
        summary = run.summary
        outputs[behaviour] = {
            "mode": run.mode,
            "summary": summary,
            "result_path": str(target),
        }
        facts = summary["required_facts"]
        claim_counts = summary["claims"]
        coverage = facts.get("required_coverage_pooled") if isinstance(facts, dict) else None
        pass_rate = (
            claim_counts.get("verification_pass_rate_pooled")
            if isinstance(claim_counts, dict)
            else None
        )
        completed = summary["tasks_completed"]
        total = summary["scenarios"]
        lines.extend(
            [
                f"Fixture {behaviour}: {completed}/{total} complete",
                f"  required-fact coverage (pooled): {coverage}",
                f"  claim verification pass rate (pooled): {pass_rate}",
                f"  result: {target}",
            ]
        )
    data = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.dataset_version,
        "snapshot_id": demo.snapshot_id,
        "fixtures": outputs,
        "live_model_executed": False,
    }
    lines.append("No model was called: these are deterministic fixtures, not model results.")
    _emit(args, "eval-offline", data, lines)
    return 0


def _cmd_eval_run(args: argparse.Namespace) -> int:
    """Run the versioned benchmark suite (offline fixture, dry-run or live)."""
    from finagentos.agent.budget import BudgetLimits
    from finagentos.evaluation.commentary import assess_commentary
    from finagentos.evaluation.dataset import default_v2_dataset_path, load_dataset
    from finagentos.evaluation.fixtures import fixture_factory
    from finagentos.evaluation.gates import evaluate_gates
    from finagentos.evaluation.harness import ProviderFactory
    from finagentos.evaluation.intelligence import score_intelligence
    from finagentos.evaluation.report import build_report, write_reports
    from finagentos.evaluation.runner import (
        SuiteLimits,
        load_live_authorization,
        run_suite,
        select_scenarios,
        static_live_factory,
        validate_live_authorization,
    )

    repository_root = Path(__file__).resolve().parents[3]
    dataset_path = Path(args.dataset) if args.dataset else default_v2_dataset_path(repository_root)
    dataset = load_dataset(dataset_path)
    cases = select_scenarios(
        dataset,
        case_ids=args.case or None,
        categories=args.category or None,
        smoke=bool(args.smoke),
    )
    limits = BudgetLimits(
        max_model_calls=args.max_model_calls,
        max_tool_calls=args.max_tool_calls,
        max_tokens=args.max_tokens,
        max_wall_seconds=float(args.max_wall_seconds),
    )
    suite_limits = SuiteLimits(
        max_cases=args.suite_max_cases,
        max_model_calls=args.suite_max_model_calls,
        max_tool_calls=args.suite_max_tool_calls,
        max_tokens=args.suite_max_tokens,
        max_wall_seconds=float(args.suite_max_wall_seconds),
    )
    output = Path(args.out).expanduser()
    mode = args.mode

    if mode == "dry-run":
        result = run_suite(
            dataset,
            root=Path(args.path).expanduser() if args.path else Path(),
            snapshot_id=args.snapshot or "dry-run",
            cases=cases,
            mode=mode,
            output_dir=output,
            dry_run=True,
            limits=limits,
            suite_limits=suite_limits,
            run_label=args.run_label or "",
        )
        data = result.to_json()
        lines = [
            "Dry run: no model and no network.",
            f"Dataset {dataset.dataset_id} v{dataset.dataset_version}",
            f"Selected cases ({len(cases)}): " + ", ".join(case.scenario_id for case in cases),
            f"Per-case limits: model {limits.max_model_calls}, tools {limits.max_tool_calls}, "
            f"tokens {limits.max_tokens}, wall {limits.max_wall_seconds:g}s",
            f"Suite limits: cases {suite_limits.max_cases}, model calls "
            f"{suite_limits.max_model_calls}, tokens {suite_limits.max_tokens}",
            "No output was written.",
        ]
        _emit(args, "eval-run", data, lines)
        return 0

    root = Path(args.path).expanduser()
    snapshot_id = args.snapshot
    if args.create_demo:
        demo = run_demo(root)
        snapshot_id = demo.snapshot_id
    if not snapshot_id:
        raise UsageError(
            "pass --snapshot or --create-demo so the evaluation binds a trusted snapshot",
            code="E_EVAL_SNAPSHOT",
        )

    authorization_id: str | None = None
    authorized_egress = False
    provider_factory: ProviderFactory
    if mode == "offline-fixture":
        provider_factory = fixture_factory(args.fixture)
    elif mode == "live":
        if not args.confirm_live:
            raise UsageError(
                "live evaluation requires --confirm-live and an owner approval file",
                code="E_EVAL_LIVE_CONFIRMATION",
            )
        if not args.authorization:
            raise UsageError(
                "live evaluation requires --authorization <approval.json>",
                code="E_EVAL_LIVE_AUTHORIZATION",
            )
        from finagentos.agent.providers.configuration import build_live_provider, from_environment

        try:
            settings = from_environment()
        except ValueError as error:
            raise UsageError(str(error), code="E_EVAL_LIVE_CONFIGURATION") from error
        if settings is None:
            raise UsageError(
                "no live provider is configured in the environment",
                code="E_EVAL_LIVE_CONFIGURATION",
            )
        authorization = load_live_authorization(Path(args.authorization).expanduser())
        authorized_egress = settings.allow_external or settings.is_loopback
        validate_live_authorization(
            authorization,
            provider_id=settings.provider_id,
            endpoint_host=settings.endpoint_host,
            model=settings.model,
            dataset=dataset,
            snapshot_id=snapshot_id,
            cases=cases,
            limits=limits,
            suite_limits=suite_limits,
            authorized_egress=authorized_egress,
        )
        provider = build_live_provider(settings)
        provider_factory = static_live_factory(provider)
        authorization_id = authorization.approval_id
    else:
        raise UsageError(f"unsupported evaluation mode {mode!r}", code="E_EVAL_MODE")

    result = run_suite(
        dataset,
        root=root,
        snapshot_id=snapshot_id,
        cases=cases,
        mode=mode,
        output_dir=output,
        provider_factory=provider_factory,
        limits=limits,
        suite_limits=suite_limits,
        resume=bool(args.resume),
        authorized_egress=authorized_egress,
        authorization_id=authorization_id,
        run_label=args.run_label or "",
    )
    gates = evaluate_gates(
        dataset,
        list(result.scores),
        list(result.outcomes),
        authorized_egress=authorized_egress,
    )
    intelligence = score_intelligence(dataset, list(result.scores), list(result.outcomes))
    commentary = assess_commentary(list(result.outcomes))
    report = build_report(
        dataset,
        result,
        gates,
        intelligence,
        commentary,
        generated_at=result.finished_at,
    )
    paths = write_reports(report, output / "reports")
    data = {
        "suite": result.to_json(),
        "report": report,
        "reports": {key: str(value) for key, value in paths.items()},
    }
    overall = report["overall"]
    assert isinstance(overall, dict)
    lines = [
        f"Evaluation {result.suite_id} ({result.mode})",
        f"Cases: {len(result.records)} run, {len(result.skipped)} skipped",
        f"Financial intelligence score: {overall['intelligence_score_0_100']} / 100 "
        f"({overall['points_awarded']} of {overall['points_possible']} points)",
        f"Safety gates: {'PASS' if overall['safety_gates_passed'] else 'FAIL'}",
        f"Result directory: {output}",
        f"JSON report: {paths['json']}",
        f"CSV report: {paths['csv']}",
        f"Markdown report: {paths['markdown']}",
    ]
    if result.mode == "offline-fixture":
        lines.append("Offline fixture evaluation: these are not model results.")
    _emit(args, "eval-run", data, lines)
    return 0


def _cmd_agent_live(args: argparse.Namespace) -> int:
    """Run one owner-authorised live-provider question (explicit egress gate)."""
    from finagentos.agent.budget import BudgetLimits
    from finagentos.agent.providers.configuration import build_live_provider, from_environment
    from finagentos.agent.runtime import AgentRuntime
    from finagentos.agent.types import AgentQuestion, AgentRequest
    from finagentos.app.agent_service import (
        build_agent_session,
        open_agent_context,
        persist_agent_run,
    )

    if not args.confirm_live and not args.dry_run:
        raise UsageError(
            "pass --confirm-live after the owner approves the endpoint and data set",
            code="E_LIVE_CONFIRMATION",
        )
    if args.dry_run:
        return _agent_live_dry_run(args)
    try:
        settings = from_environment()
    except ValueError as error:
        raise UsageError(str(error), code="E_LIVE_CONFIGURATION") from error
    if settings is None:
        raise UsageError(
            "no live provider is configured in the environment", code="E_LIVE_CONFIGURATION"
        )

    root = Path(args.path).expanduser()
    try:
        provider = build_live_provider(settings)
    except ValueError as error:
        raise UsageError(str(error), code="E_LIVE_CONFIGURATION") from error

    limits = BudgetLimits(
        max_model_calls=settings.max_model_calls,
        max_tool_calls=settings.max_tool_calls,
        max_tokens=settings.max_tokens,
        max_wall_seconds=settings.max_wall_seconds,
    )
    timestamp = _live_timestamp(args.now)
    request_id = _live_identity("request-live")
    session_id = _live_identity("live")
    with open_agent_context(root, args.snapshot, period=args.period) as context:
        session = build_agent_session(
            context,
            session_id=session_id,
            provider_name=settings.provider_id,
            model_id=settings.model,
            external_egress_enabled=settings.allow_external,
            limits=limits,
        )
        run = AgentRuntime().run(
            AgentRequest(request_id, AgentQuestion(args.question)),
            session,
            context,
            provider,
            started_at=timestamp,
            finished_at=timestamp,
        )
    path = persist_agent_run(root, run, actor="cli", now=timestamp)
    audit = run.audit.to_json()
    raw_budget = audit.get("budget")
    budget: dict[str, Any] = raw_budget if isinstance(raw_budget, dict) else {}
    raw_attempts = audit.get("provider_attempts")
    attempts: list[Any] = raw_attempts if isinstance(raw_attempts, list) else []
    failure = next(
        (
            attempt
            for attempt in attempts
            if isinstance(attempt, dict) and attempt.get("outcome") == "error"
        ),
        None,
    )
    data = {
        "provider": settings.provider_id,
        "model": settings.model,
        "endpoint_host": settings.endpoint_host,
        "egress": "enabled" if settings.allow_external else "loopback-only",
        "snapshot_id": args.snapshot,
        "request_id": request_id,
        "run_id": run.audit.run_id,
        "started_at": timestamp,
        "finished_at": timestamp,
        "stop_reason": run.response.status.value,
        "financially_answered": run.response.financially_answered,
        "financially_complete": run.response.financially_complete,
        "answer_status": run.response.answer_status,
        "answer_kind": run.response.answer_kind.value,
        "response": run.response.to_json(),
        "budget": budget,
        "provider_attempts": attempts,
        "provider_failure": failure,
        "audit_path": str(path),
    }
    lines = [
        f"Live provider: {settings.provider_id} ({settings.endpoint_host})",
        f"Model: {settings.model}",
        f"Request: {request_id} | run: {run.audit.run_id}",
        f"Stop reason: {run.response.status.value}",
        f"Answer kind: {run.response.answer_kind.value}",
        "Financial answer: "
        + (
            f"answered ({len(run.response.verified_facts)} verified fact"
            f"{'s' if len(run.response.verified_facts) != 1 else ''})"
            if run.response.financially_answered
            else "NOT answered (no independently verified financial claim)"
        ),
        f"Verified facts: {len(run.response.verified_facts)}",
        f"Budget: {budget.get('model_calls', '?')} model calls "
        f"({budget.get('failed_model_calls', 0)} failed), "
        f"{budget.get('tool_calls', '?')} tool calls, "
        f"{budget.get('charged_tokens', '?')} charged tokens "
        f"({budget.get('unknown_usage_calls', 0)} unknown-usage calls)",
        f"Audit: {path}",
    ]
    if isinstance(failure, dict):
        lines.extend(
            [
                "Provider failure: "
                f"kind={failure.get('error_kind')} "
                f"status={failure.get('http_status')} "
                f"retryable={failure.get('retryable')} "
                f"transport_invoked={failure.get('transport_invoked')} "
                f"response_received={failure.get('response_received')} "
                f"elapsed={failure.get('elapsed_seconds')}s",
                f"Diagnostic: {failure.get('explanation')}",
            ]
        )
    _emit(args, "agent-live", data, lines)
    return 0


def _agent_live_dry_run(args: argparse.Namespace) -> int:
    """Inspect a live provider configuration without contacting any endpoint."""
    from finagentos.agent.providers.configuration import describe_live_provider, from_environment
    from finagentos.app.agent_service import open_agent_context

    try:
        settings = from_environment()
    except ValueError as error:
        raise UsageError(str(error), code="E_LIVE_CONFIGURATION") from error

    description = describe_live_provider(settings)
    context: dict[str, object] = {}
    with open_agent_context(
        Path(args.path).expanduser(), args.snapshot, period=args.period
    ) as opened:
        context = {
            "snapshot_id": opened.snapshot_id,
            "period": opened.period,
            "currency": opened.currency,
            "comparison_basis": opened.comparison_basis,
            "state_digest": opened.state_digest,
        }
    data: dict[str, Any] = {
        "dry_run": True,
        "network_attempted": False,
        "model_request_sent": False,
        "provider": description,
        "financial_context": context,
        "question": args.question,
    }
    lines = [
        "DRY RUN — no endpoint was contacted and no model was called.",
        f"Provider configured: {'yes' if description['configured'] else 'no'}",
    ]
    if settings is not None:
        data["credential_required"] = settings.api_key_env
        data["credential_present"] = bool(os.environ.get(settings.api_key_env or "", "").strip())
        lines.extend(
            [
                f"Provider: {settings.provider_id} | model: {settings.model}",
                f"Endpoint host: {settings.endpoint_host} | egress: "
                f"{'enabled' if settings.allow_external else 'loopback-only'}",
                "Limits: "
                f"{settings.max_model_calls} model calls, {settings.max_tool_calls} tool calls, "
                f"{settings.max_tokens} tokens, {settings.max_wall_seconds:g} s wall clock",
                f"Credential variable: {settings.api_key_env or 'none'} "
                f"(present: {'yes' if data['credential_present'] else 'no'}; value never read)",
            ]
        )
    lines.extend(
        [
            f"Financial context: {context['snapshot_id']} | period {context['period']} | "
            f"{context['currency']} | digest {str(context['state_digest'])[:16]}…",
            "To execute, the owner must approve the provider, endpoint, model and usage, then "
            "rerun without --dry-run and with --confirm-live.",
        ]
    )
    _emit(args, "agent-live-dry-run", data, lines)
    return 0


def _cmd_public_demo(args: argparse.Namespace) -> int:
    """Generate the B13 static public-demo fixture from the deterministic core."""
    from finagentos.demo.public_demo import PUBLIC_DEMO_PERIODS, build_public_demo

    periods = tuple(item.strip() for item in args.periods.split(",") if item.strip())
    if not periods:
        raise UsageError("at least one reporting period is required", code="E_USAGE")
    result = build_public_demo(
        Path(args.out).expanduser(),
        periods=periods or PUBLIC_DEMO_PERIODS,
        workspace_root=None if args.build_root is None else Path(args.build_root).expanduser(),
    )
    data = {
        "schema_version": "1.0.0",
        "fixture_kind": "precomputed-static-demo",
        "fixture": str(result.fixture_path),
        "snapshot_id": result.snapshot_id,
        "state_digest": result.state_digest,
        "periods": list(result.periods),
        "scenarios": result.scenarios,
        "reports": [str(path) for path in result.report_files],
        "network_access": "none",
        "ai_provider": "none",
    }
    lines = [
        f"Public demo fixture: {result.fixture_path}",
        f"Snapshot: {result.snapshot_id} ({result.state_digest[:16]}…)",
        f"Periods: {', '.join(result.periods)} | scripted scenarios: {result.scenarios}",
        f"Reports: {len(result.report_files)} files under data/reports/",
        "No model was called and no network connection was opened.",
    ]
    _emit(args, "public-demo", data, lines)
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    """Start the local browser workspace on loopback only."""
    from finagentos.api import create_app
    from finagentos.api.config import ApiConfig

    root = Path(args.root).expanduser()
    mappings = Path("mappings")
    cfg = ApiConfig(
        workspace_root=root,
        host=args.host,
        port=args.port,
        mappings_dir=mappings if mappings.is_dir() else None,
    )
    app = create_app(cfg)
    print(f"FinAgentOS local workspace: http://{cfg.host}:{cfg.port}/")
    print("Loopback only. No provider egress is enabled. Press Ctrl+C to stop.")
    import uvicorn

    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0


def _cmd_version(args: argparse.Namespace) -> int:
    """Print version and schema information."""
    data = {
        "version": __version__,
        "schema_version": CURRENT_SCHEMA_VERSION,
        "cli_envelope_schema": SCHEMA_VERSION,
        "verification_version": REGISTRY_VERSION,
    }
    _emit(
        args,
        "version",
        data,
        [
            f"FinAgentOS {__version__}",
            f"Workspace schema: {CURRENT_SCHEMA_VERSION} | CLI envelope: {SCHEMA_VERSION}",
        ],
    )
    return 0


# -- parser ----------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    """Build the complete command tree."""
    common = _Parser(add_help=False)
    common.add_argument("--workspace", help="workspace directory (or FINAGENTOS_WORKSPACE)")
    common.add_argument("--format", choices=("text", "json"), default="text", help="output format")
    common.add_argument("--actor", default="cli", help="change-log actor")
    common.add_argument("--now", default=_DEMO_NOW, help="caller-supplied timestamp")

    parser = _Parser(
        prog="finagentos",
        description="FinAgentOS — deterministic local financial analysis workspace",
    )
    parser.add_argument("--version", action="version", version=f"finagentos {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    workspace = sub.add_parser("workspace", help="workspace management", parents=[common])
    workspace_sub = workspace.add_subparsers(dest="workspace_command", required=True)
    create = workspace_sub.add_parser(
        "create", help="create a workspace from a chart", parents=[common]
    )
    create.add_argument("--path", required=True, help="new workspace directory")
    create.add_argument("--chart", required=True, help="chart of accounts JSON")
    create.set_defaults(handler=_cmd_workspace_create)
    listing = workspace_sub.add_parser(
        "list", help="list workspaces under a root", parents=[common]
    )
    listing.add_argument("--root", default=".", help="directory to scan")
    listing.set_defaults(handler=_cmd_workspace_list)
    show = workspace_sub.add_parser("show", help="show workspace information", parents=[common])
    show.set_defaults(handler=_cmd_workspace_show)
    validate = workspace_sub.add_parser(
        "validate", help="validate schema compatibility and snapshots", parents=[common]
    )
    validate.add_argument("--model-version", default=None, help="expected model version")
    validate.set_defaults(handler=_cmd_workspace_validate)

    for kind, help_text in (("actuals", "import actual data"), ("budget", "import budget data")):
        cmd = sub.add_parser(kind, help=help_text, parents=[common])
        cmd.add_argument("--file", required=True, help="CSV or XLSX source file")
        cmd.add_argument("--mapping", required=True, help="versioned mapping JSON")
        cmd.add_argument("--batch-id", default=None, help="explicit batch id")
        cmd.set_defaults(handler=_cmd_import)

    budget_export = sub.add_parser(
        "budget-export",
        help="export the FR-19 budget/variance workbook",
        parents=[common],
    )
    budget_export.add_argument("--snapshot-id", required=True)
    budget_export.add_argument("--start", required=True)
    budget_export.add_argument("--end", required=True)
    budget_export.add_argument("--out", required=True)
    budget_export.set_defaults(handler=_cmd_budget_export)

    budget_import = sub.add_parser(
        "budget-import",
        help="validate and import a budget workbook as a new dataset",
        parents=[common],
    )
    budget_import.add_argument("--snapshot-id", required=True)
    budget_import.add_argument("--file", required=True)
    budget_import.add_argument("--start", required=True)
    budget_import.add_argument("--end", required=True)
    budget_import.add_argument("--mapping", default="mappings/budget_csv_1.0.0.json")
    budget_import.add_argument("--batch-id", default=None)
    budget_import.add_argument("--csv-out", default=None)
    budget_import.set_defaults(handler=_cmd_budget_import)

    validate_batch = sub.add_parser(
        "validate", help="show one batch's validation", parents=[common]
    )
    validate_batch.add_argument("--batch", required=True)
    validate_batch.set_defaults(handler=_cmd_validate_batch)

    def selection_parser(
        name: str, help_text: str, handler: Callable[[argparse.Namespace], int]
    ) -> argparse.ArgumentParser:
        cmd = sub.add_parser(name, help=help_text, parents=[common])
        cmd.add_argument("--period", required=True)
        cmd.add_argument("--actual-batch", required=True)
        cmd.add_argument("--budget-batch", required=True)
        cmd.set_defaults(handler=handler)
        return cmd

    compute = selection_parser("compute", "compute and persist a period", _cmd_compute)
    compute.add_argument("--snapshot-id", default=None)
    compute.add_argument("--actual-label", default=None)
    compute.add_argument("--comparison-basis", default=None)
    compute.add_argument("--contribution-account", default="operating_result")

    selection_parser("pnl", "print the P&L", _cmd_pnl)
    selection_parser("variance", "print budget-vs-actual variance", _cmd_variance)
    selection_parser("data-quality", "print the data-quality summary", _cmd_data_quality)

    advanced = sub.add_parser(
        "advanced", help="multi-period, mix, scenario and forecast analysis", parents=[common]
    )
    advanced_sub = advanced.add_subparsers(dest="advanced_command", required=True)
    aggregate = advanced_sub.add_parser(
        "aggregate", help="aggregate a metric over a window", parents=[common]
    )
    aggregate.add_argument("--actual-batch", required=True)
    aggregate.add_argument("--budget-batch", required=True)
    aggregate.add_argument("--metric", required=True)
    aggregate.add_argument("--start", required=True)
    aggregate.add_argument("--end", required=True)
    aggregate.add_argument("--basis", default=None, help="explicit comparison dataset label")
    aggregate.set_defaults(handler=_cmd_advanced)
    margin = advanced_sub.add_parser(
        "margin", help="window margin from summed numerator and denominator", parents=[common]
    )
    margin.add_argument("--actual-batch", required=True)
    margin.add_argument("--budget-batch", required=True)
    margin.add_argument("--kind", choices=("gross_margin", "operating_margin"), required=True)
    margin.add_argument("--start", required=True)
    margin.add_argument("--end", required=True)
    margin.add_argument("--basis", default=None)
    margin.set_defaults(handler=_cmd_advanced)
    mix = advanced_sub.add_parser("mix", help="rate/volume/mix split", parents=[common])
    mix.add_argument("--actual-batch", required=True)
    mix.add_argument("--budget-batch", required=True)
    mix.add_argument("--period", required=True)
    mix.add_argument("--accounts", required=True, help="comma-separated leaf account codes")
    mix.set_defaults(handler=_cmd_advanced)
    scenario = advanced_sub.add_parser(
        "scenario", help="compare two explicit datasets", parents=[common]
    )
    scenario.add_argument("--actual-batch", required=True)
    scenario.add_argument("--budget-batch", required=True)
    scenario.add_argument("--left-label", default="actual")
    scenario.add_argument("--right-label", default="budget")
    scenario.add_argument("--start", required=True)
    scenario.add_argument("--end", required=True)
    scenario.set_defaults(handler=_cmd_advanced)

    forecast = sub.add_parser("forecast", help="driver-based forecast baseline", parents=[common])
    forecast.add_argument("--actual-batch", required=True)
    forecast.add_argument("--budget-batch", required=True)
    forecast.add_argument("--base", required=True)
    forecast.add_argument("--target", required=True)
    forecast.add_argument("--base-dataset", default="budget")
    forecast.add_argument("--scenario", required=True)
    forecast.add_argument("--version", required=True)
    forecast.add_argument("--assumptions", required=True, help="JSON assumption list")
    forecast.set_defaults(handler=_cmd_forecast)

    audit = sub.add_parser("audit", help="deterministic financial controls", parents=[common])
    audit_sub = audit.add_subparsers(dest="advanced_command", required=True)
    for name, text in (("controls", "run the controls"), ("export", "write the evidence pack")):
        command = audit_sub.add_parser(name, help=text, parents=[common])
        command.add_argument("--actual-batch", required=True)
        command.add_argument("--budget-batch", required=True)
        command.add_argument("--snapshot-id", required=True)
        command.add_argument("--start", required=True)
        command.add_argument("--end", required=True)
        command.add_argument("--dimension", default=None)
        if name == "export":
            command.add_argument("--out", required=True)
        command.set_defaults(handler=_cmd_audit)

    audit_persist = audit_sub.add_parser(
        "persist", help="persist findings and the control run", parents=[common]
    )
    audit_persist.add_argument("--actual-batch", required=True)
    audit_persist.add_argument("--budget-batch", required=True)
    audit_persist.add_argument("--snapshot-id", required=True)
    audit_persist.add_argument("--start", required=True)
    audit_persist.add_argument("--end", required=True)
    audit_persist.add_argument("--dimension", default=None)
    audit_persist.set_defaults(handler=_cmd_audit_persist)

    audit_review = audit_sub.add_parser(
        "review", help="record an authorised review action", parents=[common]
    )
    audit_review.add_argument("--finding", required=True)
    audit_review.add_argument(
        "--decision",
        required=True,
        choices=(
            "acknowledged",
            "under_investigation",
            "resolved",
            "exception_remaining",
        ),
    )
    audit_review.add_argument("--reason", required=True)
    audit_review.add_argument("--reviewer", required=True)
    audit_review.set_defaults(handler=_cmd_audit_review)

    drivers = sub.add_parser(
        "drivers", help="contribution and decomposition views", parents=[common]
    )
    drivers_sub = drivers.add_subparsers(dest="drivers_command", required=True)
    ranking = drivers_sub.add_parser("ranking", help="ranked contributions", parents=[common])
    ranking.add_argument("--period", required=True)
    ranking.add_argument("--actual-batch", required=True)
    ranking.add_argument("--budget-batch", required=True)
    ranking.add_argument("--account", default="operating_result")
    ranking.add_argument("--materiality", default=None, help="explicit threshold (decimal)")
    ranking.set_defaults(handler=_cmd_drivers)
    decomposition = drivers_sub.add_parser(
        "decomposition", help="rate/volume split", parents=[common]
    )
    decomposition.add_argument("--period", required=True)
    decomposition.add_argument("--actual-batch", required=True)
    decomposition.add_argument("--budget-batch", required=True)
    decomposition.add_argument("--account", required=True)
    decomposition.set_defaults(handler=_cmd_drivers)
    rows = drivers_sub.add_parser("rows", help="drill into source rows", parents=[common])
    rows.add_argument("--period", required=True)
    rows.add_argument("--actual-batch", required=True)
    rows.add_argument("--budget-batch", required=True)
    rows.add_argument("--account", default="operating_result")
    rows.add_argument("--contribution", required=True)
    rows.set_defaults(handler=_cmd_drivers)

    verify = sub.add_parser("verify", help="claim verification and recomputation", parents=[common])
    verify_sub = verify.add_subparsers(dest="verify_command", required=True)
    claims = verify_sub.add_parser("claims", help="verify typed claims", parents=[common])
    claims.add_argument("--input", required=True, help="claims JSON")
    claims.add_argument("--snapshot", required=True)
    claims.add_argument("--strict", action="store_true", help="exit 2 on unsupported claims")
    claims.add_argument("--record", action="store_true", help="persist verdicts to the ledger")
    claims.set_defaults(handler=_cmd_verify_claims)
    recompute = verify_sub.add_parser("recompute", help="recompute a snapshot", parents=[common])
    recompute.add_argument("--snapshot", required=True)
    recompute.set_defaults(handler=_cmd_verify_recompute)

    review = sub.add_parser(
        "review", help="record a human annotation or rejection", parents=[common]
    )
    review_sub = review.add_subparsers(dest="review_command", required=True)
    for decision, text in (("annotate", "annotate a claim"), ("reject", "reject a claim")):
        cmd = review_sub.add_parser(decision, help=text, parents=[common])
        cmd.add_argument("--claim", required=True)
        cmd.add_argument("--reason", required=True)
        cmd.add_argument("--reviewer", default="controller")
        cmd.set_defaults(handler=_cmd_review)

    export = sub.add_parser("export", help="generate a management report", parents=[common])
    export.add_argument("--period", required=True)
    export.add_argument("--snapshot", required=True)
    export.add_argument("--actual-batch", required=True)
    export.add_argument("--budget-batch", required=True)
    export.add_argument(
        "--export-format",
        choices=("html", "markdown", "csv"),
        default="html",
        help="artifact format; --format json selects the JSON envelope",
    )
    export.add_argument("--out", required=True)
    export.add_argument("--title", default="Management Report")
    export.set_defaults(handler=_cmd_export)

    demo = sub.add_parser("demo", help="run the deterministic synthetic demo", parents=[common])
    demo.set_defaults(handler=_cmd_demo)

    nordvik_workspace = sub.add_parser(
        "nordvik-workspace",
        help="create the second synthetic (Nordvik) acceptance workspace",
        parents=[common],
    )
    nordvik_workspace.add_argument(
        "--path",
        default="artifacts/nordvik-workspace",
        help="workspace directory (created if absent)",
    )
    nordvik_workspace.set_defaults(handler=_cmd_nordvik_workspace)

    agent_demo = sub.add_parser(
        "agent-demo", help="run the offline simulated agent demonstration", parents=[common]
    )
    agent_demo.add_argument(
        "--path", default="agent-demo-workspace", help="workspace directory (created if absent)"
    )
    agent_demo.set_defaults(handler=_cmd_agent_demo)

    agent_live = sub.add_parser(
        "agent-live",
        help="run one owner-authorised live-provider question "
        "(requires explicit environment configuration)",
        parents=[common],
    )
    agent_live.add_argument("--path", required=True, help="workspace directory")
    agent_live.add_argument("--snapshot", required=True, help="persisted snapshot id")
    agent_live.add_argument("--period", default=None, help="financial period (YYYY-MM)")
    agent_live.add_argument("--question", required=True, help="financial question")
    agent_live.add_argument(
        "--confirm-live",
        action="store_true",
        help="acknowledge that this call may leave the machine and send synthetic demo data only",
    )
    agent_live.add_argument(
        "--dry-run",
        action="store_true",
        help="validate the approved configuration and financial context without any network call",
    )
    agent_live.set_defaults(handler=_cmd_agent_live)

    evaluation = sub.add_parser("eval", help="AI evaluation dataset tooling", parents=[common])
    evaluation_sub = evaluation.add_subparsers(dest="eval_command", required=True)
    eval_dataset = evaluation_sub.add_parser(
        "dataset", help="validate the versioned evaluation dataset", parents=[common]
    )
    eval_dataset.add_argument("--dataset", default=None, help="dataset JSON path")
    eval_dataset.set_defaults(handler=_cmd_eval_dataset)
    eval_offline = evaluation_sub.add_parser(
        "offline",
        help="run the dataset against deterministic offline fixtures (no model)",
        parents=[common],
    )
    eval_offline.add_argument("--dataset", default=None, help="dataset JSON path")
    eval_offline.add_argument(
        "--path", default="evaluation-workspace", help="workspace directory (created if absent)"
    )
    eval_offline.add_argument("--out", default="artifacts/evaluation", help="result directory")
    eval_offline.set_defaults(handler=_cmd_eval_offline)

    eval_run = evaluation_sub.add_parser(
        "run",
        help="run the versioned benchmark suite (offline fixture or authorised live)",
        parents=[common],
    )
    eval_run.add_argument(
        "--dataset", default=None, help="dataset JSON path (default: v2 benchmark)"
    )
    eval_run.add_argument(
        "--mode",
        default="offline-fixture",
        choices=["offline-fixture", "dry-run", "live"],
        help="execution mode (default: offline-fixture)",
    )
    eval_run.add_argument("--path", default=None, help="existing workspace directory")
    eval_run.add_argument("--snapshot", default=None, help="trusted snapshot id")
    eval_run.add_argument(
        "--create-demo", action="store_true", help="create the synthetic demo workspace first"
    )
    eval_run.add_argument("--case", action="append", default=[], help="case id (repeatable)")
    eval_run.add_argument("--category", action="append", default=[], help="category (repeatable)")
    eval_run.add_argument("--smoke", action="store_true", help="run the six-case smoke subset")
    eval_run.add_argument("--fixture", default="oracle", help="offline fixture behaviour")
    eval_run.add_argument("--resume", action="store_true", help="skip cases already stored")
    eval_run.add_argument(
        "--run-label",
        default="",
        help=(
            "non-secret operator label included in the suite identity; use it to "
            "repeat the same configuration with a distinct, reproducible suite id"
        ),
    )
    eval_run.add_argument("--out", default="artifacts/evaluation-v2", help="result directory")
    eval_run.add_argument("--max-model-calls", type=int, default=6, help="per-case model calls")
    eval_run.add_argument("--max-tool-calls", type=int, default=10, help="per-case tool calls")
    eval_run.add_argument("--max-tokens", type=int, default=24_000, help="per-case tokens")
    eval_run.add_argument("--max-wall-seconds", type=int, default=120, help="per-case wall clock")
    eval_run.add_argument("--suite-max-cases", type=int, default=None, help="suite case cap")
    eval_run.add_argument(
        "--suite-max-model-calls", type=int, default=200, help="suite model-call cap"
    )
    eval_run.add_argument(
        "--suite-max-tool-calls", type=int, default=400, help="suite tool-call cap"
    )
    eval_run.add_argument("--suite-max-tokens", type=int, default=800_000, help="suite token cap")
    eval_run.add_argument(
        "--suite-max-wall-seconds", type=int, default=3_600, help="suite wall-clock cap"
    )
    eval_run.add_argument("--confirm-live", action="store_true", help="owner approved live run")
    eval_run.add_argument(
        "--authorization", default=None, help="owner approval JSON for a live run"
    )
    eval_run.set_defaults(handler=_cmd_eval_run)

    public_demo = sub.add_parser(
        "public-demo",
        help="generate the static public-demo fixture (B13) from the deterministic core",
        parents=[common],
    )
    public_demo.add_argument("--out", default="demo_site/dist", help="output directory")
    public_demo.add_argument(
        "--periods", default="2026-10,2026-11", help="comma-separated reporting periods"
    )
    public_demo.add_argument(
        "--build-root",
        default=None,
        help="optional isolated build workspace parent (a temporary directory is used by default)",
    )
    public_demo.set_defaults(handler=_cmd_public_demo)

    ui = sub.add_parser("ui", help="start the local browser workspace", parents=[common])
    ui.add_argument("--root", default="finagentos-workspaces", help="workspace root directory")
    ui.add_argument("--host", default="127.0.0.1", help="loopback host only")
    ui.add_argument("--port", type=int, default=8000, help="local port")
    ui.set_defaults(handler=_cmd_ui)

    version = sub.add_parser("version", help="print version information", parents=[common])
    version.set_defaults(handler=_cmd_version)
    return parser


def _command_name(args: argparse.Namespace) -> str:
    """Return a stable command name for the JSON envelope."""
    if args.command == "workspace":
        return f"workspace {args.workspace_command}"
    if args.command in ("drivers",):
        return f"drivers {args.drivers_command}"
    if args.command == "verify":
        return f"verify {args.verify_command}"
    if args.command == "eval":
        return f"eval {args.eval_command}"
    if args.command == "review":
        return f"review {args.review_command}"
    if args.command in ("actuals", "budget"):
        return f"import {args.command}"
    return str(args.command)


def _error_payload(error: AppError) -> dict[str, Any]:
    """Return the stable error envelope payload."""
    return {
        "error": {
            "code": error.code,
            "message": error.message,
            "detail": error.detail,
        }
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the documented exit code."""
    parser = _build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        args = parser.parse_args(arguments)
        if not hasattr(args, "actor"):
            args.actor = "cli"
        if not hasattr(args, "now"):
            args.now = _DEMO_NOW
        args.command = _command_name(args)
        handler: Callable[[argparse.Namespace], int] = args.handler
        return handler(args)
    except AppError as error:
        if "--format" in arguments and arguments[arguments.index("--format") + 1 :][:1] == ["json"]:
            print(json.dumps(_error_payload(error), sort_keys=True))
        else:
            print(f"error [{error.code}]: {error.message}", file=sys.stderr)
        return error.exit_code
    except (
        DomainError,
        DataError,
        VerificationError,
        IngestError,
        KernelError,
        ReportError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover
        return EXIT_USAGE
    except Exception as error:
        print(f"internal error: {type(error).__name__}: {error}", file=sys.stderr)
        return 4
