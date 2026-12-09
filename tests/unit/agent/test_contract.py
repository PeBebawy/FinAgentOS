"""LIVE-009: the model-facing contract is derived from the real parser."""

from __future__ import annotations

import json

from finagentos.agent.contract import (
    CLAIM_CONTRACT_VERSION,
    claim_contract,
    render_claim_contract,
)
from finagentos.verify.claims import (
    CLAIM_REQUIRED_FIELDS,
    ClaimType,
    ComparisonBasis,
    Direction,
    UnitKind,
    parse_claim,
)


def test_contract_vocabulary_matches_the_parser_enums() -> None:
    contract = claim_contract()
    assert contract["contract_version"] == CLAIM_CONTRACT_VERSION
    assert contract["claim_types"] == [item.value for item in ClaimType]
    assert contract["required_fields"] == list(CLAIM_REQUIRED_FIELDS)
    assert contract["unit_kinds"] == [item.value for item in UnitKind]
    assert contract["comparison_bases"] == [item.value for item in ComparisonBasis]
    assert contract["directions"] == [item.value for item in Direction]


def test_rendered_contract_names_every_wire_value_and_required_field() -> None:
    text = render_claim_contract()
    for claim_type in ClaimType:
        assert f"'{claim_type.value}'" in text
    for unit_kind in UnitKind:
        assert unit_kind.value in text
    for basis in ComparisonBasis:
        assert f"'{basis.value}'" in text
    for direction in Direction:
        assert f"'{direction.value}'" in text
    for field in CLAIM_REQUIRED_FIELDS:
        assert field in text


def test_rendered_contract_does_not_offer_an_unsupported_claim_type() -> None:
    text = render_claim_contract()
    assert "financial_statement" not in text


def test_generic_example_is_schema_valid_and_not_a_northwind_fact() -> None:
    text = render_claim_contract()
    head, _, example_text = text.partition("Generic example: ")
    assert head and example_text
    example = json.loads(example_text)
    claim = parse_claim(example)
    assert claim.claim_type is ClaimType.FACT
    assert claim.canonical_value == "120000"
    assert "48100" not in text
    assert "44000" not in text
    assert "Northwind" not in text
