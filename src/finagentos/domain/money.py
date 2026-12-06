"""The ``Money`` value type: exact decimal arithmetic with a currency.

A ``Money`` is an immutable pair of an exact :class:`decimal.Decimal` amount
and a :class:`~finagentos.domain.currency.Currency`.  It exists so that no
downstream component can add euros to dollars by accident and so that no
binary float can enter a money path (PRD §7.1, FR-2).

Design rules enforced here:

* **Exactness.** Arithmetic runs under the explicit
  :data:`~finagentos.domain.context.MONEY_CONTEXT`, which traps ``Inexact``.
  An operation that would silently discard digits raises
  :class:`~finagentos.domain.errors.PrecisionError` instead of rounding.
* **No silent currency mixing.** Adding or comparing two amounts in different
  currencies raises :class:`~finagentos.domain.errors.CurrencyMismatchError`.
  There is no implicit conversion and no FX rate in this layer.
* **No binary floats.** A ``float`` amount is rejected on construction; only
  ``Decimal`` (or an exact ``int``) is accepted.
* **NaN and infinity are rejected** on construction.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass

from finagentos.domain.context import MONEY_CONTEXT
from finagentos.domain.currency import Currency
from finagentos.domain.errors import (
    CurrencyMismatchError,
    InvalidAmountError,
    PrecisionError,
)
from finagentos.domain.rounding import normalise_negative_zero, round_to_exponent

__all__ = ["Money"]


def _coerce_amount(value: object) -> decimal.Decimal:
    """Return the value as an exact decimal, refusing invalid inputs.

    Binary floating point, ``bool``, non-numeric objects, ``NaN`` and
    infinity are all rejected (PRD §7.1).
    """
    if isinstance(value, (bool, float)):
        raise InvalidAmountError(
            "money amounts must be Decimal or int; binary floating point is not allowed"
        )
    if isinstance(value, int):
        return decimal.Decimal(value)
    if not isinstance(value, decimal.Decimal):
        raise InvalidAmountError(f"money amount must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise InvalidAmountError(f"money amount must be finite, got {value!r}")
    return value


@dataclass(frozen=True, slots=True)
class Money:
    """An immutable monetary amount in a single currency."""

    amount: decimal.Decimal
    currency: Currency

    def __post_init__(self) -> None:
        """Validate the amount and normalise negative zero."""
        amount = _coerce_amount(self.amount)
        if amount.is_zero() and amount.is_signed():
            amount = normalise_negative_zero(amount)
        object.__setattr__(self, "amount", amount)
        if not isinstance(self.currency, Currency):
            raise InvalidAmountError("money currency must be a Currency instance")

    # -- construction ----------------------------------------------------

    @classmethod
    def of(cls, amount: decimal.Decimal | int, currency: Currency) -> Money:
        """Build a money value from an exact decimal or integer amount."""
        return cls(decimal.Decimal(amount) if isinstance(amount, int) else amount, currency)

    @classmethod
    def zero(cls, currency: Currency) -> Money:
        """Return the zero amount in ``currency``."""
        return cls(decimal.Decimal(0), currency)

    @classmethod
    def from_minor_units(cls, minor_units: int, currency: Currency) -> Money:
        """Build a money value from an integer count of minor units.

        This is the exact inverse of :meth:`to_minor_units` for any integer
        that fits the currency's minor unit.
        """
        if isinstance(minor_units, bool) or not isinstance(minor_units, int):
            raise InvalidAmountError("minor units must be an integer")
        with decimal.localcontext(MONEY_CONTEXT):
            amount = decimal.Decimal(minor_units).scaleb(-currency.exponent)
        return cls(amount, currency)

    # -- conversion ------------------------------------------------------

    def to_minor_units(self) -> int:
        """Return the amount as an exact integer count of minor units.

        Raises:
            PrecisionError: the amount carries more precision than the
                currency's minor unit, so the conversion would lose digits.
        """
        with decimal.localcontext(MONEY_CONTEXT):
            scaled = self.amount.scaleb(self.currency.exponent)
        if scaled != scaled.to_integral_value():
            raise PrecisionError(
                f"{self.amount} has more precision than the {self.currency.code} minor unit"
            )
        return int(scaled)

    def rounded_to_minor_unit(self) -> Money:
        """Return the amount rounded half-up to the currency's minor unit.

        This is a *presentation* boundary operation (PRD §7.4); it must not be
        used mid-computation.
        """
        return Money(round_to_exponent(self.amount, self.currency.exponent), self.currency)

    def has_minor_unit_precision(self) -> bool:
        """Return whether the amount is exactly representable in minor units."""
        with decimal.localcontext(MONEY_CONTEXT):
            scaled = self.amount.scaleb(self.currency.exponent)
        return scaled == scaled.to_integral_value()

    # -- arithmetic ------------------------------------------------------

    def _require_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(
                f"cannot combine {self.currency.code} with {other.currency.code}; "
                "the MVP supports one currency per workspace and has no FX revaluation"
            )

    def _exact(
        self, operation: str, left: decimal.Decimal, right: decimal.Decimal
    ) -> decimal.Decimal:
        try:
            with decimal.localcontext(MONEY_CONTEXT):
                return left + right
        except decimal.Inexact as exc:
            raise PrecisionError(
                f"{operation} would exceed the {MONEY_CONTEXT.prec}-digit working precision"
            ) from exc

    def __add__(self, other: Money) -> Money:
        """Add two amounts in the same currency."""
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(self._exact("addition", self.amount, other.amount), self.currency)

    def __sub__(self, other: Money) -> Money:
        """Subtract two amounts in the same currency."""
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(self._exact("subtraction", self.amount, -other.amount), self.currency)

    def __neg__(self) -> Money:
        """Return the negated amount."""
        return Money(-self.amount, self.currency)

    def __abs__(self) -> Money:
        """Return the absolute amount."""
        return Money(abs(self.amount), self.currency)

    def __mul__(self, factor: decimal.Decimal | int) -> Money:
        """Scale the amount by an exact factor.

        The factor must produce an exact result: a scaling that would discard
        digits raises :class:`PrecisionError`.
        """
        if isinstance(factor, bool) or not isinstance(factor, (decimal.Decimal, int)):
            return NotImplemented
        if isinstance(factor, int):
            factor = decimal.Decimal(factor)
        try:
            with decimal.localcontext(MONEY_CONTEXT):
                product = self.amount * factor
        except decimal.Inexact as exc:
            raise PrecisionError("scaling would exceed the working precision") from exc
        return Money(product, self.currency)

    def __rmul__(self, factor: decimal.Decimal | int) -> Money:
        """Scale the amount by an exact factor."""
        return self.__mul__(factor)

    # -- comparison ------------------------------------------------------

    def _comparable(self, other: Money) -> decimal.Decimal:
        if not isinstance(other, Money):
            raise TypeError("can only compare Money with Money")
        self._require_same_currency(other)
        return other.amount

    def __eq__(self, other: object) -> bool:
        """Return whether two amounts are equal in the same currency."""
        if not isinstance(other, Money):
            return NotImplemented
        if self.currency != other.currency:
            return False
        return self.amount == other.amount

    def __ne__(self, other: object) -> bool:
        """Return whether two amounts differ in value or currency."""
        if not isinstance(other, Money):
            return NotImplemented
        return not self.__eq__(other)

    def __lt__(self, other: Money) -> bool:
        """Return whether the amount is below another amount of the same currency."""
        return self.amount < self._comparable(other)

    def __le__(self, other: Money) -> bool:
        """Return whether the amount is at or below another of the same currency."""
        return self.amount <= self._comparable(other)

    def __gt__(self, other: Money) -> bool:
        """Return whether the amount is above another amount of the same currency."""
        return self.amount > self._comparable(other)

    def __ge__(self, other: Money) -> bool:
        """Return whether the amount is at or above another of the same currency."""
        return self.amount >= self._comparable(other)

    def __hash__(self) -> int:
        """Return a hash consistent with equality."""
        return hash((self.amount, self.currency))

    # -- predicates ------------------------------------------------------

    def is_zero(self) -> bool:
        """Return whether the amount is zero (either sign)."""
        return self.amount.is_zero()

    def is_negative(self) -> bool:
        """Return whether the amount is strictly below zero."""
        return self.amount < 0

    def is_positive(self) -> bool:
        """Return whether the amount is strictly above zero."""
        return self.amount > 0

    def __str__(self) -> str:
        """Return a stable, locale-independent string form."""
        return f"{self.amount} {self.currency.code}"
