"""Explicit reporting windows for multi-period financial identities.

A monthly model cell is identified by a ``YYYY-MM`` period.  A B14 aggregate
is identified by the *window* it was summed over.  The two must never share
an identity: a monthly operating result is not a year-to-date operating
result, even when the fiscal year happens to start in November.

This module is the single place that knows the wire form of a window:

* ``YYYY-MM``            one month (a window of one period),
* ``YYYY-MM..YYYY-MM``   a contiguous, ascending window of one to 120 months.

The token is deterministic and carries no clock, no locale and no derived
label.  The window *type* (``ytd``, ``qtd``, ``rolling_3`` ...) is how the
caller derived the bounds; it is recorded alongside the token so two
differently-derived windows can be told apart, but the bounds themselves are
what bind the value.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from finagentos.domain.periods import FiscalCalendar, Period

__all__ = [
    "MAX_WINDOW_MONTHS",
    "ReportWindow",
    "WindowType",
    "is_window_token",
    "parse_window_token",
    "validate_period_token",
    "window_for",
]

#: A window may span at most ten years; anything longer is an input error.
MAX_WINDOW_MONTHS: Final[int] = 120

_PERIOD_RE: Final[re.Pattern[str]] = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")
_WINDOW_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<start>\d{4}-(?:0[1-9]|1[0-2]))\.\.(?P<end>\d{4}-(?:0[1-9]|1[0-2]))$"
)


class WindowType(StrEnum):
    """How a caller derived the bounds of a reporting window."""

    MONTH = "month"
    YTD = "ytd"
    QTD = "qtd"
    ROLLING_3 = "rolling_3"
    ROLLING_6 = "rolling_6"
    ROLLING_12 = "rolling_12"

    def __str__(self) -> str:
        """Return the wire value of the window type."""
        return self.value

    @classmethod
    def from_wire(cls, value: object) -> WindowType:
        """Parse a documented window type.

        Raises:
            ValueError: the token is not a documented window type.
        """
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"window type must be a string, got {type(value).__name__}")
        try:
            return cls(value)
        except ValueError as error:
            raise ValueError(f"unknown window type {value!r}") from error


def _parse_period(key: str) -> Period:
    """Return a validated :class:`Period`."""
    if not isinstance(key, str) or not _PERIOD_RE.match(key):
        raise ValueError(f"period {key!r} is not a YYYY-MM key")
    return Period.from_key(key)


def is_window_token(token: object) -> bool:
    """Return whether ``token`` is a syntactically valid window token."""
    if not isinstance(token, str):
        return False
    if _PERIOD_RE.match(token):
        return True
    match = _WINDOW_RE.match(token)
    if match is None:
        return False
    try:
        _validate_bounds(match.group("start"), match.group("end"))
    except ValueError:
        return False
    return True


def _validate_bounds(start: str, end: str) -> tuple[Period, Period]:
    """Validate an ascending, contiguous bound pair and return the periods."""
    first = _parse_period(start)
    last = _parse_period(end)
    if last < first:
        raise ValueError(f"window end {end!r} precedes start {start!r}")
    months = first.months_until(last) + 1
    if months > MAX_WINDOW_MONTHS:
        raise ValueError(f"a window may span at most {MAX_WINDOW_MONTHS} months, got {months}")
    return first, last


def parse_window_token(token: str) -> tuple[Period, ...]:
    """Return the contiguous periods of a monthly or window token.

    Raises:
        ValueError: the token is malformed, reversed, non-contiguous or too
            long.
    """
    if not isinstance(token, str):
        raise ValueError(f"period token must be a string, got {type(token).__name__}")
    single = _PERIOD_RE.match(token)
    if single is not None:
        return (Period.from_key(token),)
    match = _WINDOW_RE.match(token)
    if match is None:
        raise ValueError(
            f"period token {token!r} is neither a YYYY-MM key nor a YYYY-MM..YYYY-MM window"
        )
    first, last = _validate_bounds(match.group("start"), match.group("end"))
    months = first.months_until(last)
    return tuple(first.shift(index) for index in range(months + 1))


def validate_period_token(token: object, what: str = "period") -> str:
    """Validate a monthly key or a window token and return it unchanged.

    Raises:
        ValueError: the token is not a valid period or window.
    """
    if not isinstance(token, str) or not token:
        raise ValueError(f"{what} must be a non-empty period token")
    try:
        parse_window_token(token)
    except ValueError as error:
        raise ValueError(f"{what} is not a valid period or window: {token!r}") from error
    return token


@dataclass(frozen=True, slots=True)
class ReportWindow:
    """An explicit reporting window and how it was derived."""

    kind: WindowType
    periods: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate the type and the contiguous ascending bounds."""
        if not isinstance(self.kind, WindowType):
            raise ValueError("window kind must be a WindowType")
        if not isinstance(self.periods, tuple) or not self.periods:
            raise ValueError("a reporting window needs at least one period")
        if len(self.periods) > MAX_WINDOW_MONTHS:
            raise ValueError(
                f"a window may span at most {MAX_WINDOW_MONTHS} months, got {len(self.periods)}"
            )
        parsed = tuple(_parse_period(key) for key in self.periods)
        for previous, current in itertools.pairwise(parsed):
            if current != previous.next_month:
                raise ValueError(
                    "window periods must be contiguous and ascending: "
                    f"{previous.key!r} is followed by {current.key!r}"
                )

    @property
    def start(self) -> str:
        """Return the first period key."""
        return self.periods[0]

    @property
    def end(self) -> str:
        """Return the last period key."""
        return self.periods[-1]

    @property
    def token(self) -> str:
        """Return the canonical window token (``YYYY-MM..YYYY-MM`` or a month)."""
        return self.start if len(self.periods) == 1 else f"{self.start}..{self.end}"

    @property
    def is_single_month(self) -> bool:
        """Return whether the window covers exactly one month."""
        return len(self.periods) == 1


def window_for(
    period: str,
    kind: WindowType | str,
    *,
    calendar: FiscalCalendar | None = None,
) -> ReportWindow:
    """Return the reporting window of ``kind`` ending at ``period``.

    Args:
        period: the last period of the window, ``YYYY-MM``.
        kind: the documented window type.
        calendar: the fiscal calendar used by ``ytd`` and ``qtd``.

    Raises:
        ValueError: the period or the window type is invalid.
    """
    kind = WindowType.from_wire(kind)
    current = _parse_period(period)
    if kind is WindowType.MONTH:
        return ReportWindow(kind, (current.key,))
    if kind in (WindowType.YTD, WindowType.QTD):
        fiscal = calendar or FiscalCalendar(1)
        fiscal_start = fiscal.fiscal_year_start(current)
        if kind is WindowType.YTD:
            first = fiscal_start
        else:
            offset = fiscal_start.months_until(current)
            first = fiscal_start.shift((offset // 3) * 3)
        months = first.months_until(current)
        return ReportWindow(kind, tuple(first.shift(index).key for index in range(months + 1)))
    months = {
        WindowType.ROLLING_3: 3,
        WindowType.ROLLING_6: 6,
        WindowType.ROLLING_12: 12,
    }[kind]
    return ReportWindow(
        kind,
        tuple(current.shift(-offset).key for offset in range(months - 1, -1, -1)),
    )
