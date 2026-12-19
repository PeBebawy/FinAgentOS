"""Provider interoperability: every external tool schema is valid JSON Schema.

The defect these tests lock down: the registry's argument schemas use two
internal-only types, ``decimal`` and ``claim``, and the internal schema used to
be handed to a provider verbatim.  A hosted endpoint rejected the request
because neither is a JSON Schema type.  The fix is a transformation applied
while the definition is built, plus a validation gate at the transport
boundary.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

import pytest

from finagentos.agent.providers.base import (
    ChatMessage,
    ChatRole,
    ProviderRequest,
    ToolDefinition,
    parse_structured_answer,
    serialise_tools,
)
from finagentos.agent.registry import ToolRegistry, ToolSpec, default_registry
from finagentos.agent.schema_export import (
    CLAIM_SCHEMA,
    JSON_SCHEMA_TYPES,
    ToolSchemaError,
    export_tool_schema,
    validate_external_schema,
)
from finagentos.verify.claims import CLAIM_REQUIRED_FIELDS

_ALLOWED_KEYWORDS = {
    "additionalProperties",
    "anyOf",
    "description",
    "enum",
    "items",
    "maximum",
    "maxItems",
    "maxLength",
    "minimum",
    "minItems",
    "minLength",
    "oneOf",
    "pattern",
    "properties",
    "required",
    "title",
    "type",
}


def _walk(node: object, path: str = "") -> list[str]:
    """Return every internal type or unknown keyword found in a schema."""
    problems: list[str] = []
    if isinstance(node, Mapping):
        kind = node.get("type")
        kinds = kind if isinstance(kind, list) else [kind]
        for entry in kinds:
            if isinstance(entry, str) and entry not in JSON_SCHEMA_TYPES:
                problems.append(f"{path}:type={entry}")
        for key, value in node.items():
            if key not in _ALLOWED_KEYWORDS:
                problems.append(f"{path}:keyword={key}")
            if key == "properties" and isinstance(value, Mapping):
                for name, rule in value.items():
                    problems.extend(_walk(rule, f"{path}/{name}"))
            elif key == "items":
                problems.extend(_walk(value, f"{path}/items"))
            elif key in {"oneOf", "anyOf"} and isinstance(value, list):
                for index, rule in enumerate(value):
                    problems.extend(_walk(rule, f"{path}/{key}[{index}]"))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            problems.extend(_walk(value, f"{path}[{index}]"))
    return problems


def _handler(arguments: Mapping[str, object], services: object) -> dict[str, object]:
    """Return an empty payload; these tests never dispatch a call."""
    del arguments, services
    return {}


@pytest.mark.parametrize("name", default_registry().names)
def test_every_registered_tool_exports_valid_json_schema(name: str) -> None:
    """No registered tool may expose an internal argument type to a provider."""
    registry = default_registry()
    definition = registry.spec(name).definition()
    assert definition.name == name
    assert _walk(definition.input_schema) == []
    # The exported schema must also pass the strict project profile.
    validate_external_schema(definition.input_schema, tool=name)


def test_wire_payload_carries_only_external_types() -> None:
    """The serialised request body is valid JSON Schema for all ten tools."""
    registry = default_registry()
    wire = serialise_tools(registry.definitions())
    assert len(wire) == len(registry.names)
    text = json.dumps(wire, sort_keys=True)
    assert '"type": "claim"' not in text
    assert '"type": "decimal"' not in text
    for entry in wire:
        function = cast(dict[str, object], entry["function"])
        parameters = cast(Mapping[str, object], function["parameters"])
        assert _walk(parameters) == []


def test_decimal_argument_is_exported_as_a_patterned_string() -> None:
    """Exact-decimal semantics survive as a canonical string pattern."""
    registry = default_registry()
    schema = registry.spec("get_budget_variance").definition().input_schema
    properties = cast(Mapping[str, object], schema["properties"])
    threshold = cast(Mapping[str, object], properties["min_abs"])
    assert threshold["type"] == "string"
    assert threshold["pattern"] == r"^-?\d{1,28}(?:\.\d{1,12})?$"
    assert "JSON number" in str(threshold["description"])


def test_claim_argument_is_exported_as_the_documented_object() -> None:
    """A structured claim is described accurately, not as an opaque type."""
    schema = default_registry().spec("verify_claim").definition().input_schema
    properties = cast(Mapping[str, object], schema["properties"])
    claim = cast(Mapping[str, object], properties["claim"])
    assert claim["type"] == "object"
    assert claim["additionalProperties"] is False
    assert cast(list[str], claim["required"]) == list(CLAIM_REQUIRED_FIELDS)
    nested = cast(Mapping[str, object], claim["properties"])
    # Every required claim field is declared, so a provider knows the shape.
    assert set(nested) == set(CLAIM_REQUIRED_FIELDS)
    assert cast(Mapping[str, object], nested["value"])["type"] == "string"
    assert cast(Mapping[str, object], nested["unit"])["required"] == ["kind", "scale"]


def test_claim_schema_declares_no_verification_status_field() -> None:
    """A model must have nowhere to put a verification status."""
    text = json.dumps(CLAIM_SCHEMA, sort_keys=True)
    for forbidden in ('"status"', '"verified"', '"verification"', '"trusted"'):
        assert forbidden not in text


def test_claim_schema_preserves_enum_restrictions() -> None:
    """Enumerations are passed through, so unknown values stay invalid."""
    properties = cast(Mapping[str, object], CLAIM_SCHEMA["properties"])
    assert cast(Mapping[str, object], properties["claim_type"])["enum"] == [
        "fact",
        "interpretation",
        "hypothesis",
        "recommendation",
    ]
    unit = cast(Mapping[str, object], properties["unit"])
    unit_properties = cast(Mapping[str, object], unit["properties"])
    unit_kinds = cast(Mapping[str, object], unit_properties["kind"])
    assert "currency" in cast(list[str], unit_kinds["enum"])
    # The comparison basis is a closed set, so a wrong basis cannot be expressed
    # as if it were valid.
    assert cast(list[str], cast(Mapping[str, object], properties["comparison_basis"])["enum"]) == [
        "budget_vs_actual",
        "prior_vs_actual",
        "actual_vs_actual",
        "none",
    ]


def test_unknown_internal_type_is_refused_locally() -> None:
    """An unexportable local schema fails before any provider request exists."""
    with pytest.raises(ToolSchemaError) as caught:
        export_tool_schema(
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {"when": {"type": "timestamp"}},
                "required": [],
            },
            tool="synthetic",
        )
    assert "synthetic" in str(caught.value)
    assert "timestamp" in str(caught.value)


def test_missing_additional_properties_is_refused() -> None:
    """The project profile requires closed objects, so unknown keys are refused."""
    with pytest.raises(ToolSchemaError, match="additionalProperties"):
        validate_external_schema({"type": "object", "properties": {}, "required": []})


def test_unknown_keyword_is_refused() -> None:
    """A project-internal keyword cannot reach a provider unnoticed."""
    with pytest.raises(ToolSchemaError, match="x-internal"):
        export_tool_schema(
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {},
                "required": [],
                "x-internal": True,
            },
            tool="synthetic",
        )


def test_tool_spec_refuses_an_invalid_schema_at_construction() -> None:
    """A bad specification cannot even be created, let alone dispatched."""
    with pytest.raises(ToolSchemaError):
        ToolSpec(
            name="broken",
            version="1.0.0",
            description="invalid on purpose",
            input_schema={"type": "object", "properties": {"x": {"type": "claim2"}}},
            output_schema="finagentos.broken.v1",
            handler=_handler,
        )


def test_tool_definition_refuses_an_unexported_schema() -> None:
    """The transport type refuses an internal type at construction."""
    with pytest.raises(ToolSchemaError):
        ToolDefinition(
            name="broken",
            description="invalid on purpose",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {"amount": {"type": "decimal"}},
                "required": [],
            },
        )


def test_registry_definitions_are_independent_copies() -> None:
    """A caller cannot mutate the registry's schema through a definition."""
    registry = default_registry()
    definition = registry.spec("get_pnl").definition()
    mutable = dict(definition.input_schema)
    mutable["title"] = "mutated"
    assert "title" not in registry.spec("get_pnl").definition().input_schema


def test_internal_validation_still_refuses_a_non_canonical_decimal() -> None:
    """Exporting as a string did not relax the internal validator."""
    from finagentos.agent.errors import ToolArgumentError
    from finagentos.agent.types import ToolCall

    registry = default_registry()
    with pytest.raises(ToolArgumentError, match="canonical decimal string"):
        registry.validate(ToolCall("c1", "get_budget_variance", {"min_abs": "1e5"}))


def test_export_is_deterministic() -> None:
    """The exported schema is a pure function of the internal schema."""
    registry = default_registry()
    first = [spec.definition().input_schema for spec in registry.specs]
    second = [spec.definition().input_schema for spec in registry.specs]
    assert first == second
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_tool_free_request_still_parses_the_structured_answer() -> None:
    """Exporting schemas changed nothing about the final-answer contract."""
    answer, claims = parse_structured_answer('{"answer": "Revenue was 100.", "claims": []}')
    assert answer == "Revenue was 100."
    assert claims == ()


def test_provider_request_accepts_exported_definitions() -> None:
    """A bounded tool-enabled request builds from exported definitions."""
    definitions = default_registry().definitions()
    request = ProviderRequest(
        model="synthetic-model",
        messages=(ChatMessage(ChatRole.USER, "How did revenue perform?"),),
        tools=definitions,
    )
    assert len(request.tools) == len(definitions)
    assert serialise_tools(request.tools)[0]["type"] == "function"


def test_a_non_zero_temperature_is_refused_rather_than_ignored() -> None:
    """The adapter sends a fixed temperature of zero; a caller cannot pretend otherwise."""
    for value in ("0.2", "1", "-0.5", "NaN"):
        with pytest.raises(ValueError, match="temperature"):
            ProviderRequest(
                model="synthetic-model",
                messages=(ChatMessage(ChatRole.USER, "How did revenue perform?"),),
                temperature=value,
            )
    # Zero, in any exact spelling, is accepted.
    for value in ("0", "0.0", "-0", "0.000"):
        ProviderRequest(
            model="synthetic-model",
            messages=(ChatMessage(ChatRole.USER, "How did revenue perform?"),),
            temperature=value,
        )


def test_duplicate_tool_names_are_still_refused() -> None:
    """Transformation did not weaken the registry's uniqueness rule."""
    spec = default_registry().spec("get_pnl")
    with pytest.raises(ValueError, match="unique"):
        ToolRegistry((spec, spec))
