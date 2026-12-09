"""Unit tests of explicit reporting windows (B14 identity foundation)."""

from __future__ import annotations

import pytest

from finagentos.domain.periods import FiscalCalendar
from finagentos.domain.windows import (
    ReportWindow,
    WindowType,
    is_window_token,
    parse_window_token,
    validate_period_token,
    window_for,
)


def test_monthly_and_window_tokens_are_distinguished() -> None:
    month = window_for("2026-11", WindowType.MONTH)
    ytd = window_for("2026-11", WindowType.YTD)
    assert month.token == "2026-11"
    assert ytd.token == "2026-01..2026-11"
    assert month != ytd
    assert parse_window_token("2026-11") == parse_window_token("2026-11..2026-11")


def test_ytd_and_qtd_follow_the_fiscal_calendar() -> None:
    calendar = FiscalCalendar(4)
    ytd = window_for("2026-11", WindowType.YTD, calendar=calendar)
    qtd = window_for("2026-11", WindowType.QTD, calendar=calendar)
    assert ytd.token == "2026-04..2026-11"
    assert qtd.token == "2026-10..2026-11"


def test_rolling_windows_are_exactly_sized() -> None:
    rolling = window_for("2026-11", WindowType.ROLLING_12)
    assert len(rolling.periods) == 12
    assert rolling.token == "2025-12..2026-11"


def test_window_validation_refuses_non_contiguous_and_reversed() -> None:
    with pytest.raises(ValueError):
        ReportWindow(WindowType.YTD, ("2026-01", "2026-03"))
    with pytest.raises(ValueError):
        validate_period_token("2026-11..2026-01")
    with pytest.raises(ValueError):
        validate_period_token("2026-13")
    with pytest.raises(ValueError):
        validate_period_token("2026-11..2027-13")


def test_is_window_token_is_syntactic_only() -> None:
    assert is_window_token("2026-01..2026-11")
    assert is_window_token("2026-02")
    assert not is_window_token("2026-03..2026-01")
    assert not is_window_token("ytd:2026-01..2026-11")
    assert not is_window_token(202601)
