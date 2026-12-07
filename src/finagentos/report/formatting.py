"""Presentation formatting for management reports (B7).

Formatting happens only at the export boundary (PRD §7.4).  Every function
takes an exact ``Decimal`` and returns a display string; none recomputes a
financial value.  All output is locale-independent.
"""

from __future__ import annotations

import decimal
import html
import re
from decimal import Decimal
from typing import Final

__all__ = [
    "csv_number",
    "escape_html",
    "format_money",
    "format_percentage",
    "format_ratio",
    "neutralise_csv_cell",
]

#: Half-up is the single rounding rule of PRD §7.4.
_ROUNDING = decimal.ROUND_HALF_UP

#: Text that a spreadsheet may interpret as a formula (AC-8.6).
_FORMULA_PREFIX: Final[re.Pattern[str]] = re.compile(r"^[\s]*[=+\-@\t\r]")

#: C0 control characters that are never valid in an HTML text node.
_HTML_CONTROL: Final[re.Pattern[str]] = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _quantize(value: Decimal, exponent: int) -> Decimal:
    quantum = Decimal(1).scaleb(-exponent)
    with decimal.localcontext() as context:
        context.prec = 64
        context.rounding = _ROUNDING
        return value.quantize(quantum)


def _grouped(text: str) -> str:
    """Insert thousands separators into the integer part of a decimal string."""
    sign = ""
    if text.startswith("-"):
        sign = "-"
        text = text[1:]
    integer, _, fraction = text.partition(".")
    integer = f"{int(integer):,}"
    return f"{sign}{integer}.{fraction}" if fraction else f"{sign}{integer}"


def format_money(value: Decimal | None, exponent: int = 2) -> str:
    """Format an exact amount for display, or ``n/a`` when unavailable."""
    if value is None:
        return "n/a"
    return _grouped(f"{_quantize(value, exponent):.{exponent}f}")


def format_percentage(value: Decimal | None, places: int = 2) -> str:
    """Format a ratio (``1 == 100 %``) as a percentage, or ``n/a``."""
    if value is None:
        return "n/a"
    scaled = value * Decimal(100)
    rounded = _quantize(scaled, places)
    return f"{_grouped(f'{rounded:.{places}f}')} %"


def format_ratio(value: Decimal | None, places: int = 4) -> str:
    """Format a dimensionless ratio, or ``n/a``."""
    if value is None:
        return "n/a"
    rounded = _quantize(value, places)
    return f"{_grouped(f'{rounded:.{places}f}')}"


def escape_html(value: object) -> str:
    """Escape any value for HTML text or attribute context.

    ``html.escape`` handles ``&``, ``<``, ``>`` and quotes.  C0 control
    characters other than tab/newline/carriage return are removed so a value
    cannot smuggle a control byte into the document.
    """
    text = "" if value is None else str(value)
    return html.escape(_HTML_CONTROL.sub("", text), quote=True)


def neutralise_csv_cell(value: object) -> str:
    """Return a text cell that cannot execute as a spreadsheet formula.

    A value whose first non-space character is ``=``, ``+``, ``-``, ``@``,
    a tab or a carriage return is prefixed with an apostrophe.  Numeric
    fields are written by the caller through :func:`csv_number`, never
    through this function, so a genuine negative amount stays numeric.
    """
    text = "" if value is None else str(value)
    if _FORMULA_PREFIX.match(text):
        return "'" + text
    return text


def csv_number(value: Decimal | None, exponent: int = 2) -> str:
    """Return a plain numeric CSV field, or an empty field when unavailable."""
    if value is None:
        return ""
    return f"{_quantize(value, exponent):.{exponent}f}"
