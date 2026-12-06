"""Period and fiscal-calendar tests (PRD §7.2, §7.3).

Expected values are derived by hand from the calendar: December 2026 is
followed by January 2027, February 2026 has 28 days and a fiscal year
starting in July 2026 ends in June 2027 and is labelled FY2027.
"""

from __future__ import annotations

import datetime

import pytest

from finagentos.domain.errors import InvalidPeriodError, UnsupportedCalendarError
from finagentos.domain.periods import FiscalCalendar, Period


def test_period_key_round_trips() -> None:
    """A parsed period renders back to the same key."""
    period = Period.from_key("2026-12")
    assert period.key == "2026-12"
    assert period.year == 2026
    assert period.month == 12


def test_period_key_is_strict() -> None:
    """Only YYYY-MM keys are accepted."""
    for bad in ["2026-1", "2026-13", "26-01", "2026/01", "2026-01-01", "", "2026-00"]:
        with pytest.raises(InvalidPeriodError):
            Period.from_key(bad)


def test_period_month_out_of_range_is_refused() -> None:
    """Month 13 is not a period."""
    with pytest.raises(InvalidPeriodError):
        Period(2026, 13)
    with pytest.raises(InvalidPeriodError):
        Period(2026, 0)


def test_period_boundaries_are_calendar_correct() -> None:
    """A period knows its first day, last day and length."""
    february = Period(2026, 2)
    assert february.start_date == datetime.date(2026, 2, 1)
    assert february.end_date == datetime.date(2026, 2, 28)
    assert february.days_in_month == 28
    leap = Period(2028, 2)
    assert leap.days_in_month == 29


def test_month_transition_across_the_year_boundary() -> None:
    """December rolls into January of the next year."""
    assert Period(2026, 12).next_month == Period(2027, 1)
    assert Period(2027, 1).previous_month == Period(2026, 12)


def test_month_transition_within_a_year() -> None:
    """January rolls into February."""
    assert Period(2026, 1).next_month == Period(2026, 2)


def test_shift_is_calendar_correct_not_a_30_day_timedelta() -> None:
    """Shifting 12 months advances exactly one year."""
    assert Period(2026, 1).shift(12) == Period(2027, 1)
    assert Period(2026, 6).shift(-6) == Period(2025, 12)
    assert Period(2026, 5).shift(1) == Period(2026, 6)


def test_shift_by_twenty_one_months() -> None:
    """A 21-month shift lands on the right month."""
    assert Period(2026, 3).shift(21) == Period(2027, 12)


def test_periods_sort_chronologically() -> None:
    """Period keys sort in chronological order."""
    periods = sorted([Period(2027, 1), Period(2026, 12), Period(2026, 2)])
    assert [p.key for p in periods] == ["2026-02", "2026-12", "2027-01"]


def test_months_until_measures_the_distance() -> None:
    """The distance between two periods is counted in months."""
    assert Period(2026, 1).months_until(Period(2026, 12)) == 11
    assert Period(2026, 12).months_until(Period(2027, 1)) == 1
    assert Period(2026, 5).months_until(Period(2026, 5)) == 0


def test_quarter_assignment() -> None:
    """Months map to the four calendar quarters."""
    assert Period(2026, 1).quarter == 1
    assert Period(2026, 3).quarter == 1
    assert Period(2026, 4).quarter == 2
    assert Period(2026, 7).quarter == 3
    assert Period(2026, 10).quarter == 4


def test_calendar_year_fiscal_calendar_labels_the_own_year() -> None:
    """A January-start fiscal year labels each period with its own year."""
    calendar = FiscalCalendar(start_month=1)
    assert calendar.fiscal_year_label(Period(2026, 5)) == "FY2026"
    assert calendar.fiscal_year_start(Period(2026, 5)) == Period(2026, 1)
    assert calendar.fiscal_year_end(Period(2026, 5)) == Period(2026, 12)


def test_july_fiscal_calendar_labels_the_ending_year() -> None:
    """A July-start fiscal year runs July to June and is labelled by its end."""
    calendar = FiscalCalendar(start_month=7)
    assert calendar.fiscal_year_start(Period(2026, 9)) == Period(2026, 7)
    assert calendar.fiscal_year_end(Period(2026, 9)) == Period(2027, 6)
    assert calendar.fiscal_year_label(Period(2026, 9)) == "FY2027"


def test_july_fiscal_calendar_rolls_back_before_the_start_month() -> None:
    """A period before the start month belongs to the previous fiscal year."""
    calendar = FiscalCalendar(start_month=7)
    assert calendar.fiscal_year_start(Period(2026, 3)) == Period(2025, 7)
    assert calendar.fiscal_year_label(Period(2026, 3)) == "FY2026"


def test_fiscal_year_end_detection() -> None:
    """The last month of a fiscal year is recognised."""
    calendar = FiscalCalendar(start_month=4)
    assert calendar.is_fiscal_year_end(Period(2026, 3))
    assert not calendar.is_fiscal_year_end(Period(2026, 4))


def test_non_calendar_fiscal_year_start_is_refused() -> None:
    """A fiscal year always spans twelve calendar months (PRD §7.2, U-7)."""
    with pytest.raises(UnsupportedCalendarError):
        FiscalCalendar(start_month=0)
    with pytest.raises(UnsupportedCalendarError):
        FiscalCalendar(start_month=13)
