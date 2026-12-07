"""Exact monetary input parsing for the CLI (not an arithmetic engine)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from finagentos.app.errors import UsageError
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money

__all__ = ["parse_money"]


def parse_money(text: str, currency: Currency) -> Money:
    """Parse a decimal string into an exact ``Money`` value.

    Raises:
        UsageError: the text is not a finite decimal.
    """
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError) as error:
        raise UsageError(f"invalid monetary value {text!r}") from error
    if not amount.is_finite():
        raise UsageError(f"monetary value {text!r} must be finite")
    if amount.is_signed() and amount.is_zero():
        amount = abs(amount)
    return Money.of(amount, currency)
