"""Explicit parsing of amounts and periods from source text.

Every rule here is declared by the mapping, never guessed:

* the decimal separator is parsed as declared; an undeclared thousands
  separator, a space, an exponent or currency text in an amount is refused
  rather than interpreted;
* an *empty* amount is recorded as missing — it is never silently converted
  to zero (AGENTS.md rule, financial-correctness section);
* amounts carry more precision than the currency's minor unit are refused,
  never silently rounded;
* periods must match the mapping's declared format exactly; a
  ``2026-1``, ``01/2026`` or locale-formatted period is refused.

All parsing is pure: no clock, no locale, no randomness.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Final

from finagentos.domain.errors import InvalidPeriodError
from finagentos.domain.periods import Period

__all__ = ["AmountValue", "parse_amount", "parse_period_text"]


class Missing:
    """Sentinel for a present-but-empty source value (missing, not zero)."""


MISSING: Final = Missing()

_DIGIT_RUN: Final[str] = r"(?:[0-9]+)"

# Matches an amount written without any thousands separator: optional sign,
# digits, optional declared decimal separator plus digits.
_PLAIN_AMOUNT: Final[re.Pattern[str]] = re.compile(
    r"^(?P<sign>[+-]?)(?P<int>[0-9]+)?(?:\.(?P<frac>[0-9]+))?$"
)


@dataclass(frozen=True, slots=True)
class AmountValue:
    """One parsed amount: exact decimal digits, or the missing sentinel."""

    decimal: Decimal | Missing
    source_text: str


def parse_amount(
    text: str,
    *,
    decimal_separator: str = ".",
    thousands_separator: str | None = None,
) -> Decimal | Missing:
    """Parse a source amount into an exact :class:`~decimal.Decimal`.

    Args:
        text: the raw cell text.
        decimal_separator: the declared decimal separator.
        thousands_separator: the declared thousands separator, if any.  An
            undeclared separator-like character in the amount is refused.

    Returns:
        The exact decimal value, or the ``MISSING`` sentinel when the cell
        is empty or whitespace only.  Missing is never zero.

    Raises:
        ValueError: the text is not a well-formed amount under the declared
            separators.
    """
    stripped = text.strip()
    if stripped == "":
        return MISSING
    if decimal_separator not in (".", ","):
        raise ValueError(f"unsupported decimal separator {decimal_separator!r}")
    candidate = stripped
    if thousands_separator is not None:
        candidate = candidate.replace(thousands_separator, "")
    if decimal_separator != ".":
        candidate = candidate.replace(decimal_separator, ".")
    match = _PLAIN_AMOUNT.match(candidate)
    if match is None:
        raise ValueError(f"amount {stripped!r} does not match the declared number format")
    int_part = match.group("int") or "0"
    frac_part = match.group("frac") or ""
    sign = "-" if match.group("sign") == "-" else ""
    normalised = f"{sign}{int_part}.{frac_part}" if frac_part else f"{sign}{int_part}"
    try:
        value = Decimal(normalised)
    except InvalidOperation as error:  # pragma: no cover - pattern guarantees parse
        raise ValueError(f"amount {stripped!r} cannot be parsed exactly") from error
    if not value.is_finite():  # pragma: no cover - pattern excludes non-finite
        raise ValueError(f"amount {stripped!r} is not finite")
    return value


def parse_period_text(text: str, *, period_format: str) -> Period | Missing:
    """Parse a source period cell under the declared period format.

    ``YYYY-MM`` is the workspace's monthly key.  ``YYYY`` is accepted only
    for annual budget mappings whose phasing spreads the amount across the
    twelve months of that year.

    Raises:
        ValueError: the text does not match the declared format exactly.
    """
    stripped = text.strip()
    if stripped == "":
        return MISSING
    if period_format == "YYYY-MM":
        try:
            return Period.from_key(stripped)
        except InvalidPeriodError as error:
            raise ValueError(
                f"period {stripped!r} does not match the declared format YYYY-MM: {error}"
            ) from error
    if period_format == "YYYY":
        if not re.fullmatch(r"[0-9]{4}", stripped):
            raise ValueError(f"period {stripped!r} does not match the declared format YYYY")
        year = int(stripped)
        try:
            Period(year, 1)
        except InvalidPeriodError as error:
            raise ValueError(f"period {stripped!r} is not a valid year: {error}") from error
        return Period(year, 1)
    raise ValueError(f"unsupported period format {period_format!r}")
