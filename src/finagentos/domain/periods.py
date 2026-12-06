"""Monthly financial periods and fiscal-year labelling.

The model is **monthly on standard calendar months** (PRD §7.2, FR-3, U-7).
A period key is ``YYYY-MM``: a stable identifier that sorts lexicographically
and in chronological order at the same time.  4-4-5 retail labelling is out of
scope and is refused rather than approximated.

A fiscal calendar is defined by its start month (1-12) and always spans
twelve months (PRD §7.2).  The fiscal-year *label* is the calendar year in
which the fiscal year **ends**, which is the convention used by management
reporting: a fiscal year starting in July 2026 and ending in June 2027 is
labelled ``FY2027``.  The label is a string on the period row of the
workspace database (ARCHITECTURE.md §6), so it is produced here as text and
kept separate from the arithmetic.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from typing import Final

from finagentos.domain.errors import InvalidPeriodError, UnsupportedCalendarError

__all__ = [
    "PERIOD_KEY_PATTERN",
    "FiscalCalendar",
    "Period",
]

#: Strict pattern for a period key: four-digit year, dash, two-digit month.
PERIOD_KEY_PATTERN: Final[re.Pattern[str]] = re.compile(r"^(?P<year>[0-9]{4})-(?P<month>[0-9]{2})$")

_MIN_YEAR: Final[int] = 1
_MAX_YEAR: Final[int] = 9999


@dataclass(frozen=True, slots=True, order=True)
class Period:
    """An immutable calendar month, identified by ``YYYY-MM``."""

    year: int
    month: int

    def __post_init__(self) -> None:
        """Validate the year and month ranges."""
        if isinstance(self.year, bool) or not isinstance(self.year, int):
            raise InvalidPeriodError(f"period year must be an integer, got {self.year!r}")
        if isinstance(self.month, bool) or not isinstance(self.month, int):
            raise InvalidPeriodError(f"period month must be an integer, got {self.month!r}")
        if not _MIN_YEAR <= self.year <= _MAX_YEAR:
            raise InvalidPeriodError(f"period year out of range: {self.year}")
        if not 1 <= self.month <= 12:
            raise InvalidPeriodError(f"period month out of range: {self.month}")

    # -- construction ----------------------------------------------------

    @classmethod
    def from_key(cls, key: str) -> Period:
        """Parse a ``YYYY-MM`` key.

        Raises:
            InvalidPeriodError: the key is not a strict ``YYYY-MM`` string or
                names a month outside 1-12.
        """
        if not isinstance(key, str):
            raise InvalidPeriodError(f"period key must be a string, got {type(key).__name__}")
        match = PERIOD_KEY_PATTERN.match(key)
        if match is None:
            raise InvalidPeriodError(f"period key must match YYYY-MM, got {key!r}")
        year = int(match.group("year"))
        month = int(match.group("month"))
        if not 1 <= month <= 12:
            raise InvalidPeriodError(f"period key names month {month:02d}: {key!r}")
        return cls(year, month)

    @classmethod
    def from_date(cls, value: date) -> Period:
        """Return the calendar month containing the given date."""
        return cls(value.year, value.month)

    # -- representation --------------------------------------------------

    @property
    def key(self) -> str:
        """Return the ``YYYY-MM`` identifier of the period."""
        return f"{self.year:04d}-{self.month:02d}"

    @property
    def start_date(self) -> date:
        """Return the first day of the month."""
        return date(self.year, self.month, 1)

    @property
    def end_date(self) -> date:
        """Return the last day of the month."""
        return date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])

    @property
    def days_in_month(self) -> int:
        """Return the number of days in the month."""
        return calendar.monthrange(self.year, self.month)[1]

    @property
    def quarter(self) -> int:
        """Return the calendar quarter (1-4) the month belongs to."""
        return (self.month - 1) // 3 + 1

    # -- navigation ------------------------------------------------------

    def shift(self, months: int) -> Period:
        """Return the period ``months`` months away, calendar-correct.

        The arithmetic is done on year/month integers, never by adding a
        timedelta of 30 days (PRD §7.2).
        """
        if isinstance(months, bool) or not isinstance(months, int):
            raise InvalidPeriodError(f"month offset must be an integer, got {months!r}")
        total = self.year * 12 + (self.month - 1) + months
        year, month_index = divmod(total, 12)
        if not _MIN_YEAR <= year <= _MAX_YEAR:
            raise InvalidPeriodError(f"period year out of range after shift: {year}")
        return Period(year, month_index + 1)

    @property
    def next_month(self) -> Period:
        """Return the following calendar month."""
        return self.shift(1)

    @property
    def previous_month(self) -> Period:
        """Return the preceding calendar month."""
        return self.shift(-1)

    def months_until(self, other: Period) -> int:
        """Return the number of months from this period to ``other``."""
        if not isinstance(other, Period):
            raise InvalidPeriodError("can only measure the distance between periods")
        return other.year * 12 + other.month - (self.year * 12 + self.month)

    def __str__(self) -> str:
        """Return the ``YYYY-MM`` key."""
        return self.key


@dataclass(frozen=True, slots=True)
class FiscalCalendar:
    """A twelve-month fiscal calendar defined by its start month.

    Args:
        start_month: the calendar month (1-12) in which the fiscal year begins.

    Raises:
        UnsupportedCalendarError: the start month is outside 1-12.  A fiscal
            year always spans twelve calendar months; 4-4-5 and any other
            retail calendar is out of scope (PRD §7.2, U-7).
    """

    start_month: int

    def __post_init__(self) -> None:
        """Validate the fiscal-year start month."""
        if isinstance(self.start_month, bool) or not isinstance(self.start_month, int):
            raise UnsupportedCalendarError(
                f"fiscal year start month must be an integer, got {self.start_month!r}"
            )
        if not 1 <= self.start_month <= 12:
            raise UnsupportedCalendarError(
                f"fiscal year start month must be between 1 and 12, got {self.start_month}"
            )

    # -- fiscal year -----------------------------------------------------

    def fiscal_year_start(self, period: Period) -> Period:
        """Return the first period of the fiscal year containing ``period``."""
        if not isinstance(period, Period):
            raise InvalidPeriodError("fiscal year bounds require a Period")
        if period.month >= self.start_month:
            return Period(period.year, self.start_month)
        if period.year <= _MIN_YEAR:
            raise InvalidPeriodError(
                f"period {period.key} has no fiscal year within the supported range"
            )
        return Period(period.year - 1, self.start_month)

    def fiscal_year_end(self, period: Period) -> Period:
        """Return the last period of the fiscal year containing ``period``."""
        return self.fiscal_year_start(period).shift(11)

    def fiscal_year_label(self, period: Period) -> str:
        """Return the fiscal-year label of the period, e.g. ``FY2027``.

        The label names the calendar year in which the fiscal year *ends*.
        A calendar-year fiscal calendar (start month 1) therefore labels the
        period with its own year.
        """
        end = self.fiscal_year_end(period)
        return f"FY{end.year:04d}"

    def is_fiscal_year_end(self, period: Period) -> bool:
        """Return whether the period is the last month of its fiscal year."""
        return period == self.fiscal_year_end(period)
