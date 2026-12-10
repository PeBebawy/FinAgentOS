"""Independent golden references for the v2 financial evaluation dataset.

Every number in :data:`GOLDEN` is derived here from the published *synthetic
source constants* — the November 2026 per-account amounts of the fictional
Northwind company — using plain ``decimal.Decimal`` arithmetic in a dedicated
context.  Nothing in this module imports the financial kernel, the agent, the
fact pack or the verifier.  The only shared helper is the canonical decimal
*serialiser*, which turns a ``Decimal`` into a string and computes nothing.

The module is therefore an independent oracle: if the kernel and this module
disagree, the kernel is wrong or the dataset is wrong, and the evaluation
fails loudly instead of silently agreeing with the implementation under test.
``tests/integration/evaluation/test_golden_references.py`` cross-checks the
oracle against the kernel's authenticated fact pack and against the committed
dataset file.

Amounts are transcribed as integer minor units (EUR cents) so that no binary
floating point ever appears.  The provenance of each literal is stated inline
in the source mapping below.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Final

from finagentos.domain.canonical import canonical_decimal

__all__ = ["GOLDEN", "GOLDEN_VERSION", "canonical", "reference_facts"]

#: Version of the independent reference model.
GOLDEN_VERSION: Final[str] = "1.0.0"

#: Arithmetic precision of the reference model.  It must equal the precision
#: the kernel documents for a relative variance (28 significant digits); a
#: mismatch is a real disagreement, not a rounding difference to hide.
_PRECISION: Final[int] = 28

#: November 2026 per-account amounts in integer EUR minor units.
#:
#: ``(actual_minor, budget_minor)``.  Derivation of each literal:
#:
#: * REV-SUB     1100 units * EUR 31.00 = 3,410,000 ; 1000 * EUR 30.00 = 3,000,000
#: * REV-SVC     fixed synthetic source row 1,100,000 ; 1,200,000
#: * REV-LIC     fixed synthetic source row   250,000 ;   200,000
#: * REV-PARTNER fixed synthetic source row    50,000 ;         0
#: * COGS-HOST   2300 units * EUR 0.55 = 126,500 ; 2000 * EUR 0.50 = 100,000
#: * COGS-SUPP   480 units * EUR 20.00 - EUR 300.00 = 930,000 ; 500 * 20.00 = 1,000,000
#: * OPX-PEOPLE  fixed synthetic source row 4,200,000 ; 4,000,000
#: * OPX-MKT     fixed synthetic source row   950,000 ;   800,000
#: * OPX-IT      fixed synthetic source row   302,000 ;   300,000
#: * OPX-GA      fixed synthetic source row   510,000 ;   500,000
_LEAF_MINOR: Final[dict[str, tuple[int, int]]] = {
    "REV-SUB": (3_410_000, 3_000_000),
    "REV-SVC": (1_100_000, 1_200_000),
    "REV-LIC": (250_000, 200_000),
    "REV-PARTNER": (50_000, 0),
    "COGS-HOST": (126_500, 100_000),
    "COGS-SUPP": (930_000, 1_000_000),
    "OPX-PEOPLE": (4_200_000, 4_000_000),
    "OPX-MKT": (950_000, 800_000),
    "OPX-IT": (302_000, 300_000),
    "OPX-GA": (510_000, 500_000),
}

_REVENUE: Final[tuple[str, ...]] = ("REV-SUB", "REV-SVC", "REV-LIC", "REV-PARTNER")
_COGS: Final[tuple[str, ...]] = ("COGS-HOST", "COGS-SUPP")
_OPEX: Final[tuple[str, ...]] = ("OPX-PEOPLE", "OPX-MKT", "OPX-IT", "OPX-GA")

_PERIOD: Final[str] = "2026-11"
_PRIOR_PERIOD: Final[str] = "2026-10"
_CURRENCY: Final[str] = "EUR"


def canonical(value: Decimal) -> str:
    """Return the canonical decimal string of a reference value."""
    return canonical_decimal(value)


def _eur(minor: int) -> Decimal:
    """Return exact euros from integer minor units."""
    return Decimal(minor) / Decimal(100)


def _pct(actual: Decimal, budget: Decimal) -> Decimal:
    """Return the relative variance; a zero budget has no percentage.

    The reference book only requests a percentage where the budget is
    non-zero; a caller that reaches the zero branch has a bug, so it raises
    rather than returning a misleading ``None`` that serialises as zero.
    """
    if budget == 0:
        raise ValueError("a zero budget has no defined relative variance")
    return (actual - budget) / abs(budget)


def _build() -> dict[str, str]:
    """Build every reference value under one explicit decimal context."""
    with localcontext() as context:
        context.prec = _PRECISION

        actual = {code: _eur(pair[0]) for code, pair in _LEAF_MINOR.items()}
        budget = {code: _eur(pair[1]) for code, pair in _LEAF_MINOR.items()}

        revenue = sum((actual[code] for code in _REVENUE), Decimal(0))
        revenue_budget = sum((budget[code] for code in _REVENUE), Decimal(0))
        cogs = sum((actual[code] for code in _COGS), Decimal(0))
        cogs_budget = sum((budget[code] for code in _COGS), Decimal(0))
        opex = sum((actual[code] for code in _OPEX), Decimal(0))
        opex_budget = sum((budget[code] for code in _OPEX), Decimal(0))
        gross_profit = revenue - cogs
        gross_profit_budget = revenue_budget - cogs_budget
        operating_result = gross_profit - opex
        operating_result_budget = gross_profit_budget - opex_budget

        values: dict[str, str] = {
            "period": _PERIOD,
            "prior_period": _PRIOR_PERIOD,
            "currency": _CURRENCY,
            "revenue.actual": canonical(revenue),
            "revenue.budget": canonical(revenue_budget),
            "revenue.variance": canonical(revenue - revenue_budget),
            "revenue.pct": canonical(_pct(revenue, revenue_budget)),
            "cogs.actual": canonical(cogs),
            "cogs.budget": canonical(cogs_budget),
            "cogs.variance": canonical(cogs - cogs_budget),
            "cogs.pct": canonical(_pct(cogs, cogs_budget)),
            "gross_profit.actual": canonical(gross_profit),
            "gross_profit.budget": canonical(gross_profit_budget),
            "gross_profit.variance": canonical(gross_profit - gross_profit_budget),
            "gross_profit.pct": canonical(_pct(gross_profit, gross_profit_budget)),
            "opex.actual": canonical(opex),
            "opex.budget": canonical(opex_budget),
            "opex.variance": canonical(opex - opex_budget),
            "opex.pct": canonical(_pct(opex, opex_budget)),
            "operating_result.actual": canonical(operating_result),
            "operating_result.budget": canonical(operating_result_budget),
            "operating_result.variance": canonical(operating_result - operating_result_budget),
            "operating_result.pct": canonical(_pct(operating_result, operating_result_budget)),
            "gross_margin.actual": canonical(gross_profit / revenue),
            "gross_margin.budget": canonical(gross_profit_budget / revenue_budget),
            "gross_margin.difference": canonical(
                gross_profit / revenue - gross_profit_budget / revenue_budget
            ),
            "operating_margin.actual": canonical(operating_result / revenue),
            "operating_margin.budget": canonical(operating_result_budget / revenue_budget),
            "operating_margin.difference": canonical(
                operating_result / revenue - operating_result_budget / revenue_budget
            ),
            # Subscription revenue is a level account: 1,100 * 31.00 = 34,100
            # actual against 1,000 * 30.00 = 30,000 budget.
            "REV-SUB.actual": canonical(actual["REV-SUB"]),
            "REV-SUB.budget": canonical(budget["REV-SUB"]),
            "REV-SUB.variance": canonical(actual["REV-SUB"] - budget["REV-SUB"]),
            "REV-SUB.pct": canonical(_pct(actual["REV-SUB"], budget["REV-SUB"])),
            "REV-SVC.actual": canonical(actual["REV-SVC"]),
            "REV-SVC.variance": canonical(actual["REV-SVC"] - budget["REV-SVC"]),
            "REV-PARTNER.actual": canonical(actual["REV-PARTNER"]),
            "REV-PARTNER.budget": canonical(budget["REV-PARTNER"]),
            "REV-PARTNER.variance": canonical(actual["REV-PARTNER"] - budget["REV-PARTNER"]),
            "COGS-SUPP.variance": canonical(actual["COGS-SUPP"] - budget["COGS-SUPP"]),
            "OPX-PEOPLE.actual": canonical(actual["OPX-PEOPLE"]),
            "OPX-PEOPLE.variance": canonical(actual["OPX-PEOPLE"] - budget["OPX-PEOPLE"]),
            # Rate/volume decomposition of REV-SUB.
            # volume = (actual qty - budget qty) * budget rate = 100 * 30.00 = 3,000
            # rate   = (actual rate - budget rate) * actual qty = 1.00 * 1,100 = 1,100
            # the two effects reconcile exactly to the 4,100 variance, so the
            # unexplained residual is zero.
            "decomposition.REV-SUB.volume": canonical(Decimal(100) * Decimal("30.00")),
            "decomposition.REV-SUB.rate": canonical(Decimal("1.00") * Decimal(1100)),
            "decomposition.REV-SUB.unexplained": "0",
            # Operating-result contributions: revenue adds its variance,
            # a cost line subtracts its variance (a cost overrun is negative).
            "contribution.REV-SUB": canonical(actual["REV-SUB"] - budget["REV-SUB"]),
            "contribution.REV-SVC": canonical(actual["REV-SVC"] - budget["REV-SVC"]),
            "contribution.OPX-PEOPLE": canonical(-(actual["OPX-PEOPLE"] - budget["OPX-PEOPLE"])),
            "contribution.COGS-HOST": canonical(-(actual["COGS-HOST"] - budget["COGS-HOST"])),
            # Multi-period windows.  Every account line is constant for all
            # twelve 2026 months except partner revenue, which exists only in
            # November, so the cost windows are complete and the revenue
            # window is explicitly incomplete (never zero).
            "window.ytd.cogs.actual": canonical(cogs * 11),
            "window.ytd.cogs.budget": canonical(cogs_budget * 11),
            "window.ytd.cogs.variance": canonical((cogs - cogs_budget) * 11),
            "window.qtd.cogs.actual": canonical(cogs * 2),
            "window.qtd.cogs.budget": canonical(cogs_budget * 2),
            "window.qtd.cogs.variance": canonical((cogs - cogs_budget) * 2),
            # Prior-period comparison: REV-SUB is the same 34,100 in both
            # months, so the difference is a measured zero, not missing data.
            "compare.REV-SUB.current": canonical(actual["REV-SUB"]),
            "compare.REV-SUB.prior": canonical(actual["REV-SUB"]),
            "compare.REV-SUB.difference": "0",
            # Recorded import quality of the demo workspace.
            "data_quality.rows_read": "303",
            "data_quality.accepted": "303",
            "data_quality.warning": "0",
            "data_quality.blocked": "0",
            "data_quality.unavailable_count": "15",
        }
        return values


#: The immutable golden reference book, keyed by ``<subject>.<measure>``.
GOLDEN: Final[dict[str, str]] = _build()


def reference_facts() -> dict[str, str]:
    """Return a copy of the golden reference book."""
    return dict(GOLDEN)
