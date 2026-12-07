"""Unit tests of rate/volume decomposition (B5, AC-4.1-AC-4.5).

Every expected value is hand-derived from the PRD §7.5 formulas and written
inline: rate = (rA - rB) * qA, volume = (qA - qB) * rB, and the authoritative
total is always the ledger variance A - B.  The unexplained remainder is
what the drivers cannot explain; the rounding residual is what half-up minor
unit presentation cannot represent.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    Dataset,
    DriverAssumption,
    KernelRow,
    build_snapshot,
    decompose,
    residual_bound_minor_units,
)
from finagentos.kernel.errors import DataIntegrityError

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
    Account("GP-001", "Gross profit", AccountType.GROSS_PROFIT, ordinal=100, derived=True),
)


def money(value: Money | None) -> Money:
    """Return a non-optional money field of a decomposition line."""
    assert value is not None
    return value


def row(account_id: str, minor: int, row_id: str) -> KernelRow:
    return KernelRow(account_id, PERIOD, "EUR", minor, row_id, f"batch-{row_id}")


def driver(
    assumption_id: str,
    label: str,
    account_id: str,
    quantity: str,
    rate: str,
    unit: str = "units",
) -> DriverAssumption:
    return DriverAssumption(
        assumption_id,
        label,
        account_id,
        PERIOD,
        Decimal(quantity),
        Money(Decimal(rate), EUR),
        unit,
    )


def snapshot(
    actual_rows: tuple[KernelRow, ...],
    budget_rows: tuple[KernelRow, ...],
    drivers: tuple[DriverAssumption, ...] = (),
):
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", actual_rows),
            Dataset("budget", "budget", budget_rows),
        ),
        model_version="0.5.0",
        drivers=drivers,
    )


def worked_example(account_id: str = "COGS-001"):
    """1,000 x 50 budget vs 1,200 x 60 actual (AC-4.3)."""
    return snapshot(
        actual_rows=(row(account_id, 7_200_000, "a1"),),
        budget_rows=(row(account_id, 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", account_id, "1200", "60.00"),
            driver("drv-budget", "budget", account_id, "1000", "50.00"),
        ),
    )


def test_worked_example_is_exact_and_unfavourable_for_cost() -> None:
    line = decompose(worked_example(), PERIOD, "COGS-001")

    assert line.has_drivers is True
    assert money(line.total_variance) == money(line.actual_amount) - money(line.budget_amount)
    assert money(line.total_variance).amount == Decimal("22000")
    assert money(line.rate_variance).amount == Decimal("12000")
    assert money(line.volume_variance).amount == Decimal("10000")
    assert money(line.rate_variance) + money(line.volume_variance) == money(line.total_variance)
    assert money(line.unexplained).amount == Decimal("0")
    assert money(line.rounding_residual).amount == Decimal("0")
    assert money(line.total_presented).amount == Decimal("22000.00")
    assert line.favourability is Favourability.UNFAVOURABLE
    assert line.rate_favourability is Favourability.UNFAVOURABLE
    assert line.volume_favourability is Favourability.UNFAVOURABLE
    assert line.unit == "units"
    assert line.assumption_ids == ("drv-actual", "drv-budget")


def test_revenue_uses_the_same_formula_with_inverted_favourability() -> None:
    line = decompose(worked_example("REV-001"), PERIOD, "REV-001")

    assert money(line.total_variance).amount == Decimal("22000")
    assert money(line.rate_variance).amount == Decimal("12000")
    assert money(line.volume_variance).amount == Decimal("10000")
    assert line.favourability is Favourability.FAVOURABLE
    assert line.rate_favourability is Favourability.FAVOURABLE
    assert line.volume_favourability is Favourability.FAVOURABLE


def test_no_drivers_leaves_the_whole_variance_unexplained() -> None:
    snap = snapshot(
        actual_rows=(row("COGS-001", 7_200_000, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert line.has_drivers is False
    assert line.rate_variance is None
    assert line.volume_variance is None
    assert money(line.unexplained).amount == Decimal("22000")
    assert money(line.unexplained) == money(line.total_variance)
    assert money(line.rounding_residual).amount == Decimal("0")
    assert line.rate_presented is None
    assert line.volume_presented is None


def test_missing_budget_driver_is_not_treated_as_zero() -> None:
    snap = snapshot(
        actual_rows=(row("COGS-001", 7_200_000, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(driver("drv-actual", "actual", "COGS-001", "1200", "60.00"),),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert line.has_drivers is False
    assert line.rate_variance is None
    assert line.volume_variance is None
    assert money(line.unexplained) == money(line.total_variance)
    assert line.missing_reason == "missing_driver_budget"
    assert line.budget_quantity is None


def test_zero_actual_quantity_decomposes_normally() -> None:
    snap = snapshot(
        actual_rows=(row("COGS-001", 0, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "0", "60.00"),
            driver("drv-budget", "budget", "COGS-001", "1000", "50.00"),
        ),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert money(line.total_variance).amount == Decimal("-50000")
    assert money(line.rate_variance).amount == Decimal("0")
    assert money(line.volume_variance).amount == Decimal("-50000")
    assert money(line.unexplained).amount == Decimal("0")
    assert line.actual_quantity == Decimal("0")


def test_negative_quantities_and_rates_flow_through_unchanged() -> None:
    # actual -100 x 10 = -1000; budget 100 x 8 = 800; V = -1800
    # rate = (10 - 8) * -100 = -200; volume = (-100 - 100) * 8 = -1600
    snap = snapshot(
        actual_rows=(row("COGS-001", -100_000, "a1"),),
        budget_rows=(row("COGS-001", 80_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "-100", "10.00"),
            driver("drv-budget", "budget", "COGS-001", "100", "8.00"),
        ),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert money(line.total_variance).amount == Decimal("-1800")
    assert money(line.rate_variance).amount == Decimal("-200")
    assert money(line.volume_variance).amount == Decimal("-1600")
    assert money(line.unexplained).amount == Decimal("0")


def test_ledger_and_driver_difference_is_unexplained_not_absorbed() -> None:
    # Drivers imply 72,000.00 actual, but the ledger says 72,000.50:
    # unexplained = 0.50, and rate/volume keep their formula values.
    snap = snapshot(
        actual_rows=(row("COGS-001", 7_200_050, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "1200", "60.00"),
            driver("drv-budget", "budget", "COGS-001", "1000", "50.00"),
        ),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert money(line.total_variance).amount == Decimal("22000.50")
    assert money(line.rate_variance).amount == Decimal("12000")
    assert money(line.volume_variance).amount == Decimal("10000")
    assert money(line.unexplained).amount == Decimal("0.50")
    assert money(line.total_variance) == (
        money(line.rate_variance) + money(line.volume_variance) + money(line.unexplained)
    )
    assert money(line.rounding_residual).amount == Decimal("0")


def test_positive_half_up_tie_rounds_away_from_zero() -> None:
    # rate = (50.005 - 50.000) * 101 = 0.505 -> 0.51 half-up (not 0.50).
    snap = snapshot(
        actual_rows=(row("COGS-001", 504_950, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "101", "50.005"),
            driver("drv-budget", "budget", "COGS-001", "1000", "50.000"),
        ),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert money(line.rate_variance).amount == Decimal("0.505")
    assert money(line.rate_presented).amount == Decimal("0.51")


def test_negative_half_up_tie_rounds_away_from_zero() -> None:
    # rate = (49.995 - 50.000) * 101 = -0.505 -> -0.51 half-up.
    snap = snapshot(
        actual_rows=(row("COGS-001", 504_950, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "101", "49.995"),
            driver("drv-budget", "budget", "COGS-001", "1000", "50.000"),
        ),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert money(line.rate_variance).amount == Decimal("-0.505")
    assert money(line.rate_presented).amount == Decimal("-0.51")


def test_missing_actual_value_has_no_variance_or_components() -> None:
    snap = snapshot(
        actual_rows=(),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "1200", "60.00"),
            driver("drv-budget", "budget", "COGS-001", "1000", "50.00"),
        ),
    )
    line = decompose(snap, PERIOD, "COGS-001")

    assert line.total_variance is None
    assert line.rate_variance is None
    assert line.volume_variance is None
    assert line.unexplained is None
    assert line.rounding_residual is None
    assert line.missing_reason == "missing_actual"
    assert line.favourability is None


def test_lineage_carries_rows_from_both_datasets_and_assumptions() -> None:
    line = decompose(worked_example(), PERIOD, "COGS-001")

    assert line.lineage_row_ids == ("a1", "b1")
    assert line.lineage_batch_ids == ("batch-a1", "batch-b1")
    assert line.assumption_ids == ("drv-actual", "drv-budget")
    assert line.model_version == "0.5.0"


def test_mismatched_driver_units_are_refused() -> None:
    snap = snapshot(
        actual_rows=(row("COGS-001", 7_200_000, "a1"),),
        budget_rows=(row("COGS-001", 5_000_000, "b1"),),
        drivers=(
            driver("drv-actual", "actual", "COGS-001", "1200", "60.00", unit="kg"),
            driver("drv-budget", "budget", "COGS-001", "1000", "50.00", unit="units"),
        ),
    )
    with pytest.raises(DataIntegrityError):
        decompose(snap, PERIOD, "COGS-001")


def test_derived_account_has_no_decomposition() -> None:
    with pytest.raises(DataIntegrityError):
        decompose(worked_example(), PERIOD, "GP-001")


def test_residual_beyond_bound_is_a_hard_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    import finagentos.kernel.decomposition as module

    original = module._presented
    calls = {"count": 0}

    def faulty(value, exponent):
        result = original(value, exponent)
        calls["count"] += 1
        # Tamper one component by two minor units: the residual becomes 2,
        # which exceeds the 1 minor-unit tight bound for three components.
        if calls["count"] == 2:
            return result + Money(Decimal("0.02"), EUR)
        return result

    monkeypatch.setattr(module, "_presented", faulty)
    with pytest.raises(DataIntegrityError):
        decompose(worked_example(), PERIOD, "COGS-001")


def test_residual_bound_has_the_documented_values() -> None:
    assert residual_bound_minor_units(1) == Decimal("0")
    assert residual_bound_minor_units(2) == Decimal("1")
    assert residual_bound_minor_units(3) == Decimal("1")
    assert residual_bound_minor_units(4) == Decimal("2")
    assert residual_bound_minor_units(5) == Decimal("2")
    with pytest.raises(ValueError):
        residual_bound_minor_units(0)
    with pytest.raises(ValueError):
        residual_bound_minor_units(True)
