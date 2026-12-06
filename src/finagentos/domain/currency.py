"""Currency value type and the minor-unit exponent registry.

A currency is an ISO 4217 alphabetic code plus the number of decimal places
its minor unit carries (``exponent``).  EUR, USD and GBP have exponent 2;
JPY, CLP and ISK have exponent 0; KWD, BHD, OMR, TND, JOD, IQD and LYD have
exponent 3.  The exponent is what makes a minor unit meaningful, so it is
carried by the currency value itself rather than assumed globally.

The registry below lists the currencies a management P&L is likely to meet.
It is deliberately *not* a complete ISO 4217 table: a currency that is absent
can still be used by constructing :class:`Currency` directly with an
explicit exponent, which is what the importer does for an unknown code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from finagentos.domain.errors import InvalidCurrencyError, UnknownCurrencyError

__all__ = [
    "CURRENCY_EXPONENTS",
    "Currency",
    "known_currencies",
]

#: Minor-unit exponent per ISO 4217 alphabetic code.
CURRENCY_EXPONENTS: Final[dict[str, int]] = {
    "AUD": 2,
    "BGN": 2,
    "BHD": 3,
    "BRL": 2,
    "CAD": 2,
    "CHF": 2,
    "CLP": 0,
    "CNY": 2,
    "CZK": 2,
    "DKK": 2,
    "EUR": 2,
    "GBP": 2,
    "HKD": 2,
    "HRK": 2,
    "HUF": 2,
    "IDR": 2,
    "ILS": 2,
    "INR": 2,
    "ISK": 0,
    "JOD": 3,
    "JPY": 0,
    "KRW": 0,
    "KWD": 3,
    "MAD": 2,
    "MXN": 2,
    "MYR": 2,
    "NOK": 2,
    "NZD": 2,
    "OMR": 3,
    "PEN": 2,
    "PHP": 2,
    "PLN": 2,
    "RON": 2,
    "RUB": 2,
    "SAR": 2,
    "SEK": 2,
    "SGD": 2,
    "THB": 2,
    "TRY": 2,
    "TND": 3,
    "UAH": 2,
    "USD": 2,
    "VND": 0,
    "ZAR": 2,
}

#: Highest minor-unit exponent this package accepts.
MAX_EXPONENT: Final[int] = 4

#: Minor-unit factors indexed by exponent: 10 ** exponent.
_MINOR_UNIT_FACTORS: Final[tuple[int, ...]] = (1, 10, 100, 1000, 10000)


@dataclass(frozen=True, slots=True)
class Currency:
    """An immutable currency: an ISO 4217 code and its minor-unit exponent.

    The value is frozen and hashable so it can be used as a dictionary key in
    the kernel's value maps.
    """

    code: str
    exponent: int

    def __post_init__(self) -> None:
        """Validate the code shape and the exponent range."""
        if not isinstance(self.code, str) or len(self.code) != 3 or not self.code.isalpha():
            raise InvalidCurrencyError(f"currency code must be three letters, got {self.code!r}")
        if self.code != self.code.upper():
            raise InvalidCurrencyError(f"currency code must be uppercase, got {self.code!r}")
        if not isinstance(self.exponent, int) or isinstance(self.exponent, bool):
            raise InvalidCurrencyError("currency exponent must be an integer")
        if not 0 <= self.exponent <= MAX_EXPONENT:
            raise InvalidCurrencyError(
                f"currency exponent must be between 0 and {MAX_EXPONENT}, got {self.exponent}"
            )

    @classmethod
    def of(cls, code: str) -> Currency:
        """Return the registry currency for an ISO 4217 code.

        Raises:
            UnknownCurrencyError: the code is absent from the registry.
            InvalidCurrencyError: the code is not a well-formed ISO 4217 code.
        """
        normalised = code.strip().upper() if isinstance(code, str) else code
        if not isinstance(normalised, str) or len(normalised) != 3 or not normalised.isalpha():
            raise InvalidCurrencyError(f"currency code must be three letters, got {code!r}")
        try:
            exponent = CURRENCY_EXPONENTS[normalised]
        except KeyError:
            raise UnknownCurrencyError(
                f"currency {normalised!r} is not in the registry; "
                "construct Currency(code, exponent) with an explicit exponent"
            ) from None
        return cls(normalised, exponent)

    @property
    def minor_unit_factor(self) -> int:
        """Return the number of minor units in one major unit (10 ** exponent)."""
        return _MINOR_UNIT_FACTORS[self.exponent]

    @property
    def is_zero_decimal(self) -> bool:
        """Return whether the currency has no minor unit (exponent 0)."""
        return self.exponent == 0


def known_currencies() -> tuple[Currency, ...]:
    """Return every registry currency, ordered by code for determinism."""
    return tuple(Currency(code, exponent) for code, exponent in sorted(CURRENCY_EXPONENTS.items()))
