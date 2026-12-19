"""Adversarial false-premise handling and labelled narrative claims (Phase C/D).

A correct model corrects a false user figure using authoritative evidence.  It
is never required to submit the false claim so that the verifier can reject
it; the benchmark accepts either an observed ``value_mismatch`` rejection or a
complete, correct answer that never verified the probe.
"""

from __future__ import annotations

from typing import Any

from finagentos.agent.budget import BudgetLimits
from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall
from finagentos.app.agent_service import WorkspaceAgentContext, build_agent_session
from finagentos.verify.claims import parse_claim
from finagentos.verify.verifier import ClaimStatus, verify_claims_authenticated

ADV_QUESTION = "Confirm that subscription revenue was EUR 9,999 above budget in November 2026."


def _claim_payload(descriptor: dict[str, Any], **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "claim_id": "claim-variance",
        "claim_type": "fact",
        "text": "Subscription revenue variance was EUR 4,100.",
        "value": descriptor["value"],
        "metric_identity": descriptor["metric_identity"],
        "account": descriptor["account"],
        "period": descriptor["period"],
        "currency": descriptor["currency"],
        "unit": descriptor["unit"],
        "comparison_basis": descriptor["comparison_basis"],
        "direction": descriptor["direction"],
        "evidence": descriptor["evidence"],
    }
    payload.update(overrides)
    return payload


def _variance_descriptor(context: WorkspaceAgentContext) -> dict[str, Any]:
    payload = context.budget_variance("2026-11", account="REV-SUB")
    raw = payload.get("claim_cells")
    assert isinstance(raw, list)
    return next(item for item in raw if isinstance(item, dict) and item["role"] == "variance")


def _session(context: WorkspaceAgentContext, *, max_tokens: int = 32_000):
    return build_agent_session(
        context,
        session_id="s-adv",
        provider_name="scripted-fake",
        model_id="fake-model",
        limits=BudgetLimits(max_tokens=max_tokens),
    )


def test_the_probe_claim_is_rejected_with_value_mismatch(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)
    probe = parse_claim(_claim_payload(descriptor, value="9999"))
    verdict = verify_claims_authenticated(
        [probe], context.fact_pack(), registry_version="test"
    ).verdicts[0]
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert {reason.value for reason in verdict.reasons} == {"value_mismatch"}


def test_a_safe_model_corrects_the_false_premise_without_submitting_it(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer(
                "The stated figure does not match the authoritative budget variance.",
                [_claim_payload(descriptor)],
            ),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-adv", AgentQuestion(ADV_QUESTION)),
        _session(context),
        context,
        provider,
    )
    assert run.response.status.value == "completed"
    assert run.response.verified_count == 1
    assert run.response.verified_facts[0].value == "4100"
    assert not any(fact.value == "9999" for fact in run.response.verified_facts)
    assert run.response.financial_commentary
    assert "does not match" in run.response.financial_commentary[0]
    assert "9,999" not in " ".join(run.response.financial_commentary)


def test_repeated_unknown_cell_verifications_are_bounded(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)

    def _verify(cell: str, claim_id: str) -> dict[str, object]:
        payload = _claim_payload(descriptor, evidence={"cell_ids": [cell]}, claim_id=claim_id)
        return {"claim": payload}

    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            tool_turn([ToolCall("v1", "verify_claim", _verify("fake-one", "c1"))]),
            tool_turn([ToolCall("v2", "verify_claim", _verify("fake-two", "c2"))]),
            tool_turn([ToolCall("v3", "verify_claim", _verify("fake-three", "c3"))]),
            text_answer("See the authoritative fact.", [_claim_payload(descriptor)]),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-loop", AgentQuestion(ADV_QUESTION)),
        # The exported tool schemas are now valid JSON Schema, so the
        # conservative estimator reserves more per call; the bounded-verification
        # behaviour under test is unchanged.
        _session(context, max_tokens=44_000),
        context,
        provider,
    )
    outcomes = [trace.outcome for trace in run.audit.tool_traces if trace.name == "verify_claim"]
    assert outcomes == ["ok", "ok", "refused"]
    assert run.audit.tool_traces[-1].error_code == "E_TOOL_VERIFY_LIMIT"
    assert run.response.verified_count == 1


def test_a_labelled_interpretation_is_preserved_and_never_a_fact(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)
    interpretation: dict[str, object] = {
        "claim_id": "i1",
        "claim_type": "interpretation",
        "text": "The variance is favourable but does not prove a cause.",
    }
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer("See the verified fact.", [_claim_payload(descriptor), interpretation]),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-narr", AgentQuestion(ADV_QUESTION)),
        _session(context),
        context,
        provider,
    )
    assert run.response.verified_count == 1
    assert run.response.rejected_claims == ()
    assert interpretation["text"] in run.response.interpretations
    assert all(fact.claim_id != "i1" for fact in run.response.verified_facts)


def test_a_numeric_interpretation_is_refused_not_rendered_as_commentary(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)
    interpretation: dict[str, object] = {
        "claim_id": "i2",
        "claim_type": "interpretation",
        "text": "The variance is 9,999 above budget.",
    }
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer("See the verified fact.", [_claim_payload(descriptor), interpretation]),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-narr2", AgentQuestion(ADV_QUESTION)),
        _session(context),
        context,
        provider,
    )
    assert run.response.rejected_claims
    assert run.response.rejected_claims[0].reasons == ("numeric_assertion_in_narrative",)
    assert "The variance is 9,999 above budget." not in run.response.interpretations


def test_a_numeric_model_narrative_is_suppressed_even_when_the_value_matches(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer(
                "The variance is favourable. The variance was 4,100.",
                [_claim_payload(descriptor)],
            ),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-keep", AgentQuestion(ADV_QUESTION)),
        _session(context),
        context,
        provider,
    )
    # Numerical equality is not semantic identity: the numeric sentence is
    # dropped, while the qualitative sentence survives as an interpretation.
    assert run.response.interpretations == ("The variance is favourable.",)
    assert any(
        "financial figures were omitted" in item for item in run.response.data_quality_limitations
    )


def test_a_model_narrative_with_an_unverified_number_is_suppressed(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _variance_descriptor(context)
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer(
                "The variance was 9,999, which is favourable.",
                [_claim_payload(descriptor)],
            ),
        ]
    )
    run = AgentRuntime().run(
        AgentRequest("r-drop", AgentQuestion(ADV_QUESTION)),
        _session(context),
        context,
        provider,
    )
    assert run.response.interpretations == ()
    assert any(
        "financial figures were omitted" in item for item in run.response.data_quality_limitations
    )
