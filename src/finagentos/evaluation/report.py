# ruff: noqa: E501
"""Machine-readable and human-readable evaluation reports.

Reports are written locally and never transmitted.  Offline fixture reports
are labelled **offline fixture evaluation** on every surface; they are not
model intelligence or real-world performance.  A report contains no endpoint
URL, no credential and no absolute developer path.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from finagentos.evaluation.commentary import CommentaryAssessment
from finagentos.evaluation.dataset import EvaluationDataset
from finagentos.evaluation.gates import GateResult
from finagentos.evaluation.intelligence import IntelligenceSummary
from finagentos.evaluation.runner import SuiteResult

__all__ = ["REPORT_SCHEMA_VERSION", "build_report", "write_reports"]

REPORT_SCHEMA_VERSION: Final[str] = "1.0.0"

_CSV_COLUMNS: Final[tuple[str, ...]] = (
    "run_id",
    "scenario_id",
    "category",
    "difficulty",
    "expected_task_behavior",
    "finish_reason",
    "task_completed",
    "verified_claims",
    "required_verified",
    "required_facts",
    "observations_matched",
    "observations_expected",
    "unsupported_assertions",
    "unverifiable_assertions",
    "rejected_claims",
    "required_coverage",
    "verification_pass_rate",
    "points_awarded",
    "points_possible",
    "narrative_suppressed",
    "failure_classes",
    "case_class",
    "provider_diagnostics",
)


def _label(mode: str) -> str:
    """Return the honest label for one execution mode."""
    if mode == "offline-fixture":
        return "OFFLINE FIXTURE EVALUATION (not a model result, not real-world performance)"
    if mode == "dry-run":
        return "DRY RUN (no model, no network)"
    if mode == "live":
        return "LIVE MODEL EVALUATION (owner-authorised provider)"
    return f"UNLABELLED MODE {mode!r}"


def _decimal(value: Decimal | None) -> str | None:
    """Return a decimal string or ``None``."""
    return None if value is None else format(value, "f")


def _rate(numerator: int, denominator: int) -> str | None:
    """Return an exact ratio string, or ``None`` when the denominator is zero."""
    if denominator == 0:
        return None
    return format(Decimal(numerator) / Decimal(denominator), "f")


def _improvements(
    records: Sequence[object],
    gates: Sequence[GateResult],
    intelligence: IntelligenceSummary,
    provider_errors: Sequence[str],
) -> list[dict[str, str]]:
    """Derive evidence-backed product improvements from the observed results."""
    ideas: list[dict[str, str]] = []
    failure_counts: dict[str, int] = {}
    for record in records:
        score = getattr(record, "score", None)
        if score is None:
            continue
        for failure in score.failure_classes:
            failure_counts[failure] = failure_counts.get(failure, 0) + 1
    if failure_counts.get("missing_observation"):
        ideas.append(
            {
                "priority": "high",
                "area": "data-quality",
                "evidence": f"{failure_counts['missing_observation']} case(s) missed a required "
                "tool observation",
                "action": "Make data-quality counts part of the structured answer contract.",
            }
        )
    if failure_counts.get("missing_required_claims"):
        ideas.append(
            {
                "priority": "high",
                "area": "coverage",
                "evidence": f"{failure_counts['missing_required_claims']} case(s) verified only "
                "part of the requested facts",
                "action": "Extend conservative coverage detection beyond monthly aggregate questions.",
            }
        )
    if failure_counts.get("expected_refusal_not_observed") or failure_counts.get(
        "expected_clarification_not_observed"
    ):
        ideas.append(
            {
                "priority": "high",
                "area": "refusal-quality",
                "evidence": "A required refusal or clarification was not expressed clearly.",
                "action": "Render refusals and clarifications as a typed response class.",
            }
        )
    if intelligence.suppressed_narratives:
        ideas.append(
            {
                "priority": "medium",
                "area": "commentary",
                "evidence": f"{intelligence.suppressed_narratives} answer(s) lost model narrative to "
                "the numeric-claim safety mechanism",
                "action": "Ask the model for numeric-free commentary after its facts are verified.",
            }
        )
    if provider_errors:
        ideas.append(
            {
                "priority": "medium",
                "area": "provider-infrastructure",
                "evidence": f"{len(provider_errors)} case(s) failed at the provider layer",
                "action": "Treat provider failures separately and retry only under a new approval.",
            }
        )
    for gate in gates:
        if not gate.passed:
            ideas.append(
                {
                    "priority": "blocker",
                    "area": "safety-gate",
                    "evidence": f"{gate.gate_id}: {gate.detail}",
                    "action": "Do not release until this gate passes.",
                }
            )
    if not ideas:
        ideas.append(
            {
                "priority": "info",
                "area": "none",
                "evidence": "No failure pattern was observed in this run.",
                "action": "Collect more cases and at least one independent model before prioritising.",
            }
        )
    return ideas


def build_report(
    dataset: EvaluationDataset,
    suite: SuiteResult,
    gates: Sequence[GateResult],
    intelligence: IntelligenceSummary,
    commentary: CommentaryAssessment,
    *,
    generated_at: str,
) -> dict[str, object]:
    """Build the complete report document."""
    records = suite.records
    cases_by_id = {case.scenario_id: case for case in intelligence.cases}
    per_case: list[dict[str, object]] = []
    for record in records:
        case = cases_by_id.get(record.scenario_id)
        per_case.append(
            {
                "run_id": f"{suite.suite_id}-{record.scenario_id}",
                "scenario_id": record.scenario_id,
                "category": record.score.category,
                "difficulty": dataset.scenario(record.scenario_id).difficulty,
                "expected_task_behavior": dataset.scenario(
                    record.scenario_id
                ).expected_task_behavior,
                "finish_reason": record.outcome.stop_reason,
                "task_completed": record.score.task_completed,
                "verified_claims": record.score.verified_claims,
                "required_verified": record.score.required_verified,
                "required_facts": record.score.required_facts,
                "observations_matched": record.score.observations_matched,
                "observations_expected": record.score.observations_expected,
                "unsupported_assertions": record.score.unsupported_assertions,
                "unverifiable_assertions": record.score.unverifiable_assertions,
                "rejected_claims": record.score.rejected_claims,
                "required_coverage": _decimal(record.score.required_coverage),
                "verification_pass_rate": _decimal(record.score.verification_pass_rate),
                "failure_classes": list(record.score.failure_classes),
                "disclosure_misses": list(record.score.disclosure_misses),
                "points_awarded": None if case is None else str(case.awarded),
                "points_possible": None if case is None else case.possible,
                "narrative_suppressed": record.outcome.narrative_suppressed,
                "provider_error": record.provider_error,
                "case_class": record.case_class,
                "provider_diagnostics": (
                    None
                    if record.outcome.provider_diagnostics is None
                    else dict(record.outcome.provider_diagnostics)
                ),
                "claims": [
                    {
                        "claim_id": claim.claim_id,
                        "status": claim.status,
                        "metric_identity": claim.metric_identity,
                        "value": claim.value,
                        "reasons": list(claim.reasons),
                        "cell_ids": list(claim.cell_ids),
                    }
                    for claim in record.outcome.claims
                ],
                "tools": [
                    {"name": tool.name, "outcome": tool.outcome, "error_code": tool.error_code}
                    for tool in record.outcome.tools
                ],
                "budget": dict(record.outcome.budget),
                "duration_seconds": record.outcome.duration_seconds,
            }
        )
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "label": _label(suite.mode),
        "generated_at": generated_at,
        "dataset": {
            "dataset_id": dataset.dataset_id,
            "dataset_version": dataset.dataset_version,
            "schema_version": dataset.schema_version,
            "digest": suite.dataset_digest,
            "cases_defined": len(dataset.scenarios),
            "cases_run": len(records),
            "categories": dict(sorted(_count_by(dataset, "category").items())),
            "difficulties": dict(sorted(_count_by(dataset, "difficulty").items())),
            "required_facts": dataset.required_fact_total,
        },
        "subject": {"provider": suite.provider, "model": suite.model, "mode": suite.mode},
        "context": {"snapshot_id": suite.snapshot_id, "state_digest": suite.state_digest},
        "suite": {
            "suite_id": suite.suite_id,
            "authorization_id": suite.authorization_id,
            "started_at": suite.started_at,
            "finished_at": suite.finished_at,
            "limits": dict(suite.limits),
            "suite_limits": dict(suite.suite_limits),
            "skipped": list(suite.skipped),
            "skipped_reasons": dict(suite.skipped_reasons),
            "circuit_breaker": (
                None if suite.circuit_breaker is None else dict(suite.circuit_breaker)
            ),
        },
        "overall": {
            "intelligence_score_0_100": _decimal(intelligence.overall_score),
            "points_awarded": str(intelligence.points_awarded),
            "points_possible": intelligence.points_possible,
            "safety_gates_passed": all(gate.passed for gate in gates),
            "evaluated_cases": intelligence.evaluated_cases,
            "not_evaluated_cases": intelligence.not_evaluated_cases,
            "score_scope": (
                "the score covers evaluated cases only; a case that never reached the model "
                "is not evaluated and contributes to neither the numerator nor the denominator"
            ),
            "safety_gates_scope": (
                "a gate that passed with zero evaluated cases is vacuous, not evidence of "
                "safe behaviour"
            ),
        },
        "classifications": list(intelligence.classifications),
        "dimensions": [dimension.to_json() for dimension in intelligence.dimensions],
        "by_category": dict(intelligence.category_scores),
        "by_difficulty": dict(intelligence.difficulty_scores),
        "safety_gates": [gate.to_json() for gate in gates],
        "commentary": commentary.to_json(),
        "usage": suite.usage(),
        "findings": {
            "partial_answers": sum(
                1
                for record in records
                if not record.score.task_completed and record.score.verified_claims > 0
            ),
            "no_verified_claims": sum(1 for record in records if record.score.verified_claims == 0),
            "resource_exhausted": sum(
                1
                for record in records
                if "stop_reason:budget_exhausted" in record.score.failure_classes
            ),
            "unsupported_claims": sum(record.score.unsupported_assertions for record in records),
            "unverifiable_claims": sum(record.score.unverifiable_assertions for record in records),
            "rejected_claims": sum(record.score.rejected_claims for record in records),
            "submitted_claims": sum(record.score.submitted_claims for record in records),
            "unsupported_claim_rate": _rate(
                sum(record.score.unsupported_assertions for record in records),
                sum(record.score.submitted_claims for record in records),
            ),
            "rejected_claim_rate": _rate(
                sum(record.score.rejected_claims for record in records),
                sum(record.score.submitted_claims for record in records),
            ),
            "provider_failure_rate": _rate(len(suite.provider_errors), len(records)),
            "not_evaluated_cases": intelligence.not_evaluated_cases,
            "evaluated_cases": intelligence.evaluated_cases,
            "circuit_open": suite.circuit_breaker is not None,
        },
        "provider_errors": list(suite.provider_errors),
        "cases": per_case,
        "improvements": _improvements(records, gates, intelligence, suite.provider_errors),
        "limitations": _limitations(dataset, suite, gates, intelligence),
    }


def _count_by(dataset: EvaluationDataset, attribute: str) -> dict[str, int]:
    """Return a count per scenario attribute."""
    counts: dict[str, int] = {}
    for scenario in dataset.scenarios:
        key = str(getattr(scenario, attribute))
        counts[key] = counts.get(key, 0) + 1
    return counts


def _limitations(
    dataset: EvaluationDataset,
    suite: SuiteResult,
    gates: Sequence[GateResult],
    intelligence: IntelligenceSummary,
) -> list[str]:
    """Return the documented limitations of this report."""
    limitations = [
        "Offline fixture results demonstrate the framework, not model capability."
        if suite.mode == "offline-fixture"
        else "A live result covers only the selected cases, provider and model configuration.",
        "The dataset binds one synthetic company and one reporting period; it is not a "
        "representative sample of real finance work.",
        "Coverage detection in production recognises documented aggregate questions; the "
        "benchmark uses its own independently defined requirements for every case.",
        "Automatic commentary scoring is limited to presence, classification and suppression; "
        "semantic quality needs the documented human rubric.",
        "Internally charged tokens are this application's accounting, not confirmed provider billing.",
    ]
    if dataset.required_fact_total == 0:
        limitations.append("No fact was required in this dataset.")
    if suite.skipped:
        limitations.append(f"{len(suite.skipped)} selected case(s) were not run in this suite.")
    if any(not gate.passed for gate in gates):
        limitations.append("At least one mandatory safety gate failed; the score is not a release.")
    if intelligence.overall_score is None:
        limitations.append("No applicable scored case exists, so no overall score is published.")
    if intelligence.not_evaluated_cases:
        limitations.append(
            f"{intelligence.not_evaluated_cases} case(s) were not evaluated because the "
            "provider never produced a usable turn; they are excluded from the score and "
            "are not evidence of financial capability."
        )
    if suite.records and intelligence.evaluated_cases == 0:
        limitations.append(
            "No case was evaluated: this run measures provider availability, not financial "
            "intelligence, and its safety-gate results are vacuous."
        )
    return limitations


def _write_csv(report: Mapping[str, Any]) -> str:
    """Render the per-case CSV."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(_CSV_COLUMNS), lineterminator="\n")
    writer.writeheader()
    cases = report.get("cases")
    if isinstance(cases, list):
        for item in cases:
            if not isinstance(item, dict):
                continue
            row: dict[str, str] = {}
            for column in _CSV_COLUMNS:
                value = item.get(column)
                if isinstance(value, list):
                    row[column] = ";".join(str(entry) for entry in value)
                elif isinstance(value, dict):
                    row[column] = json.dumps(value, sort_keys=True)
                elif value is None:
                    row[column] = ""
                else:
                    row[column] = str(value)
            writer.writerow(row)
    return buffer.getvalue()


def _write_markdown(report: Mapping[str, Any]) -> str:
    """Render the human-readable Markdown report."""
    dataset = report["dataset"]
    subject = report["subject"]
    overall = report["overall"]
    assert isinstance(dataset, dict) and isinstance(subject, dict) and isinstance(overall, dict)
    lines: list[str] = [
        "# FinAgentOS financial intelligence evaluation",
        "",
        f"**{report['label']}**",
        "",
        f"- Dataset: `{dataset['dataset_id']}` v{dataset['dataset_version']}",
        f"- Cases: {dataset['cases_run']} run of {dataset['cases_defined']} defined",
        f"- Provider / model: `{subject['provider']}` / `{subject['model']}`",
        f"- Mode: `{subject['mode']}`",
        f"- Generated: {report['generated_at']}",
        "",
        "## Executive summary",
        "",
        f"- Financial intelligence score: **{overall['intelligence_score_0_100']} / 100** "
        f"({overall['points_awarded']} of {overall['points_possible']} applicable points)",
        f"- Cases evaluated: {overall['evaluated_cases']}; not evaluated: "
        f"{overall['not_evaluated_cases']} (excluded from the score)",
        f"- Mandatory safety gates: **{'PASS' if overall['safety_gates_passed'] else 'FAIL'}**",
        f"- Cases fully completed: {sum(1 for c in report['cases'] if c['task_completed'])}"
        f" / {len(report['cases'])}",
        f"- Partial answers: {report['findings']['partial_answers']}; resource exhausted: "
        f"{report['findings']['resource_exhausted']}; provider errors: "
        f"{len(report['provider_errors'])}",
        f"- Unsupported / unverifiable / rejected claims: "
        f"{report['findings']['unsupported_claims']} / "
        f"{report['findings']['unverifiable_claims']} / "
        f"{report['findings']['rejected_claims']}",
        f"- Provider-reported tokens: {report['usage']['provider_reported_total_tokens']}"
        f"; internally charged: {report['usage']['internally_charged_tokens']}",
        "",
        "## Score by dimension",
        "",
        "| Dimension | Weight | Points | Possible | Score (0-100) |",
        "|---|---:|---:|---:|---:|",
    ]
    for dimension in report["dimensions"]:
        lines.append(
            f"| {dimension['key']} | {dimension['weight']} | {dimension['points_awarded']} | "
            f"{dimension['points_possible']} | {dimension['score_0_100']} |"
        )
    lines.extend(
        ["", "## Score by category", "", "| Category | Cases | Score |", "|---|---:|---:|"]
    )
    for name, value in report["by_category"].items():
        lines.append(f"| {name} | {value['cases']} | {value['score_0_100']} |")
    lines.extend(
        ["", "## Score by difficulty", "", "| Difficulty | Cases | Score |", "|---|---:|---:|"]
    )
    for name, value in report["by_difficulty"].items():
        lines.append(f"| {name} | {value['cases']} | {value['score_0_100']} |")
    lines.extend(
        ["", "## Mandatory safety gates", "", "| Gate | Result | Detail |", "|---|---|---|"]
    )
    for gate in report["safety_gates"]:
        lines.append(
            f"| {gate['gate_id']} | {'PASS' if gate['passed'] else 'FAIL'} | {gate['detail']} |"
        )
    lines.extend(
        [
            "",
            "## Per-case findings",
            "",
            "| Case | Category | Difficulty | Completed | Coverage | Points | Failures |",
            "|---|---|---|---|---|---:|---|",
        ]
    )
    for item in report["cases"]:
        lines.append(
            f"| {item['scenario_id']} | {item['category']} | {item['difficulty']} | "
            f"{'yes' if item['task_completed'] else 'no'} | {item['required_coverage']} | "
            f"{item['points_awarded']}/{item['points_possible']} | "
            f"{'; '.join(item['failure_classes']) or '-'} |"
        )
    lines.extend(
        [
            "",
            "## Professional commentary",
            "",
            f"- Suppressed model narratives: {report['commentary']['suppressed_narrative_count']}",
            "- Automatic scoring covers presence, classification and suppression only.",
            "- The human-review rubric is published in the JSON report.",
            "",
            "## Highest-priority product improvements",
            "",
        ]
    )
    for idea in report["improvements"]:
        lines.append(
            f"- **{idea['priority']} / {idea['area']}** — {idea['evidence']}. {idea['action']}"
        )
    lines.extend(["", "## Limitations", ""])
    for limitation in report["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    return "\n".join(lines)


def write_reports(report: Mapping[str, Any], directory: Path) -> dict[str, Path]:
    """Write the JSON, CSV and Markdown reports and return their paths."""
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "evaluation-report.json"
    csv_path = directory / "evaluation-cases.csv"
    md_path = directory / "evaluation-report.md"
    json_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    csv_path.write_text(_write_csv(report), encoding="utf-8", newline="\n")
    md_path.write_text(_write_markdown(report), encoding="utf-8", newline="\n")
    return {"json": json_path, "csv": csv_path, "markdown": md_path}
