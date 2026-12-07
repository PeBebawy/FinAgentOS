"""Unit tests for the versioned mapping schema (AC-2.7)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from finagentos.ingest.errors import MappingError, MappingVersionError
from finagentos.ingest.mapping import (
    SUPPORTED_SCHEMA_VERSION,
    MappingSpec,
    load_mapping,
)

VALID: dict[str, object] = {
    "schema_version": "1.0.0",
    "format": "csv",
    "kind": "actual",
    "encoding": "utf-8",
    "delimiter": ",",
    "worksheet": None,
    "columns": {
        "account": "Account code",
        "period": "Month",
        "amount": "Amount (EUR)",
        "currency": "Currency",
    },
    "sign_convention": "as_provided",
    "period_format": "YYYY-MM",
    "decimal_separator": ".",
    "thousands_separator": None,
    "budget_scope": "monthly",
    "phasing": "none",
    "formula_policy": "refuse",
}


def test_committed_mappings_load_and_roundtrip(
    mapping_loader: Callable[[str], MappingSpec],
) -> None:
    """Every committed mapping file loads and round-trips through from_dict."""
    for path in sorted(Path("mappings").glob("*.json")):
        spec = MappingSpec.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
        again = MappingSpec.from_dict(spec.to_dict())
        assert again == spec
        assert spec.schema_version == SUPPORTED_SCHEMA_VERSION


def test_unknown_schema_version_fails_loudly() -> None:
    """An unknown schema version is refused with a clear message (AC-2.7)."""
    payload = {**VALID, "schema_version": "9.9.9"}
    with pytest.raises(MappingVersionError) as excinfo:
        MappingSpec.from_dict(payload)
    assert "9.9.9" in str(excinfo.value)
    assert "1.0.0" in str(excinfo.value)


def test_digest_is_deterministic_and_content_sensitive() -> None:
    """The mapping digest is stable and changes with the mapping content."""
    first = MappingSpec.from_dict(VALID)
    second = MappingSpec.from_dict(dict(VALID))
    assert first.digest() == second.digest()
    other = MappingSpec.from_dict({**VALID, "kind": "budget"})
    assert first.digest() != other.digest()


def test_digest_matches_manual_canonical_hash() -> None:
    """The digest equals the SHA-256 of the mapping's canonical JSON."""
    import hashlib

    spec = MappingSpec.from_dict(VALID)
    text = json.dumps(spec.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert spec.digest() == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_xlsx_mapping_requires_worksheet() -> None:
    """An xlsx mapping without a worksheet is refused."""
    with pytest.raises(MappingError):
        MappingSpec.from_dict({**VALID, "format": "xlsx"})


def test_annual_budget_requires_year_period_format() -> None:
    """An annual budget mapping must declare period_format YYYY and phasing."""
    with pytest.raises(MappingError):
        MappingSpec.from_dict({**VALID, "kind": "budget", "budget_scope": "annual"})
    spec = MappingSpec.from_dict(
        {
            **VALID,
            "kind": "budget",
            "budget_scope": "annual",
            "period_format": "YYYY",
            "phasing": "equal_split",
        }
    )
    assert spec.budget_scope == "annual"


def test_identical_separators_are_refused() -> None:
    """The decimal and thousands separators must differ."""
    with pytest.raises(MappingError):
        MappingSpec.from_dict({**VALID, "thousands_separator": "."})


def test_load_mapping_rejects_broken_json(tmp_path: Path) -> None:
    """A mapping file that is not JSON is refused."""
    path = tmp_path / "bad.json"
    path.write_text("not json {", encoding="utf-8")
    with pytest.raises(MappingError):
        load_mapping(path)


def test_required_columns_are_enforced() -> None:
    """Every required role must be bound to a non-empty header name."""
    columns = {
        "account": "Account code",
        "period": "Month",
        "amount": "Amount (EUR)",
        "currency": "Currency",
    }
    del columns["amount"]
    with pytest.raises(MappingError):
        MappingSpec.from_dict({**VALID, "columns": columns})


def test_dimensions_are_optional_and_round_trip_sorted() -> None:
    """A dimension mapping serialises deterministically, in name order."""
    spec = MappingSpec.from_dict(
        {
            **VALID,
            "dimensions": {
                "vendor": "Vendor",
                "cost_centre": "Cost centre",
                "department": "Dept",
                "project": "Project",
                "region": "Region",
            },
        }
    )
    assert spec.dimensions == (
        ("cost_centre", "Cost centre"),
        ("department", "Dept"),
        ("project", "Project"),
        ("region", "Region"),
        ("vendor", "Vendor"),
    )
    assert spec.to_dict()["dimensions"] == dict(spec.dimensions)
    assert MappingSpec.from_dict(spec.to_dict()) == spec
    assert spec.digest() != MappingSpec.from_dict(VALID).digest()


def test_a_mapping_without_dimensions_keeps_its_legacy_serialisation() -> None:
    """Old mapping files gain no dimension key, so their digest is stable."""
    spec = MappingSpec.from_dict(VALID)
    assert spec.dimensions == ()
    assert "dimensions" not in spec.to_dict()
    again = MappingSpec.from_dict(spec.to_dict())
    assert again == spec
    assert again.digest() == spec.digest()


def test_committed_legacy_mapping_serialises_exactly_as_committed(
    mapping_loader: Callable[[str], MappingSpec],
) -> None:
    """Every committed pre-dimension mapping round-trips without a new key."""
    for path in sorted(Path("mappings").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        spec = mapping_loader(path.name)
        assert spec.dimensions == ()
        assert spec.to_dict() == payload


@pytest.mark.parametrize(
    ("dimensions", "message"),
    [
        (["not", "an", "object"], "must be an object"),
        ({"cost_centre": ""}, "non-empty source column"),
        ({"": "Cost centre"}, "must start with a letter"),
        ({"1bad": "Cost centre"}, "must start with a letter"),
        ({"description": "Description"}, "reserved"),
        ({"cost_centre": "Account code"}, "already bound"),
        ({"a_dim": "Same", "b_dim": "Same"}, "already bound"),
    ],
)
def test_invalid_dimension_definitions_are_refused(dimensions: object, message: str) -> None:
    """Mistyped, reserved, conflicting and duplicate bindings are refused."""
    with pytest.raises(MappingError, match=message):
        MappingSpec.from_dict({**VALID, "dimensions": dimensions})


def test_duplicate_dimension_key_in_a_file_is_refused(tmp_path: Path) -> None:
    """A dimension name declared twice is refused, not last-value-wins."""
    base = json.dumps(VALID)[:-1]
    text = base + ', "dimensions": {"cost_centre": "A", "cost_centre": "B"}}'
    path = tmp_path / "duplicate.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(MappingError, match="duplicate key"):
        load_mapping(path)
