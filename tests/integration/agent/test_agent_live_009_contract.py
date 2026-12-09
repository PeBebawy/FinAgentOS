"""LIVE-009: structured financial claim contract, coverage and rejected claims.

These tests use only the scripted fake provider and the authenticated demo
workspace; no socket, credential or live model is involved.  The expected
Northwind amounts are test oracles read back from the authenticated tool
cells, not instructions to the model.
"""

from __future__ import annotations

import pytest

from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.registry import default_registry
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall
from finagentos.app.agent_service import WorkspaceAgentContext, build_agent_session
from finagentos.verify.claims import FinancialClaim, parse_claim
from finagentos.verify.verifier import ClaimStatus, verify_claims_authenticated

QUESTION = (
    "What was total revenue in November 2026? Show actual revenue, budget "
    "revenue, absolute variance and percentage variance."
)


def _cells(context: WorkspaceAgentContext) -> dict[str, dict[str, object]]:
    """Return the authenticated cells of the November revenue metric."""
    payload = context.financial_metric(metric="revenue", period="2026-11")
    raw = payload.get("cells")
    assert isinstance(raw, dict)
    cells: dict[str, dict[str, object]] = {}
    for role, cell in raw.items():
        assert isinstance(role, str)
        assert isinstance(cell, dict)
        cells[role] = cell
    return cells


def _claim(
    cells: dict[str, dict[str, object]],
    role: str,
    *,
    value: str | None = None,
    text: str | None = None,
    overrides: dict[str, object] | None = None,
    claim_type: str = "fact",
) -> dict[str, object]:
    """Build a fact claim from one authenticated cell, with optional mutation."""
    cell = cells[role]
    payload: dict[str, object] = {
        "claim_id": f"claim-{role}",
        "claim_type": claim_type,
        "text": text or f"{role} value is {cell['value']}.",
        "value": value if value is not None else cell["value"],
        "metric_identity": cell["metric_identity"],
        "account": cell["account"],
        "period": cell["period"],
        "currency": cell["currency"],
        "unit": cell["unit"],
        "comparison_basis": cell["comparison_basis"],
        "direction": cell["direction"],
        "evidence": {"cell_ids": [cell["cell_key"]], "row_ids": []},
    }
    if overrides:
        payload.update(overrides)
    return payload


def _four_claims(cells: dict[str, dict[str, object]]) -> list[dict[str, object]]:
    """Return the four independently requested aggregate claims."""
    return [
        _claim(cells, "actual", text="Actual revenue was EUR 48,100."),
        _claim(cells, "budget", text="Budget revenue was EUR 44,000."),
        _claim(cells, "variance", text="Absolute variance was EUR 4,100."),
        _claim(cells, "variance_pct", text="Percentage variance was 9.32%."),
    ]


def _session(context: WorkspaceAgentContext, name: str):
    return build_agent_session(
        context, session_id=name, provider_name="scripted-fake", model_id="fake-model"
    )


def test_claim_contract_is_in_the_system_prompt_during_finalization(
    context: WorkspaceAgentContext,
) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_financial_metric", {"metric": "revenue"})]),
            text_answer("See the verified facts.", _four_claims(_cells(context))),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-contract", AgentQuestion(QUESTION)),
        _session(context, "s-contract"),
        context,
        provider,
    )
    assert run.response.status.value == "completed"
    assert run.metadata.finalization_reason == "coverage"
    final_call = provider.calls[-1]
    assert final_call.tool_names == ()
    final_request = final_call.request_json
    assert "STRUCTURED FINANCIAL CLAIM CONTRACT" in final_request
    assert "'fact'" in final_request
    assert "metric_identity" in final_request
    assert "evidence" in final_request
    assert "financial_statement" not in final_request


def test_unsupported_financial_statement_claim_type_is_rejected(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    claims = [
        _claim(cells, role, claim_type="financial_statement")
        for role in ("actual", "budget", "variance", "variance_pct")
    ]
    provider = ScriptedProvider([text_answer("Four statements.", claims)])
    run = AgentRuntime().run(
        AgentRequest("r-type", AgentQuestion(QUESTION)),
        _session(context, "s-type"),
        context,
        provider,
    )
    assert run.response.verified_count == 0
    assert len(run.response.rejected_claims) == 4
    assert {view.reasons for view in run.response.rejected_claims} == {("unknown_claim_type",)}
    assert all(fact.status == "rejected" for fact in run.response.rejected_claims)


def test_four_requested_aggregate_claims_are_independently_verified(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_financial_metric", {"metric": "revenue"})]),
            text_answer("All four values are verified.", _four_claims(cells)),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-four", AgentQuestion(QUESTION)),
        _session(context, "s-four"),
        context,
        provider,
    )
    assert run.response.status.value == "completed"
    assert run.response.verified_count == 4
    assert run.response.answer_status == "complete_verified"
    assert run.response.financially_complete is True
    assert run.metadata.budget.model_calls == 2
    assert run.metadata.budget.tool_calls == 1
    assert run.metadata.finalization_reason == "coverage"
    assert run.response.coverage is not None and run.response.coverage.complete is True


def test_missing_budget_coverage_prevents_complete_verified(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    claims = [
        _claim(cells, "actual", text="Actual revenue was EUR 48,100."),
        _claim(cells, "variance", text="Absolute variance was EUR 4,100."),
        _claim(cells, "variance_pct", text="Percentage variance was 9.32%."),
    ]
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_financial_metric", {"metric": "revenue"})]),
            text_answer("Three of four values.", claims),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-nobudget", AgentQuestion(QUESTION)),
        _session(context, "s-nobudget"),
        context,
        provider,
    )
    assert run.response.verified_count == 3
    assert run.response.financially_complete is False
    assert run.response.answer_status == "partial_verified"
    assert run.response.coverage is not None
    assert "revenue:budget" in run.response.coverage.missing


def test_missing_percentage_coverage_prevents_complete_verified(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    claims = [
        _claim(cells, "actual", text="Actual revenue was EUR 48,100."),
        _claim(cells, "budget", text="Budget revenue was EUR 44,000."),
        _claim(cells, "variance", text="Absolute variance was EUR 4,100."),
    ]
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_financial_metric", {"metric": "revenue"})]),
            text_answer("Three of four values.", claims),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-nopct", AgentQuestion(QUESTION)),
        _session(context, "s-nopct"),
        context,
        provider,
    )
    assert run.response.verified_count == 3
    assert run.response.financially_complete is False
    assert run.response.answer_status == "partial_verified"
    assert run.response.coverage is not None
    assert "revenue:percentage" in run.response.coverage.missing


def test_all_rejected_claims_produce_an_accurate_summary(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    claims = [
        _claim(cells, role, claim_type="financial_statement")
        for role in ("actual", "budget", "variance", "variance_pct")
    ]
    provider = ScriptedProvider([text_answer("Four statements.", claims)])
    run = AgentRuntime().run(
        AgentRequest("r-summary", AgentQuestion(QUESTION)),
        _session(context, "s-summary"),
        context,
        provider,
    )
    summary = run.response.summary
    assert "4 proposed financial claims were rejected" in summary
    assert "no claim was verified" in summary
    assert "No machine-checkable financial claim was proposed" not in summary
    assert run.response.verified_count == 0
    assert run.response.answer_status != "complete_verified"


@pytest.mark.parametrize(
    ("role", "overrides"),
    [
        ("actual", {"value": "4100", "text": "Actual revenue was EUR 4,100."}),
        (
            "actual",
            {
                "metric_identity": "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:budget",
                "text": "Actual revenue was EUR 48,100.",
            },
        ),
        ("actual", {"currency": "USD", "text": "Actual revenue was EUR 48,100."}),
        ("actual", {"period": "2026-10", "text": "Actual revenue was EUR 48,100."}),
        (
            "variance",
            {"comparison_basis": "prior_vs_actual", "text": "Variance was EUR 4,100."},
        ),
        ("actual", {"direction": "favourable", "text": "Actual revenue was EUR 48,100."}),
    ],
)
def test_wrong_value_identity_currency_period_basis_or_direction_is_unsupported(
    context: WorkspaceAgentContext,
    role: str,
    overrides: dict[str, object],
) -> None:
    claim = parse_claim(_claim(_cells(context), role, overrides=overrides))
    result = verify_claims_authenticated([claim], context.fact_pack(), registry_version="test")
    assert result.verdicts[0].status is ClaimStatus.UNSUPPORTED


def test_fabricated_evidence_remains_unsupported(context: WorkspaceAgentContext) -> None:
    payload = _claim(
        _cells(context),
        "actual",
        overrides={
            "evidence": {"cell_ids": ["2026-11:leaf:REV-SUB:actual"], "row_ids": []},
            "text": "Actual revenue was EUR 48,100.",
        },
    )
    claim: FinancialClaim = parse_claim(payload)
    result = verify_claims_authenticated([claim], context.fact_pack(), registry_version="test")
    assert result.verdicts[0].status is ClaimStatus.UNSUPPORTED


def test_the_full_four_value_workflow_uses_one_tool_and_two_model_calls(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_financial_metric", {"metric": "revenue"})]),
            text_answer("All four values are verified.", _four_claims(cells)),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-efficient", AgentQuestion(QUESTION)),
        _session(context, "s-efficient"),
        context,
        provider,
    )
    assert run.metadata.budget.model_calls == 2
    assert run.metadata.budget.tool_calls == 1
    assert [trace.name for trace in run.audit.tool_traces] == ["get_financial_metric"]
    assert run.response.answer_status == "complete_verified"


def test_the_workflow_executes_only_registered_read_only_tools_without_egress(
    context: WorkspaceAgentContext,
) -> None:
    cells = _cells(context)
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_financial_metric", {"metric": "revenue"})]),
            text_answer("All four values are verified.", _four_claims(cells)),
        ]
    )
    assert provider.requires_egress is False
    run = AgentRuntime().run(
        AgentRequest("r-readonly", AgentQuestion(QUESTION)),
        _session(context, "s-readonly"),
        context,
        provider,
    )
    registry = default_registry()
    executed = [trace.name for trace in run.audit.tool_traces]
    assert executed == ["get_financial_metric"]
    for name in executed:
        manifest = registry.spec(name).to_manifest()
        assert manifest["read_only"] is True
    assert "verify_claim" not in executed
