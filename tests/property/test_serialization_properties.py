"""Property-based tests for canonical serialization and digests.

Covers NFR-3 (identical inputs ⇒ identical output bytes), NFR-13 (digest
stable across machines) and PRD §7.7 (the state digest is a hash over a
canonical serialization).

The properties asserted are structural: key order never matters, equivalent
numeric spellings never matter, and a changed value always changes the
digest.
"""

from __future__ import annotations

import decimal
import json

from hypothesis import given
from hypothesis import strategies as st

from finagentos.domain.serialization import canonical_json, canonical_json_bytes, sha256_digest

D = decimal.Decimal

json_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(10**12), max_value=10**12),
    st.text(max_size=20),
    st.decimals(
        min_value=D("-1000000"),
        max_value=D("1000000"),
        places=4,
        allow_nan=False,
        allow_infinity=False,
    ),
)

json_values = st.recursive(
    json_scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=5),
        st.dictionaries(st.text(min_size=1, max_size=8), children, max_size=5),
    ),
    max_leaves=15,
)


@given(st.dictionaries(st.text(min_size=1, max_size=8), json_scalars, max_size=6))
def test_key_insertion_order_does_not_change_the_canonical_form(mapping: dict[str, object]) -> None:
    """Re-inserting the same pairs in another order gives the same text."""
    reversed_mapping = dict(reversed(list(mapping.items())))
    assert canonical_json(mapping) == canonical_json(reversed_mapping)


@given(st.dictionaries(st.text(min_size=1, max_size=8), json_scalars, max_size=6))
def test_key_insertion_order_does_not_change_the_digest(mapping: dict[str, object]) -> None:
    """The digest is stable across dictionary ordering (NFR-13)."""
    reversed_mapping = dict(reversed(list(mapping.items())))
    assert sha256_digest(mapping) == sha256_digest(reversed_mapping)


@given(st.dictionaries(st.text(min_size=1, max_size=8), json_scalars, max_size=6))
def test_equivalent_numeric_spellings_give_the_same_digest(mapping: dict[str, object]) -> None:
    """1, 1.0 and 1.00 are the same value and hash identically."""
    rewritten = {
        key: (D(str(value)).normalize() if isinstance(value, decimal.Decimal) else value)
        for key, value in mapping.items()
    }
    assert sha256_digest(mapping) == sha256_digest(rewritten)


@given(json_values)
def test_canonical_json_is_valid_json(value: object) -> None:
    """The canonical text parses back as JSON."""
    json.loads(canonical_json(value))


@given(json_values)
def test_canonical_bytes_decode_as_utf8(value: object) -> None:
    """The canonical bytes are valid UTF-8 with no stray carriage returns."""
    payload = canonical_json_bytes(value)
    assert b"\r" not in payload
    assert payload.decode("utf-8") == canonical_json(value)


@given(st.dictionaries(st.text(min_size=1, max_size=8), json_scalars, min_size=1))
def test_a_changed_value_changes_the_digest(mapping: dict[str, object]) -> None:
    """Different content never collides with the original digest."""
    key = next(iter(mapping))
    changed = dict(mapping)
    changed[key] = "a-different-value"
    assert sha256_digest(mapping) != sha256_digest(changed)


@given(json_values)
def test_canonical_json_is_idempotent(value: object) -> None:
    """Canonicalising an already canonical document changes nothing."""
    once = canonical_json(value)
    assert canonical_json(json.loads(once)) == once


@given(
    st.recursive(
        st.one_of(
            st.none(),
            st.booleans(),
            st.integers(min_value=-(10**12), max_value=10**12),
            st.text(max_size=20),
        ),
        lambda children: st.one_of(
            st.lists(children, max_size=5),
            st.dictionaries(st.text(min_size=1, max_size=8), children, max_size=5),
        ),
        max_leaves=15,
    )
)
def test_canonical_json_matches_the_stdlib_encoder(value: object) -> None:
    """The canonical text equals the stdlib encoder's sorted-keys output.

    Independent oracle: ``json.dumps`` with the same settings must produce
    byte-identical text for every value the canonicaliser accepts, so the
    hand-assembled canonical texts used by the import pipeline and the
    change log cannot drift from the documented canonical form (NFR-13).
    """
    expected = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    assert canonical_json(value) == expected
