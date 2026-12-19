"""Deterministic, evidence-grounded financial commentary.

This module turns *verified* facts into short professional statements.  It is
not a second calculator: every number it prints is a value the independent
verifier already sealed, copied from the typed claim fields.  It performs no
arithmetic on two different facts and never derives a new financial value.

Separation of concerns stays explicit:

* a **verified fact** is rendered by :mod:`finagentos.agent.response`;
* a **deterministic observation** is produced here, from a verified fact and
  its metric identity alone;
* **interpretation**, **hypothesis** and **recommendation** text comes from the
  model and is labelled separately, never as a fact.

The rules are deliberately small and documented, and they encode the
distinctions that matter to a controller:

* a favourable variance on a negative result is not profitability;
* a margin *level* is a percentage, a margin *difference* is percentage points;
* a signed contribution is an arithmetic decomposition, not a proven cause;
* an unavailable value is not zero.
"""

from __future__ import annotations

import decimal
from collections.abc import Sequence
from decimal import Decimal
from typing import Final

from finagentos.agent.response_types import VerifiedFact

__all__ = [
    "COMMENTARY_LAYER_VERSION",
    "build_financial_commentary",
    "format_money",
    "format_percentage_points",
    "format_ratio_percent",
    "period_label",
]

COMMENTARY_LAYER_VERSION: Final[str] = "1.0.0"

_PRESENTATION: Final[decimal.Context] = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_UP)
_MONTHS: Final[tuple[str, ...]] = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_PROFIT_METRICS: Final[frozenset[str]] = frozenset({"gross_profit", "operating_result"})
_MARGIN_LABELS: Final[dict[str, str]] = {
    "gross_margin": "Gross margin",
    "operating_margin": "Operating margin",
}
_PNL_LABELS: Final[dict[str, str]] = {
    "revenue": "Total revenue",
    "cogs": "Cost of goods sold",
    "gross_profit": "Gross profit",
    "opex": "Operating expenses",
    "operating_result": "Operating result",
}


def format_money(value: Decimal, currency: str) -> str:
    """Format an exact amount for presentation only (rounded at the boundary)."""
    with decimal.localcontext(_PRESENTATION):
        quantized = value.quantize(Decimal("0.01"))
    rendered = f"{abs(quantized):,}"
    sign = "-" if quantized < 0 else ""
    return f"{sign}{currency} {rendered}".strip()


def format_ratio_percent(ratio: Decimal) -> str:
    """Format a ratio level (``1 == 100%``) as a percentage."""
    with decimal.localcontext(_PRESENTATION):
        presented = ratio * Decimal(100)
    return f"{presented.quantize(Decimal('0.01'))}%"


def format_percentage_points(ratio: Decimal) -> str:
    """Format a ratio *difference* as percentage points, never as a percent."""
    with decimal.localcontext(_PRESENTATION):
        presented = ratio * Decimal(100)
    return f"{presented.quantize(Decimal('0.01'))} percentage points"


def period_label(period: str) -> str:
    """Render ``YYYY-MM`` as a readable month, leaving other shapes intact."""
    try:
        year, month = period.split("-", 1)
        index = int(month)
    except (ValueError, AttributeError):
        return period
    if year.isdigit() and 1 <= index <= 12:
        return f"{_MONTHS[index - 1]} {year}"
    return period


def _role(fact: VerifiedFact) -> str:
    """Return the identity role token of a verified fact."""
    return fact.metric_identity.rsplit(":", 1)[-1]


def _decimal(fact: VerifiedFact) -> Decimal | None:
    """Return the exact verified value, or ``None``."""
    try:
        return Decimal(fact.value)
    except decimal.InvalidOperation:
        return None


def build_financial_commentary(facts: Sequence[VerifiedFact]) -> tuple[str, ...]:
    """Return deterministic commentary for the verified facts, in claim order.

    Only statements justified by a verified fact are produced.  When a
    statement needs a second fact (for example the loss-making level behind a
    favourable variance), it is emitted only if that fact was also verified.
    """
    levels: dict[tuple[str, str], Decimal] = {}
    margins: dict[tuple[str, str], Decimal] = {}
    period_actuals: dict[str, list[VerifiedFact]] = {}
    for fact in facts:
        payload = _decimal(fact)
        if payload is None:
            continue
        parts = fact.metric_identity.split(":")
        if len(parts) >= 6 and parts[0] == "aggregate" and parts[1] == "pnl":
            metric, token = parts[3], parts[4]
            if _role(fact) == "actual":
                levels[(metric, token)] = payload
        elif len(parts) >= 6 and parts[0] == "aggregate" and parts[1] == "margin":
            kind, token = parts[3], parts[4]
            if _role(fact) == "actual":
                margins[(kind, token)] = payload
        elif (
            len(parts) >= 4
            and parts[0] == "pnl"
            and parts[1] in {"leaf", "total"}
            and _role(fact) == "actual"
        ):
            period_actuals.setdefault(parts[2], []).append(fact)

    statements: list[str] = []
    for fact in facts:
        statement = _statement(fact, levels, margins)
        if statement and statement not in statements:
            statements.append(statement)
    for account, facts_for_account in period_actuals.items():
        statement = _period_statement(account, facts_for_account)
        if statement and statement not in statements:
            statements.append(statement)
    statements.extend(_contribution_statements(facts))
    if any(fact.metric_identity.startswith("contribution:") for fact in facts):
        statements.append(
            "Contribution amounts are arithmetic account variances; they are not "
            "proven causes of the result."
        )
    if any(fact.metric_identity.startswith("decomposition:") for fact in facts):
        statements.append(
            "Rate, volume and unexplained amounts are an arithmetic decomposition; "
            "they are not a proven cause of the result."
        )
    return tuple(statements)


def _statement(
    fact: VerifiedFact,
    levels: dict[tuple[str, str], Decimal],
    margins: dict[tuple[str, str], Decimal],
) -> str | None:
    """Return one deterministic statement for a verified fact, or ``None``."""
    identity = fact.metric_identity
    parts = identity.split(":")
    role = _role(fact)
    value = _decimal(fact)
    if value is None:
        return None
    if len(parts) >= 6 and parts[0] == "aggregate" and parts[1] == "pnl":
        metric, token = parts[3], parts[4]
        label = _PNL_LABELS.get(metric) or metric.replace("_", " ")
        when = period_label(token)
        if metric in _PROFIT_METRICS and role == "actual":
            if value < 0:
                return (
                    f"{label} for {when} was a loss of {format_money(abs(value), fact.currency)}."
                )
            if value == 0:
                return f"{label} for {when} was break-even."
            return f"{label} for {when} was a profit of {format_money(value, fact.currency)}."
        if metric in _PROFIT_METRICS and role == "variance":
            level = levels.get((metric, token))
            direction = fact.direction
            if level is not None and level < 0 and direction == "favourable":
                return (
                    f"Against budget, {label.lower()} improved by "
                    f"{format_money(value, fact.currency)} but the result remained a loss."
                )
            if level is not None and level >= 0 and direction == "unfavourable":
                return (
                    f"Against budget, {label.lower()} deteriorated by "
                    f"{format_money(abs(value), fact.currency)} although the result "
                    "remained positive."
                )
            if level is None and direction in {"favourable", "unfavourable"}:
                return (
                    f"The {label.lower()} variance was {format_money(abs(value), fact.currency)} "
                    f"{direction}; a {direction} variance on this line does not by "
                    "itself establish whether the result was a profit or a loss."
                )
        if metric in {"cogs", "opex"} and role == "variance" and fact.direction == "unfavourable":
            return (
                f"{label} were {format_money(abs(value), fact.currency)} above budget "
                "(unfavourable)."
            )
        return None
    if len(parts) >= 6 and parts[0] == "aggregate" and parts[1] == "margin":
        kind, token = parts[3], parts[4]
        label = _MARGIN_LABELS.get(kind) or kind.replace("_", " ")
        when = period_label(token)
        if role == "actual":
            if value < 0:
                return f"{label} for {when} was negative at {format_ratio_percent(value)}."
            return None
        if role == "difference":
            level = margins.get((kind, token))
            movement = "improved by" if fact.direction == "favourable" else "moved by"
            if fact.direction == "unfavourable":
                movement = "declined by"
            text = f"{label} {movement} {format_percentage_points(abs(value))} against budget."
            if level is not None and level < 0:
                text += f" {label} remained negative at {format_ratio_percent(level)}."
            return text
        return None
    if parts[0] == "contribution" and role == "impact":
        return None
    if parts[0] == "decomposition" and len(parts) >= 4:
        component = parts[3]
        label = fact.account_name or _humanise(parts[1])
        direction = f" ({fact.direction})" if fact.direction not in {"n_a", ""} else ""
        return (
            f"The {component} effect on {label} was "
            f"{format_money(value, fact.currency)}{direction}."
        )
    return None


def _contribution_statements(facts: Sequence[VerifiedFact]) -> list[str]:
    """Describe only the uniquely largest favourable/adverse contribution.

    Selection is deterministic (value, then account label).  A tie suppresses
    the superlative entirely: the commentary never claims a unique ranking it
    cannot support from the verified facts it was given.
    """
    entries: list[tuple[str, Decimal, VerifiedFact]] = []
    for fact in facts:
        payload = _decimal(fact)
        if payload is None or not fact.metric_identity.startswith("contribution:"):
            continue
        if _role(fact) != "impact":
            continue
        entries.append((fact.account_name or _humanise(fact.metric_identity), payload, fact))
    statements: list[str] = []
    positives = [entry for entry in entries if entry[1] > 0]
    adverses = [entry for entry in entries if entry[1] < 0]
    for group, label in ((positives, "favourable"), (adverses, "adverse")):
        if not group:
            continue
        target = (
            max(group, key=lambda entry: entry[1])
            if label == "favourable"
            else min(group, key=lambda entry: entry[1])
        )
        magnitude = target[1] if label == "favourable" else abs(target[1])
        tied = [entry for entry in group if abs(entry[1]) == magnitude]
        if len(tied) > 1:
            continue
        if label == "favourable":
            verb = "had the largest verified favourable signed contribution of"
        else:
            verb = "had the largest verified adverse signed contribution of"
        statements.append(f"{target[0]} {verb} {format_money(magnitude, target[2].currency)}.")
    return statements


def _period_statement(account: str, facts: Sequence[VerifiedFact]) -> str | None:
    """Return a two-period observation from verified actual facts only."""
    usable = [fact for fact in facts if _decimal(fact) is not None]
    if len(usable) < 2:
        return None
    first, second = sorted(usable, key=lambda fact: fact.period)[:2]
    first_value = _decimal(first)
    second_value = _decimal(second)
    if first_value is None or second_value is None:
        return None
    label = second.account_name or first.account_name or account
    if first_value == second_value:
        return (
            f"{label} was unchanged at {format_money(second_value, second.currency)} "
            f"in {period_label(second.period)} and {period_label(first.period)}."
        )
    return (
        f"{label} was {format_money(second_value, second.currency)} in "
        f"{period_label(second.period)}, compared with "
        f"{format_money(first_value, first.currency)} in {period_label(first.period)}."
    )


def _humanise(token: str) -> str:
    """Render an identifier as readable words without inventing meaning."""
    cleaned = token.replace(":", " ").replace("_", " ").replace("-", " ").strip()
    return " ".join(cleaned.split())
