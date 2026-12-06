"""Deterministic canonical JSON serialization and SHA-256 digests.

ARCHITECTURE.md §6 and §12 require that a state digest is computed over a
canonical serialization: sorted keys, fixed decimal formatting, LF line
endings, no locale dependence (NFR-13, PRD §7.7).  The digest must be
identical on Windows, Linux and macOS and on Python 3.11 and 3.12.

The rules implemented here:

* Object keys are sorted by their Unicode code point, so the output does not
  depend on dictionary insertion order.
* Separators are fixed (``,`` and ``:``) and the encoding is UTF-8, so no
  platform newline or locale can leak into the bytes.
* ``Decimal`` values serialise as their **canonical decimal string**
  (AGENTS.md rule 7) — never as a JSON float, which would lose the value.
* ``float`` values are rejected outright: a binary float in a deterministic
  artefact is a defect (PRD §7.1).
* ``NaN`` and infinity are rejected.
* The digest is the lowercase hexadecimal SHA-256 of the UTF-8 bytes.
"""

from __future__ import annotations

import decimal
import hashlib
import json
from json.encoder import encode_basestring as _escape
from typing import Final

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.errors import InvalidAmountError

__all__ = [
    "canonical_json",
    "canonical_json_bytes",
    "canonical_json_string",
    "sha256_digest",
    "sha256_hexdigest",
]

#: Separator between key and value in the canonical JSON form.
_KEY_SEPARATOR: Final[str] = ":"
#: Separator between items in the canonical JSON form.
_ITEM_SEPARATOR: Final[str] = ","


def canonical_json_string(text: str) -> str:
    """Return the canonical JSON string literal of ``text``.

    This is exactly :func:`canonical_json` applied to a bare string: the
    same escaping rules, byte for byte.  Callers that assemble a canonical
    object from known-shaped, already-canonical parts use it so the escaping
    rule lives in one place only.
    """
    return _escape(text)


def _canonicalize(value: object) -> object:
    """Convert a value into JSON-ready primitives with canonical decimals.

    Raises:
        InvalidAmountError: the value contains a float, a non-finite decimal
            or an object type that has no canonical representation.
    """
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, decimal.Decimal):
        return canonical_decimal(value)
    if isinstance(value, float):
        raise InvalidAmountError(
            "binary floating point is not allowed in a canonical artefact; use Decimal"
        )
    if isinstance(value, dict):
        return {str(key): _canonicalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(item) for item in value]
    if isinstance(value, (set, frozenset)):
        raise InvalidAmountError(
            "sets have no order-independent canonical representation; use a sorted list"
        )
    raise InvalidAmountError(f"value of type {type(value).__name__} has no canonical form")


def canonical_json(value: object) -> str:
    """Return the canonical JSON text of a value.

    The result is a pure function of the value: key order, platform and
    locale do not affect it.
    """
    prepared = _canonicalize(value)
    return json.dumps(
        prepared,
        sort_keys=True,
        separators=(_ITEM_SEPARATOR, _KEY_SEPARATOR),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_json_bytes(value: object) -> bytes:
    """Return the UTF-8 bytes of the canonical JSON text of a value."""
    return canonical_json(value).encode("utf-8")


def sha256_digest(value: object) -> str:
    """Return the lowercase hexadecimal SHA-256 digest of a canonical value.

    Equivalent values — the same numbers written differently, or the same
    mapping written in a different key order — produce the same digest.
    """
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def sha256_hexdigest(data: bytes | str) -> str:
    """Return the lowercase hexadecimal SHA-256 digest of raw bytes or text."""
    payload = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(payload).hexdigest()
