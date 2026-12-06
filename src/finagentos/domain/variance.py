"""Variance sign conventions and favourability classification.

The single rule (PRD §7.3, ARCHITECTURE.md §7):

| Metric type                                  | variance > 0        | variance < 0        |
|----------------------------------------------|---------------------|---------------------|
| Revenue / gross profit / operating result    | Favourable          | Unfavourable        |
| Cost / COGS / opex                           | Unfavourable        | Favourable          |

Variance is always ``actual - budget`` on the natural sign of the metric, and
favourability is derived from the metric type, never from the raw sign.  A
variance of exactly zero is ``Neutral`` and is excluded from
favourable/unfavourable rankings.

Operating result is a **profit-type** metric: a positive operating-result
variance is Favourable (PRD §7.3, AC-3.6, contradiction X-1).

This module is the only place in the codebase where a variance is turned into
a favourability label.
"""

from __future__ import annotations

import decimal
from enum import StrEnum

from finagentos.domain.accounts import SignRule

__all__ = [
    "Favourability",
    "classify_variance",
    "variance_amount",
]


class Favourability(StrEnum):
    """The favourability label of a variance."""

    FAVOURABLE = "favourable"
    UNFAVOURABLE = "unfavourable"
    NEUTRAL = "neutral"

    def __str__(self) -> str:
        """Return the wire value of the label."""
        return self.value


def variance_amount(actual: decimal.Decimal, budget: decimal.Decimal) -> decimal.Decimal:
    """Return the signed variance of two amounts of the same metric.

    Variance is always ``actual - budget`` on the natural sign of the metric
    (PRD §7.3).  The function is deliberately arithmetic only: it applies no
    favourability rule and no rounding.

    Raises:
        ValueError: either amount is not finite.
    """
    if not actual.is_finite() or not budget.is_finite():
        raise ValueError("variance operands must be finite")
    return actual - budget


def classify_variance(variance: decimal.Decimal, sign_rule: SignRule) -> Favourability:
    """Classify a signed variance as favourable, unfavourable or neutral.

    Args:
        variance: the signed variance (``actual - budget``).
        sign_rule: the sign rule of the metric the variance belongs to.

    Returns:
        :class:`Favourability`: positive profit-type variance is Favourable,
        positive cost-type variance is Unfavourable, and an exactly zero
        variance is Neutral.

    Raises:
        ValueError: the variance is not finite.
        ValueError: the sign rule is not a :class:`SignRule`.
    """
    if not variance.is_finite():
        raise ValueError("variance must be finite")
    if not isinstance(sign_rule, SignRule):
        raise ValueError("sign_rule must be a SignRule")

    if variance == 0:
        return Favourability.NEUTRAL
    if sign_rule is SignRule.PROFIT_TYPE:
        return Favourability.FAVOURABLE if variance > 0 else Favourability.UNFAVOURABLE
    return Favourability.UNFAVOURABLE if variance > 0 else Favourability.FAVOURABLE
