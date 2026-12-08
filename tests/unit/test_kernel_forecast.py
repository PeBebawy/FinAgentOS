"""Unit tests of the driver-based forecast baseline (B14, v0.3; FR-21).

Budget driver for 2026-11: q = 100 units, r = 12.00 -> 1,200.00.
Forecast for 2026-12 with quantity factor 1.10 and rate factor 1.05:
    q' = 110, r' = 12.60 -> 1,386.00
    difference = +186.00, percentage = 186 / 1,200 = 0.155 presented 0.1550.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import (
    Dataset,
    DriverAssumption,
    ForecastAssumption,
    ForecastStatus,
    KernelRow,
    build_snapshot,
    driver_forecast,
)
from finagentos.kernel.snapshot import Snapshot

EUR = Currency.of("EUR")
BASE = "2026-11"
TARGET = "2026-12"

ACCOUNTS = (
    Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("COGS-002", "Unassumed cost", AccountType.COGS, ordinal=21),
)
ACTUAL = (KernelRow("REV-001", BASE, "EUR", 110_000, "a-r", "batch-a", "sha-a"),)
BUDGET = (
    KernelRow("REV-001", BASE, "EUR", 120_000, "b-r", "batch-b", "sha-b"),
    KernelRow("COGS-001", BASE, "EUR", 50_000, "b-c", "batch-b", "sha-b"),
)
DRIVERS = (
    DriverAssumption(
        "drv-r", "budget", "REV-001", BASE, Decimal(100), Money(Decimal("12.00"), EUR), "units"
    ),
    DriverAssumption(
        "drv-c", "budget", "COGS-001", BASE, Decimal(50), Money(Decimal("10.00"), EUR), "units"
    ),
)


def snapshot() -> Snapshot:
    """Build the forecast fixture snapshot."""
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", ACTUAL),
            Dataset("budget", "budget", BUDGET),
        ),
        model_version="0.6.0",
        drivers=DRIVERS,
    )


def test_forecast_applies_explicit_factors_exactly() -> None:
    result = driver_forecast(
        snapshot(),
        target_period=TARGET,
        base_period=BASE,
        base_dataset="budget",
        assumptions=(
            ForecastAssumption("REV-001", Decimal("1.10"), Decimal("1.05")),
            ForecastAssumption("COGS-001", Decimal(1), Decimal(1)),
        ),
        scenario_id="forecast-base-1",
        scenario_version="1.0.0",
    )
    assert result.status is ForecastStatus.COMPLETE
    assert result.kind == "forecast"
    assert result.scenario_id == "forecast-base-1"
    assert result.scenario_version == "1.0.0"
    revenue = result.cells[1] if result.cells[0].account_code == "COGS-001" else result.cells[0]
    assert revenue.forecast_quantity == Decimal("110.0")
    assert revenue.forecast_rate == Money(Decimal("12.6000"), EUR)
    assert revenue.forecast_amount == Money(Decimal("1386.0000"), EUR)
    assert revenue.base_amount == Money(Decimal("1200"), EUR)
    assert revenue.difference == Money(Decimal("186.0000"), EUR)
    assert revenue.difference_pct_presented == Decimal("0.1550")
    assert result.total_forecast == Money(Decimal("1886.0000"), EUR)


def test_forecast_never_extends_actuals() -> None:
    with pytest.raises(ValueError, match="never actuals"):
        driver_forecast(
            snapshot(),
            target_period=TARGET,
            base_period=BASE,
            base_dataset="actual",
            assumptions=(ForecastAssumption("REV-001", Decimal(1), Decimal(1)),),
            scenario_id="s",
            scenario_version="1",
        )


def test_missing_driver_makes_the_total_unavailable() -> None:
    result = driver_forecast(
        snapshot(),
        target_period=TARGET,
        base_period=BASE,
        base_dataset="budget",
        assumptions=(
            ForecastAssumption("REV-001", Decimal(1), Decimal(1)),
            ForecastAssumption("COGS-001", Decimal(1), Decimal(1)),
            ForecastAssumption("COGS-002", Decimal(1), Decimal(1)),
        ),
        scenario_id="s",
        scenario_version="1",
    )
    assert result.status is ForecastStatus.MISSING_DATA
    assert result.total_forecast is None
    assert result.missing_accounts == ("COGS-002",)


def test_target_must_follow_base() -> None:
    with pytest.raises(ValueError, match="follow"):
        driver_forecast(
            snapshot(),
            target_period=BASE,
            base_period=BASE,
            base_dataset="budget",
            assumptions=(ForecastAssumption("REV-001", Decimal(1), Decimal(1)),),
            scenario_id="s",
            scenario_version="1",
        )
