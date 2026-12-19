"""A kernel-reported limitation must reach the user, not only the tool payload.

Both defects here were observed in the historical 30-case live benchmark:

* BV-05 asked for a percentage variance where the budget is zero.  The kernel
  reported ``zero_budget`` and the tool payload contained the explicit
  sentence, but the user-visible response never said the relative variance was
  undefined — and a numeric narrative is suppressed, so the disclosure was lost.
* CD-04 asked for a decomposition.  The deterministic caveat existed but used a
  different wording, so the required "not a proven cause" disclosure was absent.

The fix copies the kernel's own sentence into the response limitations; it
computes nothing.
"""

from __future__ import annotations

from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.runtime import AgentRuntime
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall
from finagentos.app.agent_service import WorkspaceAgentContext, build_agent_session


def _run(context: WorkspaceAgentContext, question: str, provider: ScriptedProvider):
    session = build_agent_session(
        context, session_id="s-disclosure", provider_name="scripted-fake", model_id="fake-model"
    )
    return AgentRuntime().run(
        AgentRequest("r-disclosure", AgentQuestion(question)), session, context, provider
    )


def test_zero_budget_disclosure_reaches_the_user(
    context: WorkspaceAgentContext,
) -> None:
    """A zero comparison means the percentage is undefined, and the user is told."""
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_budget_variance", {"account": "REV-PARTNER"})]),
            text_answer("See the authoritative variance above."),
        ]
    )
    run = _run(context, "What was the percentage variance for partner revenue?", provider)
    limitations = " ".join(run.response.data_quality_limitations)
    assert "comparison amount is zero" in limitations
    assert "undefined" in limitations
    # The response still reports no verified claim: the disclosure is not a fact.
    assert run.response.verified_count == 0


def test_zero_budget_disclosure_is_not_invented_without_the_tool(
    context: WorkspaceAgentContext,
) -> None:
    """Without the tool call there is no kernel statement to copy."""
    provider = ScriptedProvider([text_answer("No observation was retrieved.")])
    run = _run(context, "What was the percentage variance for partner revenue?", provider)
    limitations = " ".join(run.response.data_quality_limitations)
    assert "comparison amount is zero" not in limitations


def test_decomposition_caveat_states_the_causal_limit() -> None:
    """The deterministic decomposition caveat carries the documented phrase.

    A caveat is emitted only when a verified decomposition fact exists, so this
    is asserted at the commentary layer (see
    ``test_agent_commentary.py::test_decomposition_commentary_keeps_the_causal_limit``
    for the verified-fact path).
    """
    from finagentos.agent.commentary import build_financial_commentary
    from finagentos.agent.response_types import VerifiedFact

    fact = VerifiedFact(
        claim_id="c1",
        metric_identity="decomposition:REV-SUB:2026-11:rate",
        account_id="REV-SUB",
        account_name="Subscription revenue",
        period="2026-11",
        currency="EUR",
        value="1100",
        unit="currency",
        comparison_basis="budget_vs_actual",
        direction="favourable",
        text="The rate effect was EUR 1,100.00.",
        cell_ids=("2026-11:decomposition:REV-SUB:rate",),
    )
    commentary = " ".join(build_financial_commentary((fact,)))
    assert "not a proven cause" in commentary
    assert "arithmetic decomposition" in commentary
