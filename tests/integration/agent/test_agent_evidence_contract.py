"""The unified financial evidence contract (Phase B).

Every tool that returns a verifiable fact must return the *evidence key* and
the complete claim identity.  These tests build a claim from the tool's
``claim_cells`` output, mutated only in the way a hostile or mistaken model
would mutate it, and require the independent verifier to be the judge.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from finagentos.agent.providers.fake import ScriptedProvider, text_answer, tool_turn
from finagentos.agent.runtime import AgentRuntime, build_system_prompt
from finagentos.agent.types import AgentQuestion, AgentRequest, ToolCall
from finagentos.app.agent_service import WorkspaceAgentContext, build_agent_session
from finagentos.verify.claims import parse_claim
from finagentos.verify.verifier import ClaimStatus, VerificationResult, verify_claims_authenticated


def _claim_payload(descriptor: dict[str, Any], **overrides: object) -> dict[str, object]:
    """Copy a tool descriptor into a fact-claim payload."""
    payload: dict[str, object] = {
        "claim_id": f"claim-{descriptor['role']}",
        "claim_type": "fact",
        "text": f"Verified {descriptor['role']} value {descriptor['value']}.",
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


def _verdict(context: WorkspaceAgentContext, descriptor: dict[str, Any], **overrides: object):
    claim = parse_claim(_claim_payload(descriptor, **overrides))
    result: VerificationResult = verify_claims_authenticated(
        [claim], context.fact_pack(), registry_version="test"
    )
    return result.verdicts[0]


def _claim_cells(payload: dict[str, object]) -> list[dict[str, Any]]:
    raw = payload.get("claim_cells")
    assert isinstance(raw, list) and raw
    return [item for item in raw if isinstance(item, dict)]


def test_budget_variance_exposes_the_real_evidence_key_not_only_an_identity(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.budget_variance("2026-11", account="REV-SUB")
    items = payload.get("items")
    assert isinstance(items, list) and items
    item = items[0]
    assert isinstance(item, dict)
    cells = item["cells"]
    assert isinstance(cells, dict)
    for role, cell_key in cells.items():
        assert isinstance(role, str)
        assert context.fact_pack().cell(str(cell_key)) is not None, role
    variance = next(c for c in _claim_cells(payload) if c["role"] == "variance")
    # The kernel line identity is not the evidence key: this is the bug the
    # live benchmark exposed.
    assert variance["cell_key"] != variance["metric_identity"]
    assert variance["cell_key"].endswith(":variance")
    assert _verdict(context, variance).status is ClaimStatus.VERIFIED


@pytest.mark.parametrize("role", ["actual", "budget", "variance", "percentage"])
def test_every_budget_variance_role_is_independently_verifiable(
    context: WorkspaceAgentContext, role: str
) -> None:
    payload = context.budget_variance("2026-11", account="REV-SUB")
    items = payload.get("items")
    assert isinstance(items, list) and items
    item = items[0]
    assert isinstance(item, dict)
    cells = item["cells"]
    assert isinstance(cells, dict)
    cell_key = str(cells[role])
    cell = context.fact_pack().cell(cell_key)
    assert cell is not None and cell.value is not None
    descriptor = {
        "role": role,
        "metric_identity": cell.metric_identity,
        "cell_key": cell.cell_key,
        "account": cell.account_id,
        "period": cell.period,
        "currency": cell.currency,
        "unit": {"kind": cell.unit.kind.value, "scale": cell.unit.scale},
        "comparison_basis": cell.comparison_basis.value,
        "direction": cell.direction.value,
        "value": str(cell.value),
        "evidence": {"cell_ids": [cell_key]},
    }
    assert _verdict(context, descriptor).status is ClaimStatus.VERIFIED


def test_contribution_descriptors_are_complete_and_verifiable(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.cost_drivers("2026-11")
    descriptors = _claim_cells(payload)
    assert len(descriptors) == payload["total_count"]
    top = max(
        descriptors,
        key=lambda item: abs(Decimal(str(item["value"]))),
    )
    assert top["metric_identity"].startswith("contribution:")
    assert top["cell_key"].endswith(":impact")
    assert top["account"] == "REV-SUB"
    assert _verdict(context, top).status is ClaimStatus.VERIFIED


def test_decomposition_components_and_total_variance_verify(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.decomposition("2026-11", account="REV-SUB")
    descriptors = {item["role"]: item for item in _claim_cells(payload)}
    assert {"rate", "volume", "unexplained", "variance"} <= set(descriptors)
    for descriptor in descriptors.values():
        if descriptor["value"] is None:
            continue
        assert _verdict(context, descriptor).status is ClaimStatus.VERIFIED


def test_compare_periods_publishes_each_side_actual_cell(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.compare_periods(
        metric="REV-SUB", period="2026-11", basis="prior_vs_actual", prior_period="2026-10"
    )
    descriptors = {item["role"]: item for item in _claim_cells(payload)}
    assert set(descriptors) == {"current", "prior"}
    assert descriptors["current"]["period"] == "2026-11"
    assert descriptors["prior"]["period"] == "2026-10"
    assert descriptors["current"]["metric_identity"] != descriptors["prior"]["metric_identity"]
    for descriptor in descriptors.values():
        assert _verdict(context, descriptor).status is ClaimStatus.VERIFIED


def test_window_summary_claim_cell_verifies_against_the_authenticated_pack(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.window_summary(metric="cogs", window="qtd")
    by_role = {item["role"]: item for item in _claim_cells(payload)}
    assert "actual" in by_role
    assert by_role["actual"]["value"] == payload["actual"]
    assert _verdict(context, by_role["actual"]).status is ClaimStatus.VERIFIED


def test_source_evidence_returns_a_submittable_claim_cell(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.source_evidence(cell_key="2026-11:leaf:REV-SUB:variance")
    descriptor = payload.get("claim_cell")
    assert isinstance(descriptor, dict)
    assert descriptor["cell_key"] == "2026-11:leaf:REV-SUB:variance"
    assert _verdict(context, descriptor).status is ClaimStatus.VERIFIED


def test_metric_and_margin_descriptors_all_verify(context: WorkspaceAgentContext) -> None:
    for metric in ("revenue", "gross_margin"):
        payload = context.financial_metric(metric=metric, period="2026-11")
        for descriptor in _claim_cells(payload):
            if descriptor["value"] is None:
                continue
            assert _verdict(context, descriptor).status is ClaimStatus.VERIFIED


def test_a_fabricated_cell_key_is_rejected_even_with_a_correct_value(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = _claim_cells(context.budget_variance("2026-11", account="REV-SUB"))[0]
    fabricated = f"{descriptor['cell_key']}-invented"
    verdict = _verdict(context, descriptor, evidence={"cell_ids": [fabricated]})
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert "unknown_cell_id" in {reason.value for reason in verdict.reasons}


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"account": "REV-SVC"}, "account_mismatch"),
        ({"period": "2026-10"}, "period_mismatch"),
        ({"currency": "USD"}, "currency_mismatch"),
        ({"unit": {"kind": "currency", "scale": 3}}, "unit_mismatch"),
        ({"comparison_basis": "prior_vs_actual"}, "basis_mismatch"),
        ({"direction": "unfavourable"}, "direction_mismatch"),
        (
            {
                "metric_identity": (
                    "contribution:2026-11:contribution:operating_result:REV-SVC:impact"
                )
            },
            "metric_mismatch",
        ),
    ],
)
def test_wrong_identity_fields_are_rejected(
    context: WorkspaceAgentContext, overrides: dict[str, object], reason: str
) -> None:
    descriptor = _claim_cells(context.cost_drivers("2026-11"))[0]
    verdict = _verdict(context, descriptor, **overrides)
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert reason in {item.value for item in verdict.reasons}


def test_an_unavailable_value_is_explicit_and_not_rendered_as_zero(
    context: WorkspaceAgentContext,
) -> None:
    payload = context.budget_variance("2026-11", account="REV-PARTNER")
    percentage = next(item for item in _claim_cells(payload) if item["role"] == "percentage")
    assert percentage["value"] is None
    assert percentage["value_reason"] == "zero_budget"
    assert percentage["evidence"]["cell_ids"]


def test_the_model_prompt_never_contains_a_golden_answer(
    context: WorkspaceAgentContext,
) -> None:
    session = build_agent_session(
        context, session_id="s-prompt", provider_name="scripted-fake", model_id="fake-model"
    )
    prompt = build_system_prompt(session, ("get_financial_metric", "verify_claim"))
    for golden in ("48100", "48,100", "-22085", "22,085", "0.09318", "4100"):
        assert golden not in prompt


def test_a_contribution_answer_built_from_claim_cells_is_verified_and_covered(
    context: WorkspaceAgentContext,
) -> None:
    descriptor = next(
        item
        for item in _claim_cells(context.cost_drivers("2026-11"))
        if item["account"] == "REV-SUB"
    )
    provider = ScriptedProvider(
        [
            tool_turn([ToolCall("t1", "get_cost_drivers", {"period": "2026-11"})]),
            text_answer(
                "The largest favourable contribution was subscription revenue.",
                [_claim_payload(descriptor)],
            ),
        ]
    )
    session = build_agent_session(
        context, session_id="s-contract", provider_name="scripted-fake", model_id="fake-model"
    )
    run = AgentRuntime().run(
        AgentRequest(
            "r-contract",
            AgentQuestion(
                "Which account contributed most favourably to the operating result variance?"
            ),
        ),
        session,
        context,
        provider,
    )
    assert run.response.status.value == "completed"
    assert run.response.verified_count == 1
    assert run.metadata.budget.model_calls == 2
    assert run.response.coverage is not None
    assert run.response.coverage.complete is True
    assert run.response.coverage.covered == ("contribution",)
