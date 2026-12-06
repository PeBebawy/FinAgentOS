"""Versioned, explicit column mappings (AC-2.7, ARCHITECTURE.md §6).

A mapping is a committed JSON file that declares, for one source format and
one dataset kind, exactly which columns hold which role.  Nothing is
guessed: the delimiter, the encoding, the period format, the decimal
separator and the sign convention are all explicit fields of the mapping.

Invariants:

* the ``schema_version`` is validated against the single version this code
  understands; an unknown version raises :class:`MappingVersionError`
  (AC-2.7) instead of being guessed;
* the mapping digest is the SHA-256 of the mapping's canonical JSON, so the
  same mapping always produces the same digest and the digest is stored
  with every import batch (ARCHITECTURE.md §6);
* the mapping never mutates a source file; it only describes it.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, Final

from finagentos.domain.serialization import canonical_json, sha256_hexdigest
from finagentos.ingest.errors import MappingError, MappingVersionError

__all__ = [
    "SUPPORTED_SCHEMA_VERSION",
    "ColumnBindings",
    "MappingSpec",
    "load_mapping",
]

#: The mapping schema version this code knows how to read.
SUPPORTED_SCHEMA_VERSION: Final[str] = "1.0.0"

_FORMATS: Final[frozenset[str]] = frozenset({"csv", "xlsx"})
_KINDS: Final[frozenset[str]] = frozenset({"actual", "budget"})
_PERIOD_FORMATS: Final[frozenset[str]] = frozenset({"YYYY-MM", "YYYY"})
_SIGN_CONVENTIONS: Final[frozenset[str]] = frozenset({"as_provided"})
_FORMULA_POLICIES: Final[frozenset[str]] = frozenset({"refuse"})
_SCOPES: Final[frozenset[str]] = frozenset({"monthly", "annual"})
_PHASINGS: Final[frozenset[str]] = frozenset({"none", "equal_split"})

_REQUIRED_ROLES: Final[frozenset[str]] = frozenset({"account", "period", "amount", "currency"})
_OPTIONAL_ROLES: Final[frozenset[str]] = frozenset({"row_id", "description"})


@dataclasses.dataclass(frozen=True, slots=True)
class ColumnBindings:
    """Header names bound to column roles.

    The four required roles name the columns that must exist in the source;
    the optional roles name columns that are carried into the raw evidence
    when present and ignored otherwise.
    """

    account: str
    period: str
    amount: str
    currency: str
    row_id: str | None = None
    description: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class MappingSpec:
    """One explicit, versioned import mapping.

    Args:
        schema_version: the mapping schema version; only
            :data:`SUPPORTED_SCHEMA_VERSION` is accepted.
        format_name: ``csv`` or ``xlsx``.
        kind: the dataset kind the import produces: ``actual`` or ``budget``.
        encoding: the text encoding of a CSV file (declared, never detected).
        delimiter: the field delimiter of a CSV file.
        worksheet: the worksheet name of an XLSX file (required for xlsx).
        columns: the required and optional column bindings.
        sign_convention: how amounts are signed; ``as_provided`` keeps the
            source sign exactly as written (no silent normalisation).
        period_format: ``YYYY-MM`` for monthly rows, ``YYYY`` for annual
            budget rows that are phased to months.
        decimal_separator: the decimal separator of the amount column.
        thousands_separator: the optional declared thousands separator; an
            undeclared separator in an amount is refused, never guessed.
        budget_scope: ``monthly`` (one row per month) or ``annual`` (one row
            per year, phased by ``phasing``).  Budget mappings only.
        phasing: how an annual budget amount is spread across its months;
            ``equal_split`` allocates whole minor units, earliest months
            first.  Budget mappings only.
        formula_policy: ``refuse`` — the only accepted value.  Formula
            cells are blocked: no owner approval exists for importing
            potentially stale cached formula results, so formula-based
            financial inputs fail safely.
    """

    schema_version: str
    format_name: str
    kind: str
    encoding: str
    delimiter: str
    worksheet: str | None
    columns: ColumnBindings
    sign_convention: str
    period_format: str
    decimal_separator: str
    thousands_separator: str | None
    budget_scope: str
    phasing: str
    formula_policy: str

    def to_dict(self) -> dict[str, Any]:
        """Return the mapping as the JSON-ready dictionary it round-trips."""
        return {
            "schema_version": self.schema_version,
            "format": self.format_name,
            "kind": self.kind,
            "encoding": self.encoding,
            "delimiter": self.delimiter,
            "worksheet": self.worksheet,
            "columns": dataclasses.asdict(self.columns),
            "sign_convention": self.sign_convention,
            "period_format": self.period_format,
            "decimal_separator": self.decimal_separator,
            "thousands_separator": self.thousands_separator,
            "budget_scope": self.budget_scope,
            "phasing": self.phasing,
            "formula_policy": self.formula_policy,
        }

    def digest(self) -> str:
        """Return the SHA-256 of the mapping's canonical JSON."""
        return sha256_hexdigest(canonical_json(self.to_dict()))

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> MappingSpec:
        """Build a mapping from its JSON dictionary, refusing everything unclear.

        Raises:
            MappingVersionError: the schema version is unknown (AC-2.7).
            MappingError: any other field is missing, mistyped or out of
                its allowed set.
        """
        version = payload.get("schema_version")
        if version != SUPPORTED_SCHEMA_VERSION:
            raise MappingVersionError(
                f"unsupported mapping schema_version {version!r}; this build "
                f"understands {SUPPORTED_SCHEMA_VERSION!r} only"
            )
        format_name = _enum(payload, "format", _FORMATS)
        kind = _enum(payload, "kind", _KINDS)
        encoding = _string(payload, "encoding")
        if not encoding:
            raise MappingError("mapping encoding must be a non-empty string")
        delimiter = _string(payload, "delimiter")
        if len(delimiter) != 1:
            raise MappingError("mapping delimiter must be exactly one character")
        worksheet = _optional_string(payload, "worksheet")
        if format_name == "xlsx" and worksheet is None:
            raise MappingError("an xlsx mapping must declare its worksheet")
        columns_payload = payload.get("columns")
        if not isinstance(columns_payload, dict):
            raise MappingError("mapping columns must be an object")
        for role in _REQUIRED_ROLES:
            if not isinstance(columns_payload.get(role), str) or not columns_payload[role]:
                raise MappingError(f"mapping column {role!r} must be a non-empty header name")
        optional = {
            role: (_optional_string(columns_payload, role) if role in columns_payload else None)
            for role in _OPTIONAL_ROLES
        }
        columns = ColumnBindings(
            account=columns_payload["account"],
            period=columns_payload["period"],
            amount=columns_payload["amount"],
            currency=columns_payload["currency"],
            row_id=optional["row_id"],
            description=optional["description"],
        )
        sign_convention = _enum(payload, "sign_convention", _SIGN_CONVENTIONS)
        period_format = _enum(payload, "period_format", _PERIOD_FORMATS)
        decimal_separator = _string(payload, "decimal_separator")
        if len(decimal_separator) != 1:
            raise MappingError("mapping decimal_separator must be exactly one character")
        thousands_separator = _optional_string(payload, "thousands_separator")
        if thousands_separator is not None and len(thousands_separator) != 1:
            raise MappingError("mapping thousands_separator must be exactly one character")
        if decimal_separator == thousands_separator:
            raise MappingError("decimal_separator and thousands_separator must differ")
        budget_scope = payload.get("budget_scope", "monthly")
        phasing = payload.get("phasing", "none")
        if kind == "budget":
            budget_scope = _validated_enum_value(budget_scope, "budget_scope", _SCOPES)
            phasing = _validated_enum_value(phasing, "phasing", _PHASINGS)
            if budget_scope == "annual" and period_format != "YYYY":
                raise MappingError("an annual budget mapping must declare period_format YYYY")
            if budget_scope == "annual" and phasing != "equal_split":
                raise MappingError("an annual budget mapping must declare phasing equal_split")
            if budget_scope == "monthly" and period_format != "YYYY-MM":
                raise MappingError("a monthly budget mapping must declare period_format YYYY-MM")
        else:
            if budget_scope != "monthly" or phasing != "none":
                raise MappingError("budget_scope and phasing apply to budget mappings only")
        if period_format == "YYYY" and kind != "budget":
            raise MappingError("period_format YYYY applies to annual budget mappings only")
        formula_policy = _enum(payload, "formula_policy", _FORMULA_POLICIES)
        return cls(
            schema_version=str(version),
            format_name=format_name,
            kind=kind,
            encoding=encoding,
            delimiter=delimiter,
            worksheet=worksheet,
            columns=columns,
            sign_convention=sign_convention,
            period_format=period_format,
            decimal_separator=decimal_separator,
            thousands_separator=thousands_separator,
            budget_scope=budget_scope,
            phasing=phasing,
            formula_policy=formula_policy,
        )


def load_mapping(path: Path) -> MappingSpec:
    """Load and validate a mapping JSON file.

    Raises:
        MappingError: the file is not valid JSON or the payload is not an
            object.
        MappingVersionError: the schema version is unknown.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise MappingError(f"cannot read mapping file {path}: {error}") from error
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise MappingError(f"mapping file {path} is not valid JSON: {error}") from error
    if not isinstance(payload, dict):
        raise MappingError(f"mapping file {path} must contain a JSON object")
    return MappingSpec.from_dict(payload)


def _string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise MappingError(f"mapping field {key!r} must be a string, got {value!r}")
    return value


def _optional_string(payload: dict[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise MappingError(f"mapping field {key!r} must be a string or null, got {value!r}")
    return value


def _enum(payload: dict[str, Any], key: str, allowed: frozenset[str]) -> str:
    value = payload.get(key)
    return _validated_enum_value(value, key, allowed)


def _validated_enum_value(value: object, key: str, allowed: frozenset[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise MappingError(f"mapping field {key!r} must be one of {sorted(allowed)}, got {value!r}")
    return value
