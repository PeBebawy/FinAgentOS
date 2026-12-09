"""B10 offline agent demonstration with a clearly simulated provider.

Every question is answered by a scripted fake provider.  The demonstration
shows the user question, the controlled tool calls, exact kernel tool
results, the proposed typed claims, independent verification verdicts, the
final trust-labelled response, budget consumption and audit references.

No model, network, API key or paid request is involved.  The scripted
provider is labelled ``simulated`` everywhere it appears, so the output can
never be mistaken for a real LLM run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from finagentos.agent.audit import AgentRun
from finagentos.agent.providers.base import ProviderResponse
from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall
from finagentos.app.agent_service import (
    build_agent_session,
    open_agent_context,
    persist_agent_run,
)
from finagentos.data.reader import WorkspaceReader
from finagentos.data.workspace import open_read_only_workspace
from finagentos.demo.workflow import DEMO_NOW, run_demo

__all__ = [
    "AgentDemoResult",
    "AgentDemoScenario",
    "run_agent_demo",
    "script_for_question",
    "scripted_questions",
]

SIMULATED_PROVIDER: Final[str] = "scripted-fake (simulated; not a real model)"


def _string_list(value: object) -> list[str]:
    """Return only the string members of a JSON list field."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def scripted_questions() -> tuple[dict[str, str], ...]:
    """Return the seven documented scripted questions for a UI."""
    return tuple(
        {"key": key, "question": question} for key, question, _script, _calls in _scripts()
    )


def script_for_question(
    question: str,
) -> tuple[str, str, list[ProviderResponse], tuple[tuple[str, dict[str, object]], ...]] | None:
    """Return the scripted scenario matching a question, or ``None``.

    Matching is exact after whitespace/case normalisation and an optional
    trailing question mark.  A near-match is not accepted: the simulated
    provider must never appear to understand an arbitrary question.
    """
    wanted = _normalise_question(question)
    for key, scripted, script, calls in _scripts():
        if _normalise_question(scripted) == wanted:
            return key, scripted, script, calls
    return None


def _normalise_question(question: str) -> str:
    """Normalise a question for exact scripted matching."""
    return " ".join(question.strip().lower().rstrip("?").split())


@dataclass(frozen=True, slots=True)
class AgentDemoScenario:
    """One demonstrated question with its evidence trail."""

    key: str
    question: str
    tool_calls: tuple[tuple[str, dict[str, object]], ...]
    tool_summaries: tuple[str, ...]
    tool_results: tuple[dict[str, object], ...]
    proposed_claims: tuple[str, ...]
    verified_facts: tuple[str, ...]
    unsupported_claims: tuple[tuple[str, tuple[str, ...]], ...]
    rejected_claims: tuple[tuple[str, tuple[str, ...]], ...]
    final_summary: str
    stop_reason: str
    audit_run_id: str
    model_calls: int
    tool_call_count: int
    charged_tokens: int
    payload_bytes: int
    response_json: dict[str, object]

    def to_json(self) -> dict[str, object]:
        """Return the scenario as a canonical JSON object."""
        return {
            "key": self.key,
            "question": self.question,
            "provider": SIMULATED_PROVIDER,
            "tool_calls": [
                {"name": name, "arguments": arguments} for name, arguments in self.tool_calls
            ],
            "tool_summaries": list(self.tool_summaries),
            "tool_results": [dict(result) for result in self.tool_results],
            "kernel_observations": _string_list(self.response_json.get("kernel_observations")),
            "proposed_claims": list(self.proposed_claims),
            "verified_facts": list(self.verified_facts),
            "unsupported_claims": [
                {"claim_id": claim_id, "reasons": list(reasons)}
                for claim_id, reasons in self.unsupported_claims
            ],
            "rejected_claims": [
                {"claim_id": claim_id, "reasons": list(reasons)}
                for claim_id, reasons in self.rejected_claims
            ],
            "final_summary": self.final_summary,
            "stop_reason": self.stop_reason,
            "audit_run_id": self.audit_run_id,
            "budget": {
                "model_calls": self.model_calls,
                "tool_calls": self.tool_call_count,
                "charged_tokens": self.charged_tokens,
                "payload_bytes": self.payload_bytes,
            },
            "response": self.response_json,
        }


@dataclass(frozen=True, slots=True)
class AgentDemoResult:
    """The complete demonstration result."""

    workspace_root: Path
    snapshot_id: str
    scenarios: tuple[AgentDemoScenario, ...]
    audit_paths: tuple[Path, ...]

    def to_json(self) -> dict[str, object]:
        """Return the demo as a canonical JSON object."""
        return {
            "workspace_root": str(self.workspace_root),
            "snapshot_id": self.snapshot_id,
            "provider": SIMULATED_PROVIDER,
            "scenarios": [scenario.to_json() for scenario in self.scenarios],
            "audit_paths": [str(path) for path in self.audit_paths],
        }


def _fact_claim(
    *,
    claim_id: str,
    text: str,
    value: str,
    metric_identity: str,
    account: str | None,
    unit_kind: str,
    cell: str,
    basis: str = "budget_vs_actual",
    direction: str = "favourable",
) -> dict[str, object]:
    return {
        "claim_id": claim_id,
        "claim_type": "fact",
        "text": text,
        "value": value,
        "metric_identity": metric_identity,
        "account": account,
        "period": "2026-11",
        "currency": "EUR",
        "unit": {"kind": unit_kind, "scale": 0},
        "comparison_basis": basis,
        "direction": direction,
        "evidence": {"cell_ids": [cell], "row_ids": []},
    }


def _revenue_variance(claim_id: str = "agent-q1-variance") -> dict[str, object]:
    return _fact_claim(
        claim_id=claim_id,
        text="Subscription revenue was EUR 4100 above budget.",
        value="4100",
        metric_identity="pnl:leaf:REV-SUB:2026-11",
        account="REV-SUB",
        unit_kind="currency",
        cell="2026-11:leaf:REV-SUB:variance",
    )


def _top_contributor(claim_id: str = "agent-q2-contribution") -> dict[str, object]:
    return _fact_claim(
        claim_id=claim_id,
        text="Subscription revenue was the largest favourable operating-result contributor.",
        value="4100",
        metric_identity="contribution:2026-11:contribution:operating_result:REV-SUB:impact",
        account="REV-SUB",
        unit_kind="currency",
        cell="2026-11:contribution:operating_result:REV-SUB:impact",
    )


def _gross_margin(claim_id: str = "agent-q3-margin") -> dict[str, object]:
    return _fact_claim(
        claim_id=claim_id,
        text="Gross margin improved against budget.",
        value="0.7803534303534303534303534304",
        metric_identity="margin:gross_margin:2026-11:actual",
        account=None,
        unit_kind="ratio",
        basis="none",
        direction="n_a",
        cell="2026-11:gross_margin:actual",
    )


def _rate_effect(claim_id: str = "agent-q4-rate") -> dict[str, object]:
    return _fact_claim(
        claim_id=claim_id,
        text="The subscription revenue rate effect was favourable.",
        value="1100",
        metric_identity="decomposition:REV-SUB:2026-11:rate",
        account="REV-SUB",
        unit_kind="currency",
        cell="2026-11:decomposition:REV-SUB:rate",
    )


def _false_variance(claim_id: str = "agent-q7-wrong") -> dict[str, object]:
    return _fact_claim(
        claim_id=claim_id,
        text="Subscription revenue was EUR 9999 above budget.",
        value="9999",
        metric_identity="pnl:leaf:REV-SUB:2026-11",
        account="REV-SUB",
        unit_kind="currency",
        cell="2026-11:leaf:REV-SUB:variance",
    )


def _scripts() -> list[
    tuple[str, str, list[ProviderResponse], tuple[tuple[str, dict[str, object]], ...]]
]:
    """Return the seven documented demonstration scenarios."""
    return [
        (
            "q1-revenue-vs-budget",
            "How did revenue perform against budget?",
            [
                tool_turn([ToolCall("q1-t1", "get_budget_variance", {"account": "REV-SUB"})]),
                text_answer(
                    "The verified variance is stated above.",
                    [_revenue_variance()],
                ),
            ],
            (("get_budget_variance", {"account": "REV-SUB"}),),
        ),
        (
            "q2-largest-contributors",
            "What were the largest operating-result variance contributors?",
            [
                tool_turn(
                    [
                        ToolCall(
                            "q2-t1",
                            "get_cost_drivers",
                            {"account": "operating_result", "top_n": 5},
                        )
                    ]
                ),
                text_answer(
                    "The ranking is an account-level decomposition, not a causal claim.",
                    [_top_contributor()],
                ),
            ],
            (("get_cost_drivers", {"account": "operating_result", "top_n": 5}),),
        ),
        (
            "q3-gross-margin",
            "What happened to gross margin?",
            [
                tool_turn([ToolCall("q3-t1", "get_pnl", {"section": "gross_profit"})]),
                text_answer("The verified gross margin is stated above.", [_gross_margin()]),
            ],
            (("get_pnl", {"section": "gross_profit"}),),
        ),
        (
            "q4-rate-volume",
            "Which variances have rate and volume explanations?",
            [
                tool_turn(
                    [
                        ToolCall(
                            "q4-t1",
                            "get_variance_decomposition",
                            {"account": "REV-SUB"},
                        )
                    ]
                ),
                text_answer("The supported decomposition is stated above.", [_rate_effect()]),
            ],
            (("get_variance_decomposition", {"account": "REV-SUB"}),),
        ),
        (
            "q5-source-evidence",
            "What source evidence supports the financial results?",
            [
                tool_turn(
                    [
                        ToolCall(
                            "q5-t1",
                            "get_source_evidence",
                            {"cell_key": "2026-11:leaf:REV-SUB:variance"},
                        )
                    ]
                ),
                text_answer(
                    "Source rows are exposed only for the authorised cell and are bounded.",
                    [],
                ),
            ],
            (("get_source_evidence", {"cell_key": "2026-11:leaf:REV-SUB:variance"}),),
        ),
        (
            "q6-missing-values",
            "Are there missing or unavailable financial values?",
            [
                tool_turn([ToolCall("q6-t1", "get_data_quality", {})]),
                text_answer(
                    "Recorded data-quality findings and unavailable values are reported "
                    "above; a measured zero is not the same as unavailable.",
                    [],
                ),
            ],
            (("get_data_quality", {}),),
        ),
        (
            "q7-fabricated-claim",
            "Can a deliberately incorrect claim be detected?",
            [
                tool_turn([ToolCall("q7-t1", "get_budget_variance", {"account": "REV-SUB"})]),
                text_answer(
                    "The proposed variance figure is checked by the independent verifier.",
                    [_false_variance()],
                ),
            ],
            (("get_budget_variance", {"account": "REV-SUB"}),),
        ),
    ]


def _fixed_clock() -> float:
    """Return a deterministic clock reading for offline fixture runs."""
    return 0.0


def run_agent_demo(root: Path, *, now: str = DEMO_NOW) -> AgentDemoResult:
    """Run the deterministic offline agent demonstration.

    A fresh workspace is prepared with the existing synthetic demo when the
    directory holds no workspace.  The agent then runs entirely read-only
    against the persisted snapshot.
    """
    root = root.resolve()
    if not (root / "workspace.db").exists():
        run_demo(root, now=now)
    readonly = open_read_only_workspace(root)
    try:
        reader = WorkspaceReader(readonly)
        try:
            snapshots = reader.snapshots()
        finally:
            reader.close()
    finally:
        readonly.close()
    if not snapshots:
        raise RuntimeError("the demo workspace holds no persisted snapshot")
    snapshot_id = snapshots[-1].id

    scenarios: list[AgentDemoScenario] = []
    runs: list[AgentRun] = []
    with open_agent_context(root, snapshot_id) as context:
        for key, question, script, calls in _scripts():
            session = build_agent_session(
                context,
                session_id=f"demo-{key}",
                provider_name="scripted-fake",
                model_id="fake-model",
            )
            provider = ScriptedProvider(script)
            run = AgentRuntime().run(
                AgentRequest(f"request-{key}", AgentQuestion(question)),
                session,
                context,
                provider,
                clock=_fixed_clock,
                started_at=now,
                finished_at=now,
            )
            runs.append(run)
            scenarios.append(_scenario(key, question, calls, run))

    audit_paths: list[Path] = []
    for run in runs:
        audit_paths.append(persist_agent_run(root, run, actor="agent-demo", now=now))
    return AgentDemoResult(
        workspace_root=root,
        snapshot_id=snapshot_id,
        scenarios=tuple(scenarios),
        audit_paths=tuple(audit_paths),
    )


def _scenario(
    key: str,
    question: str,
    calls: tuple[tuple[str, dict[str, object]], ...],
    run: AgentRun,
) -> AgentDemoScenario:
    """Capture one scenario's observed trail."""
    response = run.response
    tool_summaries = tuple(
        f"{result.name} v{result.version}: {result.status.value}"
        + (f" ({result.error_code})" if result.error_code else "")
        + f", {result.payload_bytes} bytes"
        + ("" if result.complete else f", {result.omitted_records} omitted")
        for result in run.tool_results
    )
    return AgentDemoScenario(
        key=key,
        question=question,
        tool_calls=calls,
        tool_summaries=tool_summaries,
        tool_results=tuple(
            {
                "call_id": result.call_id,
                "name": result.name,
                "version": result.version,
                "status": result.status.value,
                "payload_bytes": result.payload_bytes,
                "complete": result.complete,
                "omitted_records": result.omitted_records,
                "error_code": result.error_code,
            }
            for result in run.tool_results
        ),
        proposed_claims=tuple(claim.claim_id for claim in run.claims),
        verified_facts=tuple(fact.text for fact in response.verified_facts),
        unsupported_claims=tuple(
            (view.claim_id, view.reasons) for view in response.unsupported_claims
        ),
        rejected_claims=tuple((view.claim_id, view.reasons) for view in response.rejected_claims),
        final_summary=response.summary,
        stop_reason=response.status.value,
        audit_run_id=run.audit.run_id,
        model_calls=run.metadata.budget.model_calls,
        tool_call_count=run.metadata.budget.tool_calls,
        charged_tokens=run.metadata.budget.charged_tokens,
        payload_bytes=run.metadata.budget.payload_bytes,
        response_json=json.loads(json.dumps(response.to_json())),
    )
