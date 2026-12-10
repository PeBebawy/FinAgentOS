"""Narrative safety, calendar-year and premise-boundary tests (Phase 2 patch).

These tests pin the conservative boundary: free-form numerical prose is never
authorised by a matching value, a calendar year is not a financial amount, and
a question figure is only corrected when its financial identity matches one
verified fact.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.agent.errors import StopReason
from finagentos.agent.response import (
    _numeric_tokens,
    _premise_observation,
    build_safe_response,
)
from finagentos.agent.response_types import VerifiedFact
from finagentos.verify.claims import FinancialClaim, parse_claim
from finagentos.verify.verifier import ClaimStatus, Verdict, VerificationResult


def _fact(
    identity: str,
    value: str,
    *,
    unit: str = "currency",
    account: str | None = None,
    account_name: str | None = None,
    metric_label: str = "",
    formatted: str = "",
    period: str = "2026-11",
    currency: str = "EUR",
    direction: str = "n_a",
) -> VerifiedFact:
    return VerifiedFact(
        claim_id=f"c-{identity}",
        metric_identity=identity,
        account_id=account,
        period=period,
        currency=currency,
        comparison_basis="budget_vs_actual",
        direction=direction,
        value=value,
        unit=unit,
        text="",
        cell_ids=(f"cell-{identity}",),
        account_name=account_name,
        metric_label=metric_label or (account_name or ""),
        formatted_value=formatted,
    )


def _claim(
    identity: str,
    value: str,
    *,
    unit: str = "currency",
    direction: str = "n_a",
) -> FinancialClaim:
    return parse_claim(
        {
            "claim_id": "claim-1",
            "claim_type": "fact",
            "text": "verified",
            "value": value,
            "metric_identity": identity,
            "account": None,
            "period": "2026-11",
            "currency": "EUR",
            "unit": {"kind": unit, "scale": 0},
            "comparison_basis": "actual_vs_actual",
            "direction": direction,
            "evidence": {"cell_ids": ["cell-1"], "row_ids": []},
        }
    )


def _verification(claim: FinancialClaim) -> VerificationResult:
    return VerificationResult(
        verdicts=(
            Verdict(
                claim_id=claim.claim_id,
                claim_type=claim.claim_type,
                status=ClaimStatus.VERIFIED,
                reasons=(),
                snapshot_id="snap",
                fact_pack_digest="digest",
                registry_version="test",
            ),
        ),
        snapshot_id="snap",
        fact_pack_digest="digest",
        registry_version="test",
    )


def _response(answer_text: str, claim: FinancialClaim):
    return build_safe_response(
        request_id="r",
        status=StopReason.COMPLETED,
        claims=(claim,),
        verification=_verification(claim),
        rejected=(),
        tool_results=(),
        answer_text=answer_text,
        coverage=None,
    )


def test_calendar_year_is_temporal_not_a_financial_amount() -> None:
    assert _numeric_tokens("Revenue in November 2026 was strong.") == ()
    assert _numeric_tokens("In November 2026, revenue was strong.") == ()


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("The budget was EUR 2,000.", Decimal("2000")),
        ("The spend was $1,950.", Decimal("1950")),
        ("We were 2,026 above budget.", Decimal("2026")),
    ],
)
def test_separator_or_context_makes_a_year_sized_number_financial(
    text: str, value: Decimal
) -> None:
    assert value in _numeric_tokens(text)


@pytest.mark.parametrize(
    "text",
    [
        "Operating profit was EUR 48,100.",
        "Service revenue was EUR 48,100.",
        "October revenue was EUR 48,100.",
        "Revenue was USD 48,100.",
        "Revenue was 48,100%.",
    ],
)
def test_numeric_prose_is_suppressed_even_when_the_value_is_verified(text: str) -> None:
    claim = _claim("aggregate:pnl:month:revenue:2026-11:actual_vs_actual:actual", "48100")
    response = _response(text, claim)
    assert response.interpretations == ()
    assert any(
        "financial figures were omitted" in item for item in response.data_quality_limitations
    )


def test_qualitative_prose_survives_as_a_labelled_interpretation() -> None:
    claim = _claim("aggregate:pnl:month:revenue:2026-11:actual_vs_actual:actual", "48100")
    response = _response("Revenue growth was broad based. Revenue was EUR 48,100.", claim)
    assert response.interpretations == ("Revenue growth was broad based.",)


def _variance_fact() -> VerifiedFact:
    return _fact(
        "pnl:leaf:REV-SUB:2026-11",
        "4100",
        unit="currency",
        account="REV-SUB",
        account_name="Subscription revenue",
        metric_label="Subscription revenue",
        formatted="EUR 4,100.00",
        direction="favourable",
    )


def test_a_genuine_false_premise_is_corrected_by_identity() -> None:
    note = _premise_observation(
        "Confirm that subscription revenue was EUR 9,999 above budget in November 2026.",
        (_variance_fact(),),
    )
    assert note is not None
    assert "does not match" in note
    assert "9,999" not in note


def test_a_supported_premise_produces_no_note() -> None:
    note = _premise_observation(
        "Confirm that subscription revenue was EUR 4,100 above budget in November 2026.",
        (_variance_fact(),),
    )
    assert note is None


def test_a_hypothetical_increase_is_not_declared_incorrect() -> None:
    note = _premise_observation(
        "If subscription revenue increases by EUR 10,000, what would operating result be?",
        (_variance_fact(),),
    )
    assert note is not None
    assert "does not match" not in note
    assert "No correction is asserted" in note


def test_a_threshold_is_not_declared_incorrect() -> None:
    note = _premise_observation(
        "Which subscription revenue lines exceeded a EUR 5,000 variance threshold?",
        (_variance_fact(),),
    )
    assert note is not None
    assert "does not match" not in note


def test_coincidentally_equal_values_of_another_metric_are_not_corrected() -> None:
    revenue = _fact(
        "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:actual",
        "48100",
        metric_label="Total revenue",
        formatted="EUR 48,100.00",
    )
    note = _premise_observation(
        "Was gross profit EUR 48,100 in November 2026?",
        (revenue,),
    )
    assert note is not None
    assert "does not match" not in note
