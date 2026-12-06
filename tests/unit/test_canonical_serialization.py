"""Canonical serialization and digest tests (NFR-3, NFR-13, PRD §7.7).

Expected canonical strings are hand-derived from the format rule in
ARCHITECTURE.md §6: optional '-', digits, optional fraction, no exponent, no
trailing zeros, '-0' normalised to '0'.
"""

from __future__ import annotations

import decimal
import hashlib
import json

import pytest

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.errors import InvalidAmountError
from finagentos.domain.serialization import (
    canonical_json,
    canonical_json_bytes,
    sha256_digest,
    sha256_hexdigest,
)

D = decimal.Decimal


# -- canonical decimal strings --------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("12.3400", "12.34"),
        ("12.34", "12.34"),
        ("12", "12"),
        ("1200", "1200"),
        ("0.5", "0.5"),
        ("-0.5", "-0.5"),
        ("0.00", "0"),
        ("-0.00", "0"),
        ("-0", "0"),
        ("0", "0"),
        ("1E+3", "1000"),
        ("1.5E+3", "1500"),
        ("1E-7", "0.0000001"),
        ("-1E-7", "-0.0000001"),
        ("1234567890.123456789", "1234567890.123456789"),
    ],
)
def test_canonical_decimal_format(value: str, expected: str) -> None:
    """The canonical string follows the documented format exactly."""
    assert canonical_decimal(D(value)) == expected


def test_canonical_decimal_never_uses_an_exponent() -> None:
    """A large value is written out in full, never as 1E+30."""
    canonical = canonical_decimal(D("1E+30"))
    assert "E" not in canonical
    assert canonical == "1" + "0" * 30


def test_canonical_decimal_rejects_non_finite_values() -> None:
    """NaN and infinity have no canonical form."""
    with pytest.raises(InvalidAmountError):
        canonical_decimal(D("NaN"))
    with pytest.raises(InvalidAmountError):
        canonical_decimal(D("Infinity"))


def test_canonical_decimal_rejects_a_float() -> None:
    """Only decimals are canonicalised."""
    with pytest.raises(InvalidAmountError):
        canonical_decimal(0.1)  # type: ignore[arg-type]


# -- canonical JSON --------------------------------------------------------


def test_canonical_json_is_independent_of_key_insertion_order() -> None:
    """Two mappings with the same content serialise identically."""
    first = {"b": 2, "a": 1, "c": 3}
    second = {"c": 3, "a": 1, "b": 2}
    assert canonical_json(first) == canonical_json(second)


def test_canonical_json_sorts_keys() -> None:
    """Keys are emitted in sorted order."""
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_canonical_json_has_no_incidental_whitespace() -> None:
    """The separators are fixed, so the bytes are stable."""
    assert canonical_json({"a": 1, "b": [1, 2]}) == '{"a":1,"b":[1,2]}'


def test_canonical_json_serialises_decimals_as_canonical_strings() -> None:
    """A decimal becomes a JSON string, never a float (AGENTS.md rule 7)."""
    rendered = canonical_json({"value": D("12.3400")})
    assert rendered == '{"value":"12.34"}'
    assert "12.34" in rendered
    assert json.loads(rendered)["value"] == "12.34"


def test_canonical_json_rejects_floats() -> None:
    """A binary float cannot enter a deterministic artefact."""
    with pytest.raises(InvalidAmountError):
        canonical_json({"value": 0.1})


def test_canonical_json_rejects_sets() -> None:
    """A set has no order-independent canonical form."""
    with pytest.raises(InvalidAmountError):
        canonical_json({"value": {1, 2}})


def test_canonical_json_bytes_are_utf8() -> None:
    """The canonical bytes are UTF-8, independent of platform newline."""
    payload = canonical_json_bytes({"name": "Ünïcode"})
    assert payload == '{"name":"Ünïcode"}'.encode()
    assert b"\r\n" not in payload


# -- digests ---------------------------------------------------------------


def test_digest_is_the_sha256_of_the_canonical_bytes() -> None:
    """The digest is reproducible from the canonical text alone."""
    value = {"period": "2026-12", "actual": D("1234.50")}
    expected = hashlib.sha256(canonical_json_bytes(value)).hexdigest()
    assert sha256_digest(value) == expected
    assert len(expected) == 64


def test_digest_is_stable_across_equivalent_inputs() -> None:
    """Equivalent values written differently produce the same digest."""
    first = {"amount": D("100.00"), "period": "2026-12"}
    second = {"amount": D("100"), "period": "2026-12"}
    assert sha256_digest(first) == sha256_digest(second)


def test_digest_is_stable_across_key_insertion_order() -> None:
    """Dictionary order does not change the digest."""
    first = {"a": 1, "b": 2}
    second = {"b": 2, "a": 1}
    assert sha256_digest(first) == sha256_digest(second)


def test_digest_changes_when_the_value_changes() -> None:
    """A changed input changes the digest."""
    assert sha256_digest({"a": 1}) != sha256_digest({"a": 2})


def test_hexdigest_of_raw_text() -> None:
    """Raw text is hashed as UTF-8 bytes."""
    assert sha256_hexdigest("abc") == hashlib.sha256(b"abc").hexdigest()
