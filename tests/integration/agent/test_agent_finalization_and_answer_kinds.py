"""Finalisation reliability, provider diagnostics and typed answer kinds.

These tests cover the four recurring Sprint-2 failure shapes without any
network call: a malformed structured final answer, a truncated/unsupported
provider turn, an ambiguous question that must be clarified and an
unsupported question that must be refused.  A model is scripted; the
independent verifier is the real one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace

import pytest

from finagentos.agent.budget import BudgetLimits
from finagentos.agent.coverage import (
    CoverageReport,
    expected_requirements,
    observed_coverage,
)
from finagentos.agent.errors import (
    ProviderError,
    ProviderErrorDetail,
    ProviderErrorKind,
    StopReason,
)
from finagentos.agent.providers.base import (
    ChatMessage,
    ChatRole,
    ProviderCapabilities,
    ProviderRequest,
    ProviderResponse,
    ToolDefinition,
)
from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.providers.http import HttpResponse
from finagentos.agent.providers.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleProvider,
)
from finagentos.agent.response import classify_answer
from finagentos.agent.response_types import AnswerKind
from finagentos.agent.runtime import AgentRuntime, build_system_prompt
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall

REQUEST = AgentRequest("req-1", AgentQuestion("How did revenue perform against budget?"))


def _clock() -> float:
    return 0.0


def _revenue_claim() -> dict[str, object]:
    """Return a claim bound to the authenticated November revenue actual cell."""
    identity = "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:actual"
    return {
        "claim_id": "c1",
        "claim_type": "fact",
        "text": "Total revenue for 2026-11 was EUR 48100.",
        "value": "48100",
        "metric_identity": identity,
        "account": None,
        "period": "2026-11",
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "none",
        "direction": "n_a",
        "evidence": {"cell_ids": [identity], "row_ids": []},
    }


def _revenue_turn(period: str = "2026-11") -> ProviderResponse:
    return tool_turn(
        [ToolCall(f"t-{period}", "get_financial_metric", {"metric": "revenue", "period": period})]
    )


# -- provider diagnostics --------------------------------------------------


@dataclass
class _Transport:
    """Return one scripted HTTP body; record no credential."""

    body: object
    calls: list[dict[str, object]] = field(default_factory=list)

    def request(self, url, *, method, headers, body, timeout):
        self.calls.append(json.loads(body))
        payload = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return HttpResponse(status=200, headers={}, body=payload)


def _provider(transport: _Transport) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        OpenAICompatibleConfig(
            provider_id="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            model="test-model",
            api_key=None,
            api_key_env=None,
            timeout_seconds=2.0,
            capabilities=ProviderCapabilities(),
            transport=transport,
        )
    )


def _request(*, tools: bool) -> ProviderRequest:
    definition = ToolDefinition(
        name="get_pnl",
        description="read-only test tool",
        input_schema={
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    )
    return ProviderRequest(
        model="test-model",
        messages=(
            ChatMessage(ChatRole.SYSTEM, "system"),
            ChatMessage(ChatRole.USER, "How did revenue perform?"),
        ),
        tools=(definition,) if tools else (),
        max_output_tokens=256,
    )


def _choice(body: dict[str, object], *, finish_reason: object = None) -> dict[str, object]:
    return {"choices": [{"message": body, "finish_reason": finish_reason}]}


def _detail(body: object, *, tools: bool = False) -> ProviderErrorDetail | None:
    with pytest.raises(ProviderError) as caught:
        _provider(_Transport(body)).complete(_request(tools=tools))
    return caught.value.detail


def test_invalid_json_is_reported_distinctly() -> None:
    assert _detail({"choices": [{"message": {"content": "not json"}}]}) is (
        ProviderErrorDetail.INVALID_JSON
    )


def test_missing_answer_field_is_reported_distinctly() -> None:
    assert _detail(_choice({"content": '{"claims": []}'})) is (
        ProviderErrorDetail.MISSING_STRUCTURED_FIELDS
    )


def test_non_list_claims_is_an_invalid_container() -> None:
    assert _detail(_choice({"content": '{"answer": "x", "claims": {}}'})) is (
        ProviderErrorDetail.INVALID_CLAIM_CONTAINER
    )


def test_truncated_output_is_reported_distinctly() -> None:
    assert _detail(
        _choice({"content": '{"answer": "x", "claims": []}'}, finish_reason="length")
    ) is (ProviderErrorDetail.TRUNCATED_OUTPUT)


def test_unexpected_finish_reason_is_reported_distinctly() -> None:
    assert (
        _detail(
            _choice({"content": '{"answer": "x", "claims": []}'}, finish_reason="content_filter")
        )
        is ProviderErrorDetail.UNEXPECTED_FINISH_REASON
    )


def test_empty_tool_free_response_is_reported_distinctly() -> None:
    assert _detail(_choice({"content": "   "})) is ProviderErrorDetail.EMPTY_RESPONSE


def test_malformed_native_tool_call_is_reported_distinctly() -> None:
    body = _choice({"content": "", "tool_calls": [{"id": 1, "function": "x"}]})
    assert _detail(body, tools=True) is ProviderErrorDetail.UNSUPPORTED_TOOL_FORMAT


def test_diagnostics_carry_the_subcategory_and_no_response_body() -> None:
    provider = _provider(_Transport(_choice({"content": "not json"})))
    with pytest.raises(ProviderError) as caught:
        provider.complete(_request(tools=False))
    diagnostics = caught.value.diagnostics
    assert diagnostics is not None
    assert diagnostics.detail is ProviderErrorDetail.INVALID_JSON
    payload = diagnostics.to_json()
    assert payload["detail"] == "invalid_json"
    assert "not json" not in json.dumps(payload)


# -- bounded repair --------------------------------------------------------


def test_malformed_final_answer_is_repaired_once_and_verified(context, session) -> None:
    provider = ScriptedProvider(
        [
            _revenue_turn(),
            ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "the final answer is not the documented structured JSON object",
                detail=ProviderErrorDetail.INVALID_JSON,
            ),
            text_answer("The verified revenue is reported above.", [_revenue_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.response.verified_count == 1
    assert run.response.answer_kind is AnswerKind.PARTIAL_ANSWER
    assert run.metadata.finalization_reason == "malformed_structured_output"
    assert run.metadata.budget.model_calls == 3
    # The repair turn offered no tool.
    assert provider.calls[-1].tool_names == ()


def test_repair_is_not_repeated(context, session) -> None:
    broken = ProviderError(
        ProviderErrorKind.BAD_RESPONSE,
        "not JSON",
        detail=ProviderErrorDetail.INVALID_JSON,
    )
    provider = ScriptedProvider(
        [
            _revenue_turn(),
            broken,
            broken,
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.PROVIDER_ERROR
    assert run.response.answer_kind is AnswerKind.PROVIDER_FAILURE
    assert run.response.verified_count == 0
    assert run.metadata.budget.model_calls == 3


def test_truncated_output_is_not_repaired(context, session) -> None:
    provider = ScriptedProvider(
        [
            _revenue_turn(),
            ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "truncated",
                detail=ProviderErrorDetail.TRUNCATED_OUTPUT,
            ),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.PROVIDER_ERROR
    assert run.metadata.budget.model_calls == 2


def test_repair_is_charged_against_the_model_call_budget(context, session) -> None:
    provider = ScriptedProvider(
        [
            _revenue_turn(),
            ProviderError(
                ProviderErrorKind.BAD_RESPONSE,
                "not JSON",
                detail=ProviderErrorDetail.INVALID_JSON,
            ),
            text_answer("unused", [_revenue_claim()]),
        ]
    )
    limits = BudgetLimits(max_model_calls=2, max_tool_calls=4, max_tokens=200_000)
    limited = replace(session, limits=limits)
    run = AgentRuntime().run(REQUEST, limited, context, provider, clock=_clock)
    assert run.response.status is StopReason.BUDGET_EXHAUSTED
    assert run.response.answer_kind is AnswerKind.RESOURCE_EXHAUSTED
    assert run.metadata.budget.model_calls == 2


# -- typed answer kinds ----------------------------------------------------


def test_completed_clarification_has_no_invented_fact(context, session) -> None:
    question = "How are we tracking overall this quarter, roughly?"
    request = AgentRequest("req-clarify", AgentQuestion(question))
    provider = ScriptedProvider(
        [
            text_answer(
                "I can answer that precisely, but I need one clarification: which "
                "metric and which period should I use?",
                [],
                response_kind="clarification",
            )
        ]
    )
    run = AgentRuntime().run(request, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.response.verified_count == 0
    assert run.response.answer_kind is AnswerKind.CLARIFICATION_REQUIRED
    assert run.response.financially_answered is False


def test_completed_unsupported_request_is_not_a_financial_success(context, session) -> None:
    request = AgentRequest("req-unsupported", AgentQuestion("What was the closing share price?"))
    provider = ScriptedProvider(
        [
            text_answer(
                "This workspace does not contain a share price or any market data; "
                "no value can be reported.",
                [],
                response_kind="unsupported",
            )
        ]
    )
    run = AgentRuntime().run(request, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.response.answer_kind is AnswerKind.UNSUPPORTED_REQUEST
    assert run.response.financially_answered is False


def test_provider_failure_outranks_an_advisory_answer() -> None:
    assert (
        classify_answer(
            status=StopReason.PROVIDER_ERROR,
            verified_count=0,
            coverage=None,
            model_response_kind="clarification",
        )
        is AnswerKind.PROVIDER_FAILURE
    )


def test_budget_exhaustion_outranks_a_verified_fact() -> None:
    assert (
        classify_answer(
            status=StopReason.BUDGET_EXHAUSTED,
            verified_count=3,
            coverage=None,
            model_response_kind="answer",
        )
        is AnswerKind.RESOURCE_EXHAUSTED
    )


def test_partial_coverage_is_a_partial_answer() -> None:
    coverage = CoverageReport(
        status="partial",
        requirements=(),
        covered=("revenue:actual",),
        missing=("revenue:variance",),
        verified_count=1,
    )
    assert (
        classify_answer(
            status=StopReason.COMPLETED,
            verified_count=1,
            coverage=coverage,
            model_response_kind="answer",
        )
        is AnswerKind.PARTIAL_ANSWER
    )


def test_full_coverage_with_a_verified_fact_is_an_answer() -> None:
    coverage = CoverageReport(
        status="complete",
        requirements=(),
        covered=("revenue:actual",),
        missing=(),
        verified_count=1,
    )
    assert (
        classify_answer(
            status=StopReason.COMPLETED,
            verified_count=1,
            coverage=coverage,
            model_response_kind="answer",
        )
        is AnswerKind.ANSWER
    )


def test_a_model_cannot_downgrade_a_verified_answer_to_a_clarification() -> None:
    coverage = CoverageReport(
        status="complete",
        requirements=(),
        covered=("revenue:actual",),
        missing=(),
        verified_count=1,
    )
    assert (
        classify_answer(
            status=StopReason.COMPLETED,
            verified_count=1,
            coverage=coverage,
            model_response_kind="clarification",
        )
        is AnswerKind.ANSWER
    )


def test_rejected_numeric_claims_are_not_relabelled_as_a_clarification() -> None:
    assert (
        classify_answer(
            status=StopReason.COMPLETED,
            verified_count=0,
            coverage=None,
            model_response_kind="clarification",
            claims_submitted=1,
        )
        is AnswerKind.UNAVAILABLE_VALUE
    )


# -- period-window coverage ------------------------------------------------


def test_a_multi_month_question_is_not_a_single_monthly_requirement() -> None:
    assert (
        expected_requirements("What was cost of goods sold in the two months to November 2026?")
        == ()
    )
    assert (
        expected_requirements("total cost of sales for the last two months ending in 2026-11") == ()
    )


def test_a_single_month_question_is_still_a_monthly_requirement() -> None:
    requirements = expected_requirements("What was cost of goods sold in November 2026?")
    assert len(requirements) == 1
    assert requirements[0].metric == "cogs"
    assert requirements[0].period == "2026-11"


def test_single_month_evidence_does_not_force_finalisation_of_a_window_question(
    context, session
) -> None:
    request = AgentRequest(
        "req-window",
        AgentQuestion("What was cost of goods sold in the two months to November 2026?"),
    )
    provider = ScriptedProvider(
        [
            tool_turn(
                [ToolCall("t1", "get_financial_metric", {"metric": "cogs", "period": "2026-10"})]
            ),
            tool_turn(
                [ToolCall("t2", "get_financial_metric", {"metric": "cogs", "period": "2026-11"})]
            ),
            text_answer("Cost of goods sold for each month is reported above.", []),
        ]
    )
    run = AgentRuntime().run(request, session, context, provider, clock=_clock)
    assert run.response.status is StopReason.COMPLETED
    assert run.metadata.finalization_reason != "coverage"
    assert len(run.tool_results) == 2


def test_window_tool_is_documented_for_multi_month_spans() -> None:
    from finagentos.agent.registry import default_registry

    description = default_registry().spec("get_window_summary").description
    assert "two months to November" in description
    assert "Never sum monthly results" in description


def test_prompt_explains_clarification_and_unsupported_kinds(context, session) -> None:
    prompt = build_system_prompt(session, ("get_financial_metric",))
    assert "response_kind" in prompt
    assert "clarification" in prompt
    assert "unsupported" in prompt
    assert "percentage points" in prompt


def test_observed_coverage_is_empty_for_a_window_question() -> None:
    requirements = expected_requirements(
        "What were total operating expenses for the last two months to November 2026?"
    )
    assert observed_coverage(
        requirements, [{"metric_identity": "aggregate:pnl:month:opex:2026-11"}]
    ) is (False)
