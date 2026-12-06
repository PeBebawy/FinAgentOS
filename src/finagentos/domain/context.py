"""Explicit decimal contexts for authoritative financial arithmetic.

Two contexts are declared here and nowhere else:

``MONEY_CONTEXT``
    Used for every intermediate arithmetic operation on money.  It has the
    working precision of 28 significant digits mandated by PRD §7.1 and it
    **traps** ``Inexact``: an operation that would need more digits than the
    context provides raises instead of silently rounding.  Silent loss of
    precision in a money path is a defect, not a rounding decision.

``ROUNDING_CONTEXT``
    Used only at declared boundaries (presentation and export), where a
    rounding *is* the intent.  It carries a wider precision so that
    quantisation never fails merely because the integer part is wide, and it
    does not trap ``Inexact`` because the discarded digits are the point.

Both contexts use ``ROUND_HALF_UP``, the single rounding rule of PRD §7.4
("All rounding is half-up").  ``decimal.ROUND_HALF_UP`` rounds a tie *away
from zero*, which is the financial convention (ISO 99534 ``HalfUp``): ``2.5``
becomes ``3`` and ``-2.5`` becomes ``-3``.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Context, Inexact
from typing import Final

__all__ = [
    "MONEY_CONTEXT",
    "ROUNDING_CONTEXT",
    "WORKING_PRECISION",
]

#: Working precision in significant digits (PRD §7.1).
WORKING_PRECISION: Final[int] = 28

#: Context for intermediate money arithmetic; traps ``Inexact``.
MONEY_CONTEXT: Final[Context] = Context(
    prec=WORKING_PRECISION,
    rounding=ROUND_HALF_UP,
    traps=[Inexact],
)

#: Context for declared rounding boundaries; wider so quantisation succeeds.
ROUNDING_CONTEXT: Final[Context] = Context(
    prec=64,
    rounding=ROUND_HALF_UP,
)
