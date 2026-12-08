"""Unit tests of three-factor mix analysis (B14, v0.3).

Hand-derived fixture (two revenue accounts in one period):

Budget: Alpha q=100 r=10 -> 1,000.00; Beta q=100 r=20 -> 2,000.00.
        Q_B = 200, B = 3,000.00, r_ref = 15.00.
Actual: Alpha q=200 r=10 -> 2,000.00; Beta q=50 r=20 -> 1,000.00.
        Q_A = 250, A = 3,000.00.

rate   = (10-10)*200 + (20-20)*50 = 0.00
volume = (250 - 200) * 15 = +750.00
mix    = (200-100)*(10-15) + (50-100)*(20-15)
       = -500.00 - 250.00 = -750.00
identity: 0 + 750 - 750 = 0 = A - B.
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
    KernelRow,
    MixStatus,
    build_snapshot,
    mix_analysis,
)
from finagentos.kernel.snapshot import Snapshot

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-A", "Alpha", AccountType.REVENUE, ordinal=10),
    Account("REV-B", "Beta", AccountType.REVENUE, ordinal=11),
    Account("COGS-A", "Direct cost", AccountType.COGS, ordinal=20),
)
ACTUAL = (
    KernelRow("REV-A", PERIOD, "EUR", 200_000, "a-a", "batch-a", "sha-a"),
    KernelRow("REV-B", PERIOD, "EUR", 100_000, "a-b", "batch-a", "sha-a"),
)
BUDGET = (
    KernelRow("REV-A", PERIOD, "EUR", 100_000, "b-a", "batch-b", "sha-b"),
    KernelRow("REV-B", PERIOD, "EUR", 200_000, "b-b", "batch-b", "sha-b"),
)


def drivers(
    actual_q: tuple[str, str] = ("200", "50"),
    budget_q: tuple[str, str] = ("100", "100"),
) -> tuple[DriverAssumption, ...]:
    """Return four exact driver assumptions in the fixture currency."""
    ten = Money(Decimal("10"), EUR)
    twenty = Money(Decimal("20"), EUR)
    return (
        DriverAssumption("d-a1", "actual", "REV-A", PERIOD, Decimal(actual_q[0]), ten, "units"),
        DriverAssumption("d-a2", "actual", "REV-B", PERIOD, Decimal(actual_q[1]), twenty, "units"),
        DriverAssumption("d-b1", "budget", "REV-A", PERIOD, Decimal(budget_q[0]), ten, "units"),
        DriverAssumption("d-b2", "budget", "REV-B", PERIOD, Decimal(budget_q[1]), twenty, "units"),
    )


def snapshot(extra_drivers: tuple[DriverAssumption, ...] = ()) -> Snapshot:
    """Build the fixture snapshot; ``extra_drivers`` overrides the defaults."""
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", ACTUAL),
            Dataset("budget", "budget", BUDGET),
        ),
        model_version="0.6.0",
        drivers=extra_drivers or drivers(),
    )


def money(value: Money | None) -> Money:
    """Return a non-optional amount for arithmetic assertions."""
    assert value is not None
    return value


def test_mix_identity_and_components() -> None:
    result = mix_analysis(snapshot(), period=PERIOD, accounts=("REV-A", "REV-B"))
    assert result.status is MixStatus.COMPLETE
    assert result.total_variance == Money(Decimal("0.00"), EUR)
    assert result.rate_variance == Money(Decimal("0.00"), EUR)
    assert result.volume_variance == Money(Decimal("750.00"), EUR)
    assert result.mix_variance == Money(Decimal("-750.00"), EUR)
    assert result.unexplained == Money(Decimal("0.00"), EUR)
    assert result.weighted_budget_rate == Money(Decimal("15.00"), EUR)
    assert money(result.volume_variance) + money(result.mix_variance) + money(
        result.rate_variance
    ) == money(result.total_variance) + money(result.unexplained)
    assert [row.account_code for row in result.accounts] == ["REV-A", "REV-B"]
    assert result.accounts[0].mix_effect == Money(Decimal("-500.00"), EUR)
    assert result.accounts[1].mix_effect == Money(Decimal("-250.00"), EUR)


def test_missing_driver_is_not_treated_as_zero() -> None:
    only_actual = tuple(d for d in drivers() if d.dataset_label == "actual")
    result = mix_analysis(snapshot(only_actual), period=PERIOD, accounts=("REV-A", "REV-B"))
    assert result.status is MixStatus.MISSING_DATA
    assert result.total_variance is None
    assert result.mix_variance is None
    assert result.missing_reason == "missing_driver:REV-A, REV-B"


def test_non_exact_weighted_rate_is_unavailable() -> None:
    result = mix_analysis(
        snapshot(drivers(actual_q=("200", "50"), budget_q=("101", "102"))),
        period=PERIOD,
        accounts=("REV-A", "REV-B"),
    )
    assert result.status is MixStatus.UNAVAILABLE
    assert result.missing_reason == "non_exact_weighted_rate"
    assert result.mix_variance is None


def test_mixed_sign_rules_are_refused() -> None:
    with pytest.raises(ValueError, match="one sign rule"):
        mix_analysis(snapshot(), period=PERIOD, accounts=("REV-A", "COGS-A"))


def test_duplicate_accounts_are_refused() -> None:
    with pytest.raises(ValueError, match="unique"):
        mix_analysis(snapshot(), period=PERIOD, accounts=("REV-A", "REV-A"))
