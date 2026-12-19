"""The versioned, read-only financial tool registry (B10.2).

A tool is a named, versioned, schema-validated operation over the *bound*
financial context.  There is deliberately no general-purpose execution
surface: no dynamic import, no ``eval``, no reflection by name, no SQL, no
path and no callable supplied by a model.  Dispatch is an explicit lookup in
a tuple of known specifications, and an unknown name is a structured refusal.

Argument validation is strict: unknown keys, wrong types, values outside the
documented range, identifier-shaped fields containing control characters and
binary floating-point numbers are refused before a handler runs.  Output is
bounded; a truncated list is reported as incomplete with an omitted count,
never silently shortened.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from finagentos.agent.context import FinancialContext
from finagentos.agent.errors import (
    AgentError,
    ToolArgumentError,
    ToolExecutionError,
    ToolNotFoundError,
)
from finagentos.agent.providers.base import ToolDefinition
from finagentos.agent.schema_export import export_tool_schema, validate_external_schema
from finagentos.agent.types import ToolCall, ToolResult, ToolResultStatus
from finagentos.domain.serialization import canonical_json, sha256_hexdigest
from finagentos.verify.claims import FORBIDDEN_CLAIM_FIELDS
from finagentos.verify.fact_pack import FactPack

__all__ = [
    "REGISTRY_VERSION",
    "ToolRegistry",
    "ToolServices",
    "ToolSpec",
    "default_registry",
]

#: The registry manifest version (docs/ARCHITECTURE.md §9.1).
REGISTRY_VERSION: Final[str] = "1.2.0"

_IDENTIFIER: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
_DECIMAL: Final[re.Pattern[str]] = re.compile(r"^-?\d{1,28}(?:\.\d{1,12})?$")
_FORBIDDEN_FRAGMENTS: Final[tuple[str, ...]] = (
    "\x00",
    ";",
    "--",
    "/*",
    "*/",
    "../",
    "..\\",
    "file:",
    "http:",
    "https:",
    "${",
)


@dataclass(frozen=True, slots=True)
class ToolServices:
    """The trusted services a tool handler may use."""

    context: FinancialContext
    fact_pack: FactPack
    verification_version: str


ToolHandler = Callable[[Mapping[str, object], ToolServices], dict[str, object]]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One registered tool: identity, schemas, limit and handler."""

    name: str
    version: str
    description: str
    input_schema: Mapping[str, object]
    output_schema: str
    handler: ToolHandler = field(repr=False, compare=False)
    max_payload_bytes: int = 64 * 1024

    def __post_init__(self) -> None:
        """Validate the specification's shape."""
        if not isinstance(self.name, str) or not re.match(r"^[a-z][a-z0-9_]{1,63}$", self.name):
            raise ValueError("tool name must be a lowercase identifier")
        if not isinstance(self.version, str) or not self.version:
            raise ValueError("tool version must be a non-empty string")
        if not isinstance(self.description, str) or not self.description:
            raise ValueError("tool description must be a non-empty string")
        if not isinstance(self.input_schema, Mapping):
            raise ValueError("tool input schema must be a mapping")
        if not isinstance(self.output_schema, str) or not self.output_schema:
            raise ValueError("tool output schema id must be a non-empty string")
        if not callable(self.handler):
            raise ValueError("tool handler must be callable")
        if self.max_payload_bytes < 1024:
            raise ValueError("tool payload limit must be at least 1 KiB")
        # A specification that cannot be exported as valid JSON Schema is a
        # local defect: fail while building the registry, not while a provider
        # request is being dispatched.
        export_tool_schema(self.input_schema, tool=self.name)

    def definition(self) -> ToolDefinition:
        """Return the provider-facing definition of this tool.

        The internal argument schema is transformed into valid external JSON
        Schema first; the internal-only ``decimal`` and ``claim`` types never
        leave the process.  Internal validation is unchanged because the
        registry still validates against :attr:`input_schema`.
        """
        exported = export_tool_schema(self.input_schema, tool=self.name)
        validate_external_schema(exported, tool=self.name)
        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=exported,
        )

    def to_manifest(self) -> dict[str, object]:
        """Return the public registry entry (never the handler)."""
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "input_schema": dict(self.input_schema),
            "output_schema": self.output_schema,
            "read_only": True,
            "max_payload_bytes": self.max_payload_bytes,
        }


class ToolRegistry:
    """An immutable, explicitly ordered set of tool specifications."""

    def __init__(self, specs: Sequence[ToolSpec], *, version: str = REGISTRY_VERSION) -> None:
        """Create a registry, refusing duplicate names."""
        names = [spec.name for spec in specs]
        if len(set(names)) != len(names):
            raise ValueError("tool names must be unique")
        self._specs = tuple(specs)
        self._by_name = {spec.name: spec for spec in specs}
        self.version = version
        if not isinstance(version, str) or not version:
            raise ValueError("registry version must be a non-empty string")

    @property
    def names(self) -> tuple[str, ...]:
        """Return every registered tool name in declaration order."""
        return tuple(spec.name for spec in self._specs)

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        """Return every registered specification."""
        return self._specs

    def manifest(self) -> dict[str, object]:
        """Return the versioned registry manifest."""
        return {
            "registry_version": self.version,
            "tools": [spec.to_manifest() for spec in self._specs],
        }

    def permitted(self, allowed: Sequence[str] = ()) -> tuple[ToolSpec, ...]:
        """Return the specs permitted by a session scope.

        Raises:
            ValueError: the scope names a tool that is not registered.
        """
        if not allowed:
            return self._specs
        unknown = [name for name in allowed if name not in self._by_name]
        if unknown:
            raise ValueError(f"session permits unknown tools: {', '.join(sorted(unknown))}")
        return tuple(spec for spec in self._specs if spec.name in set(allowed))

    def definitions(self, allowed: Sequence[str] = ()) -> tuple[ToolDefinition, ...]:
        """Return provider-facing definitions for the permitted tools."""
        return tuple(spec.definition() for spec in self.permitted(allowed))

    def spec(self, name: str) -> ToolSpec:
        """Return one spec by exact name.

        Raises:
            ToolNotFoundError: the name is not registered.
        """
        try:
            return self._by_name[name]
        except KeyError as error:
            raise ToolNotFoundError(f"tool {name!r} is not registered") from error

    def validate(self, call: ToolCall, *, allowed: Sequence[str] = ()) -> ToolSpec:
        """Validate a proposed call's name and arguments (no execution)."""
        spec = self.spec(call.name)
        if allowed and spec.name not in set(allowed):
            raise ToolNotFoundError(f"tool {spec.name!r} is outside this session's permitted scope")
        _validate_arguments(spec, call.arguments)
        return spec

    def execute(
        self,
        call: ToolCall,
        services: ToolServices,
        *,
        allowed: Sequence[str] = (),
    ) -> tuple[ToolResult, str]:
        """Validate and execute one call; never raise for a contained refusal.

        Returns:
            The tool result and the SHA-256 of its canonical arguments, so the
            audit record can bind an outcome to the exact request.
        """
        argument_digest = sha256_hexdigest(canonical_json(call.arguments))
        try:
            spec = self.validate(call, allowed=allowed)
            payload = spec.handler(call.arguments, services)
            if not isinstance(payload, dict):
                raise ToolExecutionError("tool handler returned a non-object payload")
        except ToolNotFoundError as error:
            return (
                _refused(call, "0.0.0", error.code, error.message, "unknown_tool"),
                argument_digest,
            )
        except ToolArgumentError as error:
            return (
                _refused(
                    call,
                    self._version_of(call.name),
                    error.code,
                    error.message,
                    "invalid_arguments",
                ),
                argument_digest,
            )
        except ToolExecutionError as error:
            return (
                _refused(
                    call,
                    self._version_of(call.name),
                    error.code,
                    error.message,
                    "tool_refused",
                ),
                argument_digest,
            )
        except AgentError as error:  # pragma: no cover - defensive
            return (
                _refused(
                    call,
                    self._version_of(call.name),
                    error.code,
                    error.message,
                    "tool_error",
                ),
                argument_digest,
            )
        except Exception:  # pragma: no cover - defensive containment
            return (
                _refused(
                    call,
                    self._version_of(call.name),
                    "E_TOOL_INTERNAL",
                    "the tool failed while reading the bound snapshot",
                    "tool_error",
                ),
                argument_digest,
            )

        try:
            bounded, size, omitted, complete = _bound_payload(payload, spec.max_payload_bytes)
        except ToolExecutionError as error:
            return (
                _refused(
                    call,
                    spec.version,
                    error.code,
                    error.message,
                    "payload_too_large",
                ),
                argument_digest,
            )
        return (
            ToolResult(
                call_id=call.call_id,
                name=spec.name,
                version=spec.version,
                status=ToolResultStatus.OK,
                payload=bounded,
                payload_bytes=size,
                omitted_records=omitted,
                complete=complete,
            ),
            argument_digest,
        )

    def _version_of(self, name: str) -> str:
        """Return a tool's version, or a placeholder for an unknown tool."""
        spec = self._by_name.get(name)
        return spec.version if spec is not None else "0.0.0"


def _refused(call: ToolCall, version: str, code: str, message: str, outcome: str) -> ToolResult:
    """Build a bounded, non-financial refusal."""
    del outcome
    payload: dict[str, object] = {
        "refused": True,
        "reason": code,
    }
    return ToolResult(
        call_id=call.call_id,
        name=call.name,
        version=version,
        status=ToolResultStatus.REJECTED,
        payload=payload,
        payload_bytes=len(canonical_json(payload).encode("utf-8")),
        error_code=code,
        error_message=message,
    )


def _bound_payload(
    payload: Mapping[str, object], limit: int
) -> tuple[dict[str, object], int, int, bool]:
    """Return a payload within ``limit`` bytes, trimming a documented list.

    The preferred bounded representation is the tool's ``items`` list: it is
    truncated tail-first, ``omitted_records`` is incremented and
    ``complete`` becomes false.  Totals carried by the handler are computed
    from the full data before bounding and are preserved.

    Raises:
        ToolExecutionError: the payload cannot be reduced without losing
            meaning (no list to trim).
    """
    data = dict(payload)
    encoded = canonical_json(data).encode("utf-8")
    if len(encoded) <= limit:
        return data, len(encoded), 0, True
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ToolExecutionError(
            f"the tool response exceeds {limit} bytes and cannot be bounded by "
            "pagination; narrow the request",
            code="E_TOOL_PAYLOAD_TOO_LARGE",
        )
    total = len(items)
    low, high = 0, total
    best: dict[str, object] | None = None
    best_size = 0
    while low <= high:
        middle = (low + high) // 2
        candidate = dict(data)
        candidate["items"] = items[:middle]
        candidate["complete"] = False
        candidate["omitted_records"] = total - middle
        size = len(canonical_json(candidate).encode("utf-8"))
        if size <= limit:
            best = candidate
            best_size = size
            low = middle + 1
        else:
            high = middle - 1
    if best is None:
        raise ToolExecutionError(
            f"the tool envelope alone exceeds {limit} bytes; narrow the request",
            code="E_TOOL_PAYLOAD_TOO_LARGE",
        )
    omitted = total - len(best["items"])  # type: ignore[arg-type]
    return best, best_size, omitted, False


def _validate_arguments(spec: ToolSpec, arguments: Mapping[str, object]) -> None:
    """Validate a call's arguments against the tool's schema.

    Raises:
        ToolArgumentError: an unknown key, a missing required key, a wrong
            type, a value outside the documented range or an unsafe string.
    """
    schema = spec.input_schema
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        raise ToolArgumentError(f"tool {spec.name!r} has no usable input schema")
    allowed_keys = set(properties)
    for key in arguments:
        if not isinstance(key, str) or key not in allowed_keys:
            raise ToolArgumentError(f"tool {spec.name!r} does not accept the argument {key!r}")
    required = schema.get("required", ())
    if isinstance(required, list):
        for key in required:
            if key not in arguments:
                raise ToolArgumentError(f"tool {spec.name!r} requires the argument {key!r}")
    for key, value in arguments.items():
        rule = properties.get(key)
        if not isinstance(rule, Mapping):
            raise ToolArgumentError(f"tool {spec.name!r} has a malformed argument schema")
        _validate_value(spec.name, key, value, rule)


def _validate_value(tool: str, key: str, value: object, rule: Mapping[str, object]) -> None:
    """Validate one argument value against its documented rule."""
    kind = rule.get("type")
    if kind == "string":
        if not isinstance(value, str):
            raise ToolArgumentError(f"{tool}.{key} must be a string")
        _check_text(tool, key, value)
        pattern = rule.get("pattern")
        if isinstance(pattern, str) and not re.match(pattern, value):
            raise ToolArgumentError(f"{tool}.{key} does not match the documented pattern")
        maximum = rule.get("maxLength")
        if isinstance(maximum, int) and len(value) > maximum:
            raise ToolArgumentError(f"{tool}.{key} is longer than {maximum} characters")
        enum = rule.get("enum")
        if isinstance(enum, list) and value not in enum:
            raise ToolArgumentError(f"{tool}.{key} is not one of the documented values")
        return
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ToolArgumentError(f"{tool}.{key} must be an integer")
        minimum = rule.get("minimum")
        maximum = rule.get("maximum")
        if isinstance(minimum, int) and value < minimum:
            raise ToolArgumentError(f"{tool}.{key} must be at least {minimum}")
        if isinstance(maximum, int) and value > maximum:
            raise ToolArgumentError(f"{tool}.{key} must be at most {maximum}")
        return
    if kind == "decimal":
        if not isinstance(value, str):
            raise ToolArgumentError(
                f"{tool}.{key} must be a canonical decimal string, never a JSON float"
            )
        _check_text(tool, key, value)
        if not _DECIMAL.match(value):
            raise ToolArgumentError(f"{tool}.{key} is not a canonical decimal string")
        return
    if kind == "claim":
        if not isinstance(value, Mapping):
            raise ToolArgumentError(f"{tool}.{key} must be a claim object")
        forbidden = set(FORBIDDEN_CLAIM_FIELDS)
        if forbidden & set(value):
            raise ToolArgumentError(
                f"{tool}.{key} must not supply a verification status; only the "
                "independent verifier may decide it"
            )
        return
    raise ToolArgumentError(f"{tool}.{key} has an unsupported argument type")


def _check_text(tool: str, key: str, value: str) -> None:
    """Refuse control characters and path/SQL/code-shaped fragments."""
    if len(value) > 500:
        raise ToolArgumentError(f"{tool}.{key} exceeds the 500-character limit")
    lowered = value.lower()
    for fragment in _FORBIDDEN_FRAGMENTS:
        if fragment in lowered:
            raise ToolArgumentError(
                f"{tool}.{key} contains a forbidden fragment; paths, SQL and code "
                "are not valid financial arguments"
            )


def default_registry() -> ToolRegistry:
    """Return the documented eight-tool registry (imported lazily)."""
    from finagentos.agent.tools import build_specs

    return ToolRegistry(build_specs())
