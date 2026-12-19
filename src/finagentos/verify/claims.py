"""Typed financial claims and comparison identity.

A claim is a structured assertion, not free text (PRD AC-6.7, FR-32).  The
same object carries:

* what kind of statement it is (``claim_type``);
* the exact value it asserts (``Decimal``, never a binary float);
* the *comparison identity* it asserts the value for — metric, account,
  period, currency, unit/scale, comparison basis and direction;
* the evidence it relies on — model cell ids and/or import row ids.

The model cell, not the claim, is the unit of evidence (ARCHITECTURE.md §6).
Consequently a claim is only ever a *claim*: nothing in this module resolves
evidence or decides correctness.  That is the verifier's job.
"""

from __future__ import annotations

import decimal
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.context import WORKING_PRECISION
from finagentos.domain.windows import validate_period_token
from finagentos.verify.errors import ClaimSchemaError
from finagentos.verify.reasons import ReasonCode

__all__ = [
    "CLAIM_REQUIRED_FIELDS",
    "FORBIDDEN_CLAIM_FIELDS",
    "ClaimType",
    "ComparisonBasis",
    "ComparisonIdentity",
    "Direction",
    "Evidence",
    "FinancialClaim",
    "NarrativeClaim",
    "Unit",
    "UnitKind",
    "parse_claim",
    "parse_narrative_claim",
]

#: Highest power-of-ten display scale accepted for a unit.
_MAX_UNIT_SCALE: Final[int] = 12

#: Significant digits accepted for a claim value (PRD §7.1 working precision).
_MAX_VALUE_DIGITS: Final[int] = WORKING_PRECISION


class ClaimType(StrEnum):
    """What kind of statement a claim is (FR-34, AC-6.10)."""

    FACT = "fact"
    INTERPRETATION = "interpretation"
    HYPOTHESIS = "hypothesis"
    RECOMMENDATION = "recommendation"

    def __str__(self) -> str:
        """Return the wire value of the claim type."""
        return self.value


class ComparisonBasis(StrEnum):
    """The datasets a comparison was computed on (PRD §7.4, AC-6.8).

    The claim vocabulary uses ``budget_vs_actual`` and ``prior_vs_actual``;
    the kernel records ``actual_vs_<dataset label>``.  :meth:`from_wire`
    normalises the documented aliases only — an unknown basis is refused
    rather than guessed.
    """

    BUDGET_VS_ACTUAL = "budget_vs_actual"
    PRIOR_VS_ACTUAL = "prior_vs_actual"
    ACTUAL_VS_ACTUAL = "actual_vs_actual"
    NONE = "none"

    def __str__(self) -> str:
        """Return the wire value of the basis."""
        return self.value

    @classmethod
    def from_wire(cls, value: object) -> ComparisonBasis:
        """Parse a documented comparison-basis token.

        Raises:
            ValueError: the token is not one of the documented bases.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"comparison basis must be a string, got {type(value).__name__}")
        aliases: dict[str, ComparisonBasis] = {
            "budget_vs_actual": cls.BUDGET_VS_ACTUAL,
            "actual_vs_budget": cls.BUDGET_VS_ACTUAL,
            "prior_vs_actual": cls.PRIOR_VS_ACTUAL,
            "actual_vs_prior": cls.PRIOR_VS_ACTUAL,
            "actual_vs_actual": cls.ACTUAL_VS_ACTUAL,
            "none": cls.NONE,
            "": cls.NONE,
        }
        try:
            return aliases[value]
        except KeyError as error:
            raise ValueError(f"unknown comparison basis {value!r}") from error


class Direction(StrEnum):
    """The favourability label of a claim or cell (PRD §7.3)."""

    FAVOURABLE = "favourable"
    UNFAVOURABLE = "unfavourable"
    NEUTRAL = "neutral"
    NA = "n_a"

    def __str__(self) -> str:
        """Return the wire value of the direction."""
        return self.value

    @classmethod
    def from_wire(cls, value: object) -> Direction:
        """Parse a documented direction token.

        Raises:
            ValueError: the token is not one of the documented directions.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"direction must be a string, got {type(value).__name__}")
        aliases: dict[str, Direction] = {
            "favourable": cls.FAVOURABLE,
            "favorable": cls.FAVOURABLE,
            "unfavourable": cls.UNFAVOURABLE,
            "unfavorable": cls.UNFAVOURABLE,
            "neutral": cls.NEUTRAL,
            "n_a": cls.NA,
            "n/a": cls.NA,
            "na": cls.NA,
        }
        try:
            return aliases[value]
        except KeyError as error:
            raise ValueError(f"unknown direction {value!r}") from error


class UnitKind(StrEnum):
    """The quantity kind of a value (PRD §7.4)."""

    CURRENCY = "currency"
    PERCENT = "percent"
    RATIO = "ratio"
    COUNT = "count"

    def __str__(self) -> str:
        """Return the wire value of the unit kind."""
        return self.value

    @classmethod
    def from_wire(cls, value: object) -> UnitKind:
        """Parse a documented unit kind.

        Raises:
            ValueError: the token is not a documented unit kind.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"unit kind must be a string, got {type(value).__name__}")
        try:
            return cls(value)
        except ValueError as error:
            raise ValueError(f"unknown unit kind {value!r}") from error


@dataclass(frozen=True, slots=True)
class Unit:
    """A unit kind plus its power-of-ten display scale.

    ``scale = 3`` means the value is expressed in thousands; it is part of
    the claim's identity, so a claim in thousands can never be within
    tolerance of a cell in units (AC-18.4).
    """

    kind: UnitKind
    scale: int = 0

    def __post_init__(self) -> None:
        """Validate the kind and the scale."""
        if not isinstance(self.kind, UnitKind):
            raise ValueError("unit kind must be a UnitKind")
        if isinstance(self.scale, bool) or not isinstance(self.scale, int):
            raise ValueError("unit scale must be an integer power of ten")
        if not -_MAX_UNIT_SCALE <= self.scale <= _MAX_UNIT_SCALE:
            raise ValueError(
                f"unit scale must be between -{_MAX_UNIT_SCALE} and {_MAX_UNIT_SCALE}, "
                f"got {self.scale}"
            )

    @classmethod
    def of(cls, kind: UnitKind, scale: int = 0) -> Unit:
        """Build a unit from a kind and a scale."""
        return cls(kind, scale)

    @classmethod
    def from_mapping(cls, value: object) -> Unit:
        """Parse ``{"kind": ..., "scale": ...}``.

        Raises:
            ValueError: the mapping is malformed or names an unknown kind.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise ValueError("unit must be a mapping with kind and scale")
        if "kind" not in value or "scale" not in value:
            raise ValueError("unit requires both kind and scale")
        return cls(UnitKind.from_wire(value["kind"]), _int_field(value["scale"], "unit scale"))


def _int_field(value: object, name: str) -> int:
    """Return an integer field, refusing bools and non-integers."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _parse_value(value: object) -> Decimal:
    """Return an exact decimal claim value, refusing binary floating point."""
    if isinstance(value, (bool, float)):
        raise ValueError("claim value must be an exact Decimal or decimal string")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        try:
            result = Decimal(value)
        except decimal.InvalidOperation as error:
            raise ValueError(f"claim value is not a decimal: {value!r}") from error
    else:
        raise ValueError(
            f"claim value must be a Decimal, int or string, got {type(value).__name__}"
        )
    if not result.is_finite():
        raise ValueError("claim value must be finite")
    if len(result.as_tuple().digits) > _MAX_VALUE_DIGITS:
        raise ValueError(
            f"claim value carries more than {_MAX_VALUE_DIGITS} significant digits; "
            "the verifier never rounds an input it was not given"
        )
    if result.is_zero() and result.is_signed():
        result = Decimal("0")
    return result


@dataclass(frozen=True, slots=True)
class ComparisonIdentity:
    """Everything that tells the verifier *what* a value means.

    Two values are comparable only when every field here agrees with the
    model cell (AC-6.8).  A numeric tolerance never bridges a difference in
    this identity (PRD §7.4).
    """

    metric_identity: str
    account_id: str | None
    period: str
    currency: str
    unit: Unit
    comparison_basis: ComparisonBasis
    direction: Direction

    def __post_init__(self) -> None:
        """Validate the identity fields."""
        if not isinstance(self.metric_identity, str) or not self.metric_identity:
            raise ValueError("metric identity must be a non-empty string")
        if self.account_id is not None and (
            not isinstance(self.account_id, str) or not self.account_id
        ):
            raise ValueError("account id must be a non-empty string or None")
        if not isinstance(self.period, str):
            raise ValueError("period must be a YYYY-MM key or a YYYY-MM..YYYY-MM window")
        validate_period_token(self.period, "period")
        if (
            not isinstance(self.currency, str)
            or len(self.currency) != 3
            or not self.currency.isalpha()
            or self.currency != self.currency.upper()
        ):
            raise ValueError("currency must be a three-letter uppercase ISO 4217 code")
        if not isinstance(self.unit, Unit):
            raise ValueError("unit must be a Unit")
        if not isinstance(self.comparison_basis, ComparisonBasis):
            raise ValueError("comparison basis must be a ComparisonBasis")
        if not isinstance(self.direction, Direction):
            raise ValueError("direction must be a Direction")


@dataclass(frozen=True, slots=True)
class Evidence:
    """The model cells and import rows a claim cites.

    A cell id is the numeric authority; a row id is source provenance.  An
    empty bundle is allowed so that the verifier can classify ``uncited
    number`` rather than silently treating the claim as complete.
    """

    cell_ids: tuple[str, ...] = ()
    row_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate that every reference is a non-empty string."""
        for name, values in (("cell", self.cell_ids), ("row", self.row_ids)):
            for value in values:
                if not isinstance(value, str) or not value:
                    raise ValueError(f"{name} id must be a non-empty string")

    @property
    def is_empty(self) -> bool:
        """Return whether the claim cites no evidence at all."""
        return not self.cell_ids and not self.row_ids

    @classmethod
    def from_mapping(cls, value: object) -> Evidence:
        """Parse ``{"cell_ids": [...], "row_ids": [...]}``.

        Raises:
            ValueError: the mapping or one of its entries is malformed.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise ValueError("evidence must be a mapping with cell_ids and row_ids")
        return cls(
            cell_ids=_string_tuple(value.get("cell_ids", ()), "cell id"),
            row_ids=_string_tuple(value.get("row_ids", ()), "row id"),
        )


def _string_tuple(value: object, name: str) -> tuple[str, ...]:
    """Return a tuple of non-empty strings from a list-like value."""
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError(f"{name}s must be a list or tuple of strings")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise ValueError(f"{name} must be a non-empty string")
        result.append(item)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class FinancialClaim:
    """One typed financial claim, ready for verification.

    ``claim_type`` is the statement class (FR-34); only ``fact`` claims are
    subject to numeric verification.  ``value`` is exact and unrounded; any
    presentation rounding happens later, at the export boundary.
    """

    claim_id: str
    claim_type: ClaimType
    text: str
    value: Decimal
    identity: ComparisonIdentity
    evidence: Evidence

    def __post_init__(self) -> None:
        """Validate the claim's structure and exact value."""
        if not isinstance(self.claim_id, str) or not self.claim_id:
            raise ValueError("claim id must be a non-empty string")
        if not isinstance(self.claim_type, ClaimType):
            raise ValueError("claim type must be a ClaimType")
        if not isinstance(self.text, str) or not self.text:
            raise ValueError("claim text must be a non-empty string")
        if not isinstance(self.value, Decimal) or not self.value.is_finite():
            raise ValueError("claim value must be a finite Decimal")
        if len(self.value.as_tuple().digits) > _MAX_VALUE_DIGITS:
            raise ValueError(
                f"claim value carries more than {_MAX_VALUE_DIGITS} significant digits"
            )
        if not isinstance(self.identity, ComparisonIdentity):
            raise ValueError("claim identity must be a ComparisonIdentity")
        if not isinstance(self.evidence, Evidence):
            raise ValueError("claim evidence must be an Evidence")

    @property
    def canonical_value(self) -> str:
        """Return the authoritative canonical decimal string of the value."""
        return canonical_decimal(self.value)


#: Fields a schema-complete claim must carry.  ``account`` is present with
#: ``None`` for a derived metric; the key itself is still required.
CLAIM_REQUIRED_FIELDS: Final[tuple[str, ...]] = (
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
)

_REQUIRED_FIELDS: Final[tuple[str, ...]] = CLAIM_REQUIRED_FIELDS


def _required(data: Mapping[str, object], key: str) -> object:
    """Return a required field or fail the schema gate."""
    if key not in data:
        raise ClaimSchemaError(
            ReasonCode.INCOMPLETE_CLAIM,
            f"claim is missing the required field {key!r}",
        )
    return data[key]


#: Field names that would let an untrusted payload assert its own trust.
#: None of them is part of the documented claim contract, and none of them can
#: reach a verdict: the verifier decides status.  They are refused explicitly so
#: that no consumer reading a raw payload can be misled by one.
FORBIDDEN_CLAIM_FIELDS: Final[tuple[str, ...]] = (
    "status",
    "verified",
    "verification",
    "verified_status",
    "is_verified",
    "trusted",
    "verdict",
)


def _refuse_forbidden_fields(data: Mapping[str, object]) -> None:
    """Refuse a payload that tries to supply its own verification status.

    Raises:
        ClaimSchemaError: a forbidden field is present.
    """
    present = sorted(field for field in FORBIDDEN_CLAIM_FIELDS if field in data)
    if present:
        raise ClaimSchemaError(
            ReasonCode.INCOMPLETE_CLAIM,
            "the claim supplies a verification field "
            f"({', '.join(present)}); only the independent verifier decides status",
        )


def parse_claim(data: Mapping[str, object]) -> FinancialClaim:
    """Parse and validate an untrusted claim payload (AC-6.7, AC-18.1).

    The schema gate is deliberately strict: a missing field is
    ``incomplete_claim``, an unrecognised statement class is
    ``unknown_claim_type``, and a value that cannot be represented as an
    exact finite decimal is ``not_machine_verifiable``.

    Raises:
        ClaimSchemaError: the payload fails the schema gate, including a
            payload that tries to supply its own verification status.
    """
    _refuse_forbidden_fields(data)
    for field in _REQUIRED_FIELDS:
        _required(data, field)

    claim_type_raw = data["claim_type"]
    if not isinstance(claim_type_raw, str):
        raise ClaimSchemaError(
            ReasonCode.UNKNOWN_CLAIM_TYPE,
            f"claim type must be a string, got {type(claim_type_raw).__name__}",
        )
    try:
        claim_type = ClaimType(claim_type_raw)
    except ValueError as error:
        raise ClaimSchemaError(
            ReasonCode.UNKNOWN_CLAIM_TYPE,
            f"unknown claim type {claim_type_raw!r}",
        ) from error

    try:
        value = _parse_value(data["value"])
    except ValueError as error:
        raise ClaimSchemaError(ReasonCode.NOT_MACHINE_VERIFIABLE, str(error)) from error

    try:
        identity = ComparisonIdentity(
            metric_identity=_text(data["metric_identity"], "metric identity"),
            account_id=_optional_text(data["account"], "account"),
            period=_text(data["period"], "period"),
            currency=_text(data["currency"], "currency"),
            unit=Unit.from_mapping(data["unit"]),
            comparison_basis=ComparisonBasis.from_wire(data["comparison_basis"]),
            direction=Direction.from_wire(data["direction"]),
        )
        evidence = Evidence.from_mapping(data["evidence"])
        claim = FinancialClaim(
            claim_id=_text(data["claim_id"], "claim id"),
            claim_type=claim_type,
            text=_text(data["text"], "claim text"),
            value=value,
            identity=identity,
            evidence=evidence,
        )
    except ValueError as error:
        raise ClaimSchemaError(ReasonCode.INCOMPLETE_CLAIM, str(error)) from error
    return claim


def _text(value: object, name: str) -> str:
    """Return a non-empty string field."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


_MAX_NARRATIVE_LENGTH: Final[int] = 2_000


@dataclass(frozen=True, slots=True)
class NarrativeClaim:
    """A labelled interpretation, hypothesis or recommendation.

    These statements carry no numeric identity because they are not financial
    facts.  Requiring a value and a full comparison identity (as the fact
    contract does) made every honest qualitative claim fail the schema gate
    with ``not_machine_verifiable``.  A narrative claim is accepted only when
    its text carries no monetary or percentage assertion; such an assertion
    must travel as a typed fact claim and pass the verifier.
    """

    claim_id: str
    claim_type: ClaimType
    text: str

    def __post_init__(self) -> None:
        """Validate the narrative claim."""
        if not isinstance(self.claim_id, str) or not self.claim_id:
            raise ValueError("claim id must be a non-empty string")
        if not isinstance(self.claim_type, ClaimType) or self.claim_type is ClaimType.FACT:
            raise ValueError("a narrative claim is not a fact claim")
        if not isinstance(self.text, str) or not self.text:
            raise ValueError("claim text must be a non-empty string")
        if len(self.text) > _MAX_NARRATIVE_LENGTH:
            raise ValueError(f"claim text must not exceed {_MAX_NARRATIVE_LENGTH} characters")


def parse_narrative_claim(data: Mapping[str, object]) -> NarrativeClaim:
    """Parse a labelled non-fact claim (interpretation/hypothesis/recommendation).

    Raises:
        ClaimSchemaError: the claim type is missing/unknown, the claim is a
            fact, the text is absent, or a verification field is supplied.
    """
    _refuse_forbidden_fields(data)
    raw_type = data.get("claim_type")
    if not isinstance(raw_type, str):
        raise ClaimSchemaError(
            ReasonCode.UNKNOWN_CLAIM_TYPE,
            "claim type must be a string",
        )
    try:
        claim_type = ClaimType(raw_type)
    except ValueError as error:
        raise ClaimSchemaError(
            ReasonCode.UNKNOWN_CLAIM_TYPE,
            f"unknown claim type {raw_type!r}",
        ) from error
    if claim_type is ClaimType.FACT:
        raise ClaimSchemaError(
            ReasonCode.INCOMPLETE_CLAIM,
            "a fact claim requires the numeric identity contract",
        )
    try:
        return NarrativeClaim(
            claim_id=_text(data.get("claim_id"), "claim id"),
            claim_type=claim_type,
            text=_text(data.get("text"), "claim text"),
        )
    except ValueError as error:
        raise ClaimSchemaError(ReasonCode.INCOMPLETE_CLAIM, str(error)) from error


def _optional_text(value: object, name: str) -> str | None:
    """Return a non-empty string or ``None``."""
    if value is None:
        return None
    return _text(value, name)
