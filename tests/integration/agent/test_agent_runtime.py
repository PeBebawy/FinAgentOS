"""B10.1/B10.6: question-to-verified-answer with scripted fake providers."""

from __future__ import annotations

import json

from conftest import variance_claim  # type: ignore[import-not-found]
from finagentos.agent.budget import BudgetLimits
from finagentos.agent.errors import ProviderError, ProviderErrorKind, StopReason
from finagentos.agent.providers.fake import (
    ScriptedProvider,
    text_answer,
    tool_turn,
    unstructured_turn,
)
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall
from finagentos.app.agent_service import build_agent_session

REQUEST = AgentRequest("req-1", AgentQuestion("How did revenue perform against budget?"))


def _clock() -> float:
    return 0.0


def test_tool_calling_workflow_produces_a_verified_fact(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer(
                "The verified variance is reported above.",
                [variance_claim()],
            ),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.response.verified_count == 1
    assert run.response.verified_facts[0].value == "4100"
    assert "budget vs actual" in run.response.verified_facts[0].text
    assert run.metadata.budget.tool_calls == 1
    assert run.metadata.budget.model_calls == 2
    assert len(run.audit.provider_calls) == 2
    assert run.audit.verified_claim_ids == ("c1",)
    # The financial value came from the kernel pack, not from the model prose.
    assert run.verification is not None
    assert run.verification.is_authenticated


def test_fabricated_value_is_unsupported(context, session) -> None:
    provider = ScriptedProvider(
        [
            text_answer(
                "The variance was much larger.",
                [variance_claim(value="9999", text="Revenue variance was EUR 9999.")],
            )
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.verified_count == 0
    assert run.response.unsupported_claims[0].reasons == ("value_mismatch",)


def test_causal_explanation_is_not_verified_by_a_correct_variance(context, session) -> None:
    causal = variance_claim(
        claim_id="c2",
        claim_type="interpretation",
        text="Marketing activity caused the revenue increase.",
        value="0",
        unit_kind="count",
        basis="none",
        direction="n_a",
        cell="",
    )
    causal["evidence"] = {"cell_ids": [], "row_ids": []}
    provider = ScriptedProvider(
        [text_answer("See the verified fact and the interpretation.", [variance_claim(), causal])]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.verified_count == 1
    assert "Marketing activity caused the revenue increase." in run.response.interpretations
    assert all(fact.claim_id != "c2" for fact in run.response.verified_facts)


def test_wrong_identity_fields_are_unsupported(context, session) -> None:
    variants = [
        variance_claim(value="4100", currency="USD", claim_id="cur"),
        variance_claim(value="4100", period="2026-10", claim_id="per"),
        variance_claim(value="4100", account="REV-SVC", claim_id="acct"),
        variance_claim(value="4100", unit_scale=3, claim_id="scale"),
        variance_claim(value="4100", basis="prior_vs_actual", claim_id="basis"),
    ]
    provider = ScriptedProvider([text_answer("comparison", variants)])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    statuses = {view.claim_id: view.status for view in run.response.unsupported_claims}
    assert set(statuses) == {"cur", "per", "acct", "scale", "basis"}
    assert run.response.verified_count == 0


def test_fabricated_evidence_is_unsupported(context, session) -> None:
    claim = variance_claim(cell="2026-11:leaf:REV-SUB:does-not-exist")
    provider = ScriptedProvider([text_answer("evidence", [claim])])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.unsupported_claims[0].reasons == ("unknown_cell_id",)


def test_forged_verification_status_is_rejected(context, session) -> None:
    claim = variance_claim()
    claim["status"] = "verified"
    provider = ScriptedProvider([text_answer("forged", [claim])])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.verified_count == 0
    assert run.response.rejected_claims[0].reasons == ("forged_verification_status",)


def test_malformed_claim_is_rejected_not_coerced(context, session) -> None:
    claim = variance_claim()
    del claim["currency"]
    provider = ScriptedProvider([text_answer("incomplete", [claim])])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.rejected_claims[0].reasons == ("incomplete_claim",)


def test_no_claims_still_returns_useful_kernel_observations(context, session) -> None:
    provider = ScriptedProvider([text_answer("I can only summarise the tool output.", [])])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.response.verified_count == 0
    assert run.response.kernel_observations == ()
    assert run.response.interpretations


def test_unknown_tool_is_refused_and_the_run_continues(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "run_sql", {"sql": "SELECT * FROM claim"})]),
            text_answer("No verified fact.", [variance_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.audit.tool_traces[0].outcome == "refused"
    assert run.audit.tool_traces[0].error_code == "E_TOOL_UNKNOWN"
    assert run.response.verified_count == 1


def test_repeated_identical_tool_calls_stop_the_loop(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_data_quality", {})]),
            tool_turn([ToolCall("t2", "get_data_quality", {})]),
            tool_turn([ToolCall("t3", "get_data_quality", {})]),
            text_answer("never reached", []),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.TOOL_LOOP_DETECTED
    assert run.response.verified_count == 0


def test_tool_call_budget_exhaustion_is_explicit(context, session) -> None:
    limited = build_agent_session(
        context,
        session_id="session-2",
        provider_name="scripted-fake",
        model_id="fake-model",
    )
    limited = type(limited)(
        session_id=limited.session_id,
        scope=limited.scope,
        provider_name=limited.provider_name,
        model_id=limited.model_id,
        prompt_version=limited.prompt_version,
        limits=BudgetLimits(max_tool_calls=1),
        external_egress_enabled=False,
    )
    provider = ScriptedProvider(
        [
            tool_turn(
                [
                    ToolCall("t1", "get_pnl", {"section": "revenue"}),
                    ToolCall("t2", "get_pnl", {"section": "cogs"}),
                ]
            ),
            text_answer("unreached", []),
        ]
    )
    run = AgentRuntime().run(REQUEST, limited, context, provider, clock=_clock)
    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    assert "tool_calls" in (run.metadata.detail or "")
    assert run.metadata.budget.tool_calls == 1


def test_model_call_budget_exhaustion_is_explicit(context, session) -> None:
    calls = [
        tool_turn([ToolCall(f"t{index}", "get_pnl", {"period": f"2026-{index + 1:02d}"})])
        for index in range(5)
    ]
    limited = type(session)(
        session_id=session.session_id,
        scope=session.scope,
        provider_name=session.provider_name,
        model_id=session.model_id,
        prompt_version=session.prompt_version,
        limits=BudgetLimits(max_model_calls=2),
        external_egress_enabled=False,
    )
    provider = ScriptedProvider([*calls, text_answer("unreached", [])])
    run = AgentRuntime().run(REQUEST, limited, context, provider, clock=_clock)
    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    assert "model_calls" in (run.metadata.detail or "")


def test_wall_clock_exhaustion_is_explicit(context, session) -> None:
    clock = 1_000.0
    limited = type(session)(
        session_id=session.session_id,
        scope=session.scope,
        provider_name=session.provider_name,
        model_id=session.model_id,
        prompt_version=session.prompt_version,
        limits=BudgetLimits(max_wall_seconds=0.5),
        external_egress_enabled=False,
    )

    def advancing() -> float:
        nonlocal clock
        clock += 1.0
        return clock

    run = AgentRuntime().run(
        REQUEST, limited, context, ScriptedProvider([text_answer("late", [])]), clock=advancing
    )
    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    assert "wall_clock" in (run.metadata.detail or "")


def test_provider_timeout_is_explicit(context, session) -> None:
    provider = ScriptedProvider(
        [ProviderError(ProviderErrorKind.TIMEOUT, "deadline", retryable=False)]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.PROVIDER_TIMEOUT


def test_one_retryable_failure_is_retried_then_succeeds(context, session) -> None:
    provider = ScriptedProvider(
        [
            ProviderError(ProviderErrorKind.RATE_LIMIT, "slow down", retryable=True),
            text_answer("ok", [variance_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.metadata.budget.retries == 1
    assert run.response.verified_count == 1


def test_retry_ceiling_is_enforced(context, session) -> None:
    errors = [
        ProviderError(ProviderErrorKind.RATE_LIMIT, "slow down", retryable=True) for _ in range(5)
    ]
    limited = type(session)(
        session_id=session.session_id,
        scope=session.scope,
        provider_name=session.provider_name,
        model_id=session.model_id,
        prompt_version=session.prompt_version,
        limits=BudgetLimits(max_retries=1),
        external_egress_enabled=False,
    )
    run = AgentRuntime().run(REQUEST, limited, context, ScriptedProvider(errors), clock=_clock)
    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    assert "retries" in (run.metadata.detail or "")


def test_external_provider_is_refused_when_egress_is_disabled(context, session) -> None:
    provider = ScriptedProvider([text_answer("leak", [])], requires_egress=True)
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.CONTEXT_UNTRUSTED
    assert "external egress" in (run.metadata.detail or "")
    assert provider.calls == []


def test_context_digest_mismatch_aborts_before_exposing_facts(context, session) -> None:
    tampered = type(session.scope)(
        workspace_id=session.scope.workspace_id,
        snapshot_id=session.scope.snapshot_id,
        state_digest="f" * 64,
        period=session.scope.period,
        comparison_basis=session.scope.comparison_basis,
        currency=session.scope.currency,
        allowed_periods=session.scope.allowed_periods,
        permitted_tools=session.scope.permitted_tools,
    )
    session_bad = type(session)(
        session_id=session.session_id,
        scope=tampered,
        provider_name=session.provider_name,
        model_id=session.model_id,
        prompt_version=session.prompt_version,
        limits=session.limits,
        external_egress_enabled=False,
    )
    provider = ScriptedProvider([text_answer("should never run", [])])
    run = AgentRuntime().run(REQUEST, session_bad, context, provider, clock=_clock)
    assert run.response.status is StopReason.CONTEXT_UNTRUSTED
    assert provider.calls == []


def test_answer_text_with_an_uncited_number_is_not_published(context, session) -> None:
    provider = ScriptedProvider([text_answer("Revenue was EUR 999999 above budget.", [])])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.interpretations == ()
    assert any("omitted" in item for item in run.response.data_quality_limitations)


def test_identical_script_produces_identical_response_and_audit(context, session) -> None:
    script = [
        tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
        text_answer("verified", [variance_claim()]),
    ]
    first = AgentRuntime().run(
        REQUEST, session, context, ScriptedProvider(list(script)), clock=_clock
    )
    second = AgentRuntime().run(
        REQUEST, session, context, ScriptedProvider(list(script)), clock=_clock
    )
    assert json.dumps(first.response.to_json(), sort_keys=True) == json.dumps(
        second.response.to_json(), sort_keys=True
    )
    assert json.dumps(first.audit.to_json(), sort_keys=True) == json.dumps(
        second.audit.to_json(), sort_keys=True
    )


def test_verify_claim_tool_is_independent(context, session) -> None:
    services_call = ToolCall("t1", "verify_claim", {"claim": variance_claim(value="9999")})
    provider = ScriptedProvider([tool_turn([services_call]), text_answer("done", [])])
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    # The tool output must have refused the fabricated value; the run does not
    # turn that refusal into a verified claim.
    assert run.response.verified_count == 0


def test_prose_final_turn_spends_one_tool_free_json_finalization(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            unstructured_turn("I'll retrieve the November 2026 P&L and budget variance data."),
            text_answer("The verified variance is reported above.", [variance_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)

    assert run.response.status is StopReason.COMPLETED
    assert run.response.financially_answered is True
    assert run.response.verified_count == 1
    assert run.metadata.budget.model_calls == 3
    # The first call offered tools, the second still did (multi-tool allowed),
    # and only the bounded finalisation call was tool-free.
    assert provider.calls[0].tool_names
    assert provider.calls[1].tool_names
    assert provider.calls[2].tool_names == ()
    assert "one JSON object" in provider.calls[2].request_json


def test_finalization_is_bounded_to_one_extra_call(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            unstructured_turn("I'll retrieve the data."),
            unstructured_turn("I'll retrieve the data now."),
            text_answer("never reached", []),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)

    assert run.response.status is StopReason.PROVIDER_ERROR
    assert run.metadata.budget.model_calls == 3
    assert len(provider.calls) == 3


def test_a_tool_call_on_the_finalization_turn_is_not_executed(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            unstructured_turn("One moment."),
            tool_turn([ToolCall("t2", "get_pnl", {})]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)

    assert run.response.status is StopReason.PROVIDER_ERROR
    assert run.metadata.budget.tool_calls == 1
    assert tuple(trace.call_id for trace in run.audit.tool_traces) == ("t1",)


def test_finalization_counts_against_the_model_call_budget(context, session) -> None:
    limited = type(session)(
        session_id=session.session_id,
        scope=session.scope,
        provider_name=session.provider_name,
        model_id=session.model_id,
        prompt_version=session.prompt_version,
        limits=BudgetLimits(max_model_calls=2),
        external_egress_enabled=False,
    )
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            unstructured_turn("I'll retrieve the data."),
            text_answer("never reached", [variance_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, limited, context, provider, clock=_clock)

    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    assert "model_calls" in (run.metadata.detail or "")
    assert run.metadata.budget.model_calls == 2
    assert len(provider.calls) == 2


def test_no_tool_and_no_claim_is_technically_complete_but_not_answered(context, session) -> None:
    provider = ScriptedProvider(
        [text_answer("I'll retrieve the November 2026 P&L and budget variance data.", [])]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)

    assert run.response.status is StopReason.COMPLETED
    assert run.response.financially_answered is False
    assert run.response.verified_count == 0
    assert run.response.to_json()["financially_answered"] is False
    assert any("not answered" in item for item in run.response.data_quality_limitations)


def test_a_legitimate_refusal_stays_complete_but_is_not_financial_success(context, session) -> None:
    provider = ScriptedProvider(
        [
            unstructured_turn("I cannot answer that from this snapshot."),
            text_answer("I cannot answer that from this snapshot.", []),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)

    assert run.response.status is StopReason.COMPLETED
    assert run.response.financially_answered is False
    assert run.response.verified_count == 0
    assert len(provider.calls) == 2
    assert provider.calls[1].tool_names == ()


def test_structured_answer_after_tools_needs_no_finalization_call(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer("The verified variance is reported above.", [variance_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)

    assert run.response.status is StopReason.COMPLETED
    assert run.response.financially_answered is True
    assert run.metadata.budget.model_calls == 2
    assert all(call.tool_names for call in provider.calls)
