"""The schema gate refuses a payload that asserts its own trust.

A model-supplied verification status has no place in the claim contract and
cannot reach a verdict — the verifier decides.  It is refused at the schema
gate as well as at the tool boundary, so no consumer reading a raw payload can
be misled by one.
"""

from __future__ import annotations

import pytest

from finagentos.verify.claims import (
    FORBIDDEN_CLAIM_FIELDS,
    ClaimType,
    parse_claim,
    parse_narrative_claim,
)
from finagentos.verify.errors import ClaimSchemaError


def _payload(**overrides: object) -> dict[str, object]:
    """Return a schema-complete fact claim payload."""
    payload: dict[str, object] = {
        "claim_id": "c1",
        "claim_type": "fact",
        "text": "Subscription revenue variance was EUR 4,100.00.",
        "value": "4100",
        "metric_identity": "pnl:leaf:REV-SUB:2026-11",
        "account": "REV-SUB",
        "period": "2026-11",
        "currency": "EUR",
        "unit": {"kind": "currency", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": ["2026-11:leaf:REV-SUB:variance"], "row_ids": []},
    }
    payload.update(overrides)
    return payload


def test_a_complete_claim_parses() -> None:
    """The positive control: the documented contract is accepted."""
    claim = parse_claim(_payload())
    assert claim.claim_type is ClaimType.FACT
    assert claim.canonical_value == "4100"


@pytest.mark.parametrize("field", FORBIDDEN_CLAIM_FIELDS)
def test_every_forbidden_verification_field_is_refused(field: str) -> None:
    """No assertion of trust can be smuggled into a claim payload."""
    with pytest.raises(ClaimSchemaError) as caught:
        parse_claim(_payload(**{field: "verified"}))
    assert "verification field" in str(caught.value)
    assert field in str(caught.value)


def test_a_forbidden_field_is_refused_before_the_value_is_examined() -> None:
    """The refusal does not depend on the rest of the payload being valid."""
    with pytest.raises(ClaimSchemaError):
        parse_claim({"claim_id": "c1", "status": "verified"})


def test_a_narrative_claim_cannot_assert_its_own_status() -> None:
    """The narrative path is closed the same way."""
    with pytest.raises(ClaimSchemaError):
        parse_narrative_claim(
            {
                "claim_id": "n1",
                "claim_type": "interpretation",
                "text": "Margin pressure is easing.",
                "status": "verified",
            }
        )


def test_the_forbidden_list_is_stable() -> None:
    """The refused field names are a documented, closed set."""
    assert FORBIDDEN_CLAIM_FIELDS == (
        "status",
        "verified",
        "verification",
        "verified_status",
        "is_verified",
        "trusted",
        "verdict",
    )


def test_an_unknown_claim_type_is_still_rejected() -> None:
    """Tightening one gate did not widen another."""
    with pytest.raises(ClaimSchemaError) as caught:
        parse_claim(_payload(claim_type="opinion"))
    assert "unknown claim type" in str(caught.value)
