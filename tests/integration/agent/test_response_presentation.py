"""B11.1: verified claims render as readable financial statements."""

from __future__ import annotations

from conftest import variance_claim  # type: ignore[import-not-found]
from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall


def _clock() -> float:
    return 0.0


REQUEST = AgentRequest("req-presentation", AgentQuestion("How did revenue perform?"))


def test_verified_fact_is_a_readable_statement_without_cell_identifiers(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-SUB"})]),
            text_answer("See the verified fact.", [variance_claim()]),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    fact = run.response.verified_facts[0]
    assert "Subscription revenue" in fact.text
    assert "EUR 4,100.00" in fact.text
    assert "November 2026" in fact.text
    assert "budget vs actual" in fact.text
    assert "favourable" in fact.text
    # The technical cell identifier is structured data, never the headline.
    assert "pnl:leaf" not in fact.text
    assert "2026-11:leaf" not in fact.text
    assert fact.value == "4100"
    assert fact.account_name == "Subscription revenue"
    assert fact.formatted_value == "EUR 4,100.00"


def test_evidence_question_produces_a_useful_observation(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn(
                [
                    ToolCall(
                        "t1",
                        "get_source_evidence",
                        {"cell_key": "2026-11:leaf:REV-SUB:variance"},
                    )
                ]
            ),
            text_answer("Source evidence is reported above.", []),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    assert run.response.verified_facts == ()
    observed = " ".join(run.response.kernel_observations)
    assert "Source evidence for" in observed
    assert "source rows" in observed
    assert "0 of 0" not in run.response.summary
    assert "No machine-checkable financial claim was proposed" in run.response.summary


def test_data_quality_question_produces_a_useful_observation(context, session) -> None:
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_data_quality", {})]),
            text_answer("Data quality is reported above.", []),
        ]
    )
    run = AgentRuntime().run(REQUEST, session, context, provider, clock=_clock)
    observed = " ".join(run.response.kernel_observations)
    assert "Data quality 2026-11" in observed
    assert "rows read" in observed
    assert "accepted" in observed
