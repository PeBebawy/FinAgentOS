"""Provider-facing JSON Schema export for the read-only tool registry.

The registry's argument schemas use two *internal* argument types that do not
exist in JSON Schema:

``decimal``
    A canonical decimal string (never a JSON float).  Exported as
    ``{"type": "string", "pattern": ...}`` so the exact-decimal wire
    contract survives, while the internal validator keeps refusing floats.

``claim``
    A structured financial claim object.  Exported as the full documented
    claim schema (twelve required fields, closed objects, enumerations for
    ``claim_type``/``unit.kind``/``comparison_basis``/``direction``) so the
    model is told precisely what a claim looks like, and so a model-supplied
    verification status has no place to go: every object is closed with
    ``additionalProperties: false`` and no status or trust field is declared.

Before this module existed the internal schema was handed to the provider
verbatim.  A hosted endpoint rejected the request because ``"type": "claim"``
is not a JSON Schema type; ``"type": "decimal"`` had the same defect and was
never observed only because no live run had exercised those two tools.

Two guarantees are enforced here and nowhere else:

1. **No internal type escapes.**  Export recursively rewrites the argument
   schema and then validates the result against a closed keyword/type
   allowlist.  A schema that still carries an unknown type or keyword fails
   :func:`validate_external_schema`.
2. **Invalid schemas fail locally.**  :class:`ToolSchemaError` is raised while
   the tool definition is built or serialised, which happens before any
   transport is invoked.  A malformed local schema therefore costs no
   provider request and surfaces as a project diagnostic, not a remote 400.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

__all__ = [
    "CLAIM_SCHEMA",
    "EXPORT_VERSION",
    "INTERNAL_TYPES",
    "JSON_SCHEMA_TYPES",
    "ToolSchemaError",
    "export_tool_schema",
    "validate_external_schema",
]

#: Version of the export transformation, recorded in the interoperability doc.
EXPORT_VERSION: Final[str] = "1.0.0"

#: Types the internal argument validator understands.
INTERNAL_TYPES: Final[frozenset[str]] = frozenset(
    {"object", "array", "string", "integer", "number", "boolean", "null", "decimal", "claim"}
)

#: Types a JSON Schema consumer may legally receive.
JSON_SCHEMA_TYPES: Final[frozenset[str]] = frozenset(
    {"object", "array", "string", "integer", "number", "boolean", "null"}
)

#: Internal-only types and the external type each is exported as.
_INTERNAL_ALIASES: Final[Mapping[str, str]] = {"decimal": "string", "claim": "object"}

#: Keywords the exporter emits or preserves.  Anything else is refused so an
#: internal-only keyword cannot reach a provider unnoticed.
_ALLOWED_KEYWORDS: Final[frozenset[str]] = frozenset(
    {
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
)

_CANONICAL_DECIMAL_PATTERN: Final[str] = r"^-?\d{1,28}(?:\.\d{1,12})?$"
_PERIOD_PATTERN: Final[str] = r"^\d{4}-(0[1-9]|1[0-2])$"

_CLAIM_TYPES: Final[tuple[str, ...]] = ("fact", "interpretation", "hypothesis", "recommendation")
_UNIT_KINDS: Final[tuple[str, ...]] = ("currency", "percent", "ratio", "count")
_COMPARISON_BASES: Final[tuple[str, ...]] = (
    "budget_vs_actual",
    "prior_vs_actual",
    "actual_vs_actual",
    "none",
)
_DIRECTIONS: Final[tuple[str, ...]] = ("favourable", "unfavourable", "neutral", "n_a")

#: The documented claim wire shape as a closed JSON Schema object.
#:
#: The required list is the verifier's ``CLAIM_REQUIRED_FIELDS``: a claim that
#: omits any of them is rejected by the schema gate, so the exported schema
#: states them as required rather than implying they are optional.  No status,
#: verified or trusted field is declared, and every object is closed.
CLAIM_SCHEMA: Final[Mapping[str, object]] = {
    "type": "object",
    "additionalProperties": False,
    "description": (
        "Documented typed financial claim. Values are canonical decimal strings, "
        "never JSON numbers. Verification status is decided by the verifier only "
        "and must not be supplied."
    ),
    "properties": {
        "claim_id": {"type": "string", "minLength": 1, "maxLength": 120},
        "claim_type": {
            "type": "string",
            "enum": list(_CLAIM_TYPES),
            "description": "Only 'fact' is numerically verified.",
        },
        "text": {"type": "string", "minLength": 1, "maxLength": 2000},
        "value": {
            "type": "string",
            "pattern": _CANONICAL_DECIMAL_PATTERN,
            "description": "Exact decimal string in the claim's unit; never a JSON number.",
        },
        "metric_identity": {"type": "string", "minLength": 1, "maxLength": 200},
        "account": {
            "type": ["string", "null"],
            "maxLength": 120,
            "description": "Leaf account code, or null for a derived metric.",
        },
        "period": {
            "type": "string",
            "pattern": _PERIOD_PATTERN,
            "maxLength": 7,
            "description": "Cited fact period, YYYY-MM.",
        },
        "currency": {
            "type": "string",
            "pattern": r"^[A-Z]{3}$",
            "maxLength": 3,
            "description": "ISO 4217 code of the cited fact.",
        },
        "unit": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "kind": {"type": "string", "enum": list(_UNIT_KINDS)},
                "scale": {"type": "integer", "minimum": -12, "maximum": 12},
            },
            "required": ["kind", "scale"],
        },
        "comparison_basis": {"type": "string", "enum": list(_COMPARISON_BASES)},
        "direction": {"type": "string", "enum": list(_DIRECTIONS)},
        "evidence": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "cell_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1, "maxLength": 200},
                    "maxItems": 64,
                },
                "row_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1, "maxLength": 200},
                    "maxItems": 256,
                },
            },
            "required": [],
        },
    },
    "required": [
        "claim_id",
        "claim_type",
        "text",
        "value",
        "metric_identity",
        "account",
        "period",
        "currency",
        "unit",
        "comparison_basis",
        "direction",
        "evidence",
    ],
}


class ToolSchemaError(ValueError):
    """A tool argument schema cannot be exported as valid JSON Schema.

    Raised while a definition is built or serialised, before any provider
    request exists, so the failure is a local project diagnostic.
    """

    def __init__(self, message: str, *, tool: str | None = None) -> None:
        """Create the error with the offending tool name when known."""
        self.tool = tool
        prefix = f"tool {tool!r}: " if tool else ""
        super().__init__(prefix + message)


def export_tool_schema(
    schema: Mapping[str, object], *, tool: str | None = None
) -> dict[str, object]:
    """Return the provider-facing form of an internal argument schema.

    Internal-only types are rewritten (``decimal`` to a patterned string,
    ``claim`` to the documented claim object) and every other node is copied
    structurally.  The result is validated before it is returned, so a caller
    can never obtain an unexportable schema.

    Raises:
        ToolSchemaError: the schema is malformed, carries an internal type in
            a position that cannot be exported, or uses a keyword outside the
            allowlist.
    """
    if not isinstance(schema, Mapping):
        raise ToolSchemaError("input schema must be a mapping", tool=tool)
    exported = _export_node(schema, tool=tool, path="input_schema")
    if not isinstance(exported, dict):  # pragma: no cover - root is an object
        raise ToolSchemaError("input schema root must be a JSON object", tool=tool)
    validate_external_schema(exported, tool=tool)
    return exported


def validate_external_schema(schema: Mapping[str, object], *, tool: str | None = None) -> None:
    """Validate a schema as a JSON Schema a provider may legally receive.

    The check is deliberately closed: only the keywords this project emits are
    accepted, every ``type`` must be a JSON Schema primitive, object schemas
    must declare ``properties`` and, where strictness is claimed, must close
    the object with ``additionalProperties: false``.

    Raises:
        ToolSchemaError: the schema is not a valid external schema.
    """
    if not isinstance(schema, Mapping):
        raise ToolSchemaError("schema must be a mapping", tool=tool)
    _validate_node(schema, tool=tool, path="input_schema")
    if schema.get("type") != "object":
        raise ToolSchemaError("a tool input schema must be a JSON object", tool=tool)
    if "properties" not in schema:
        raise ToolSchemaError("a tool input schema must declare properties", tool=tool)
    if schema.get("additionalProperties") is not False:
        raise ToolSchemaError(
            "a tool input schema must set additionalProperties to false so unknown "
            "arguments are refused by the provider as well as the registry",
            tool=tool,
        )
    required = schema.get("required", [])
    if not isinstance(required, Sequence) or isinstance(required, str):
        raise ToolSchemaError("required must be a list of property names", tool=tool)
    properties = schema.get("properties")
    if isinstance(properties, Mapping):
        for name in required:
            if name not in properties:
                raise ToolSchemaError(
                    f"required property {name!r} is not declared in properties", tool=tool
                )


# -- internals -------------------------------------------------------------


def _export_node(node: Mapping[str, object], *, tool: str | None, path: str) -> dict[str, object]:
    """Return one externally valid node, rewriting internal-only types."""
    if not isinstance(node, Mapping):
        raise ToolSchemaError(f"{path} must be a mapping", tool=tool)
    kind = node.get("type")
    if kind == "claim":
        merged = dict(CLAIM_SCHEMA)
        description = node.get("description")
        if isinstance(description, str) and description:
            merged["description"] = description
        return merged
    if kind == "decimal":
        note = "Canonical decimal string in currency units; never a JSON number."
        description = node.get("description")
        combined = (
            f"{description} {note}"
            if isinstance(description, str) and description.strip()
            else note
        )
        return {
            "type": "string",
            "pattern": _CANONICAL_DECIMAL_PATTERN,
            "description": combined,
        }
    result: dict[str, object] = {}
    for key, value in node.items():
        if key not in _ALLOWED_KEYWORDS:
            raise ToolSchemaError(
                f"{path} uses the keyword {key!r}, which is not part of this project's "
                "external schema profile",
                tool=tool,
            )
        if key == "properties":
            if not isinstance(value, Mapping):
                raise ToolSchemaError(f"{path}.properties must be a mapping", tool=tool)
            exported_properties: dict[str, object] = {}
            for name, rule in value.items():
                if not isinstance(rule, Mapping):
                    raise ToolSchemaError(f"{path}.{name} must be a mapping", tool=tool)
                exported_properties[str(name)] = _export_node(
                    rule, tool=tool, path=f"{path}.{name}"
                )
            result["properties"] = exported_properties
        elif key == "items":
            if not isinstance(value, Mapping):
                raise ToolSchemaError(f"{path}.items must be a mapping", tool=tool)
            result["items"] = _export_node(value, tool=tool, path=f"{path}.items")
        elif key in {"oneOf", "anyOf"}:
            if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
                raise ToolSchemaError(f"{path}.{key} must be a list of schemas", tool=tool)
            branches: list[object] = []
            for index, entry in enumerate(value):
                if not isinstance(entry, Mapping):
                    raise ToolSchemaError(f"{path}.{key}[{index}] must be a mapping", tool=tool)
                branches.append(_export_node(entry, tool=tool, path=f"{path}.{key}[{index}]"))
            result[key] = branches
        else:
            result[key] = value
    return result


def _validate_node(node: Mapping[str, object], *, tool: str | None, path: str) -> None:
    """Validate one node of an external schema."""
    for key in node:
        if key not in _ALLOWED_KEYWORDS:
            raise ToolSchemaError(
                f"{path} uses the keyword {key!r}, which is not part of this project's "
                "external schema profile",
                tool=tool,
            )
    if "type" not in node:
        raise ToolSchemaError(f"{path} declares no type", tool=tool)
    kind = node["type"]
    kinds: tuple[object, ...]
    if isinstance(kind, str):
        kinds = (kind,)
    elif isinstance(kind, Sequence) and not isinstance(kind, (str, bytes)):
        kinds = tuple(kind)
    else:
        raise ToolSchemaError(f"{path}.type must be a string or a list of strings", tool=tool)
    if not kinds:
        raise ToolSchemaError(f"{path}.type must not be an empty list", tool=tool)
    for entry in kinds:
        if not isinstance(entry, str):
            raise ToolSchemaError(f"{path}.type entries must be strings", tool=tool)
        if entry in _INTERNAL_ALIASES:
            raise ToolSchemaError(
                f"{path} exposes the internal argument type {entry!r}; it must be "
                "exported as a JSON Schema type before dispatch",
                tool=tool,
            )
        if entry not in JSON_SCHEMA_TYPES:
            raise ToolSchemaError(
                f"{path} declares {entry!r}, which is not a JSON Schema type "
                f"(allowed: {', '.join(sorted(JSON_SCHEMA_TYPES))})",
                tool=tool,
            )
    if kind == "object":
        properties = node.get("properties")
        if not isinstance(properties, Mapping):
            raise ToolSchemaError(f"{path} is an object without properties", tool=tool)
        if node.get("additionalProperties") is not False:
            raise ToolSchemaError(
                f"{path} must close its object with additionalProperties: false",
                tool=tool,
            )
        required = node.get("required", [])
        if not isinstance(required, list):
            raise ToolSchemaError(f"{path}.required must be a list", tool=tool)
        for name in required:
            if name not in properties:
                raise ToolSchemaError(
                    f"{path} requires the undeclared property {name!r}", tool=tool
                )
        for name, rule in properties.items():
            if not isinstance(rule, Mapping):
                raise ToolSchemaError(f"{path}.{name} must be a mapping", tool=tool)
            _validate_node(rule, tool=tool, path=f"{path}.{name}")
    if kind == "array":
        items = node.get("items")
        if not isinstance(items, Mapping):
            raise ToolSchemaError(f"{path} is an array without an item schema", tool=tool)
        _validate_node(items, tool=tool, path=f"{path}.items")
    enum = node.get("enum")
    if enum is not None and (
        not isinstance(enum, list) or not enum or not all(isinstance(v, str) for v in enum)
    ):
        raise ToolSchemaError(f"{path}.enum must be a non-empty list of strings", tool=tool)
