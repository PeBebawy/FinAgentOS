"""Golden fixture: rate/volume decomposition of four hand-calculated lines.

Every expected value is derived by hand from PRD §7.5, never by calling the
kernel twice.  EUR has exponent 2 (minor unit 0.01).

| Line     | Budget q x r    | Actual q x r    | V        | rate     | volume   | unexpl.  |
|----------|-----------------|-----------------|----------|----------|----------|----------|
| COGS-001 | 1,000 x 50.00   | 1,200 x 60.00   | 22,000.00| 12,000.00| 10,000.00| 0.00     |
| COGS-002 | 250 x 12.346    | 300 x 12.347    | 617.60   | 0.30     | 617.30   | 0.00     |
| REV-001  | 80 x 25.00      | 0 x 30.00       | -2,000.00| 0.00     | -2,000.00| 0.00     |
| OPEX-001 | no drivers      | 1,000 vs 900    | 100.00   | n/a      | n/a      | 100.00   |

Hand calculations:

    COGS-001  B = 1000*50 = 50000.00, A = 1200*60 = 72000.00, V = 22000.00
              rate = (60-50)*1200 = 12000.00
              volume = (1200-1000)*50 = 10000.00
              cost variance > 0 -> Unfavourable (AC-4.3)
    COGS-002  B = 250*12.346 = 3086.50, A = 300*12.347 = 3704.10, V = 617.60
              rate = (12.347-12.346)*300 = 0.30
              volume = (300-250)*12.346 = 617.30
              cost variance > 0 -> Unfavourable
    REV-001   B = 80*25 = 2000.00, A = 0, V = -2000.00
              rate = (30-25)*0 = 0.00
              volume = (0-80)*25 = -2000.00
              revenue variance < 0 -> Unfavourable (AC-4.4)
    OPEX-001  V = 1000.00 - 900.00 = 100.00; no drivers => whole variance
              unexplained; cost variance > 0 -> Unfavourable (AC-4.2)

Every presented component equals its exact value except COGS-002's rate,
which is 0.30 exactly; no line has a rounding residual, so every residual
column is 0.00.
"""

from __future__ import annotations

from decimal import Decimal

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability
from finagentos.kernel import (
    Dataset,
    DriverAssumption,
    KernelRow,
    build_snapshot,
    decomposition_lines,
)

EUR = Currency.of("EUR")
PERIOD = "2026-11"

ACCOUNTS = (
    Account("REV-001", "Product revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
    Account("COGS-002", "Payment fees", AccountType.COGS, ordinal=21),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
)

ACTUAL = (
    KernelRow("REV-001", PERIOD, "EUR", 0, "rev-a", "batch-actual"),
    KernelRow("COGS-001", PERIOD, "EUR", 7_200_000, "c1-a", "batch-actual"),
    KernelRow("COGS-002", PERIOD, "EUR", 370_410, "c2-a", "batch-actual"),
    KernelRow("OPEX-001", PERIOD, "EUR", 100_000, "op-a", "batch-actual"),
)
BUDGET = (
    KernelRow("REV-001", PERIOD, "EUR", 200_000, "rev-b", "batch-budget"),
    KernelRow("COGS-001", PERIOD, "EUR", 5_000_000, "c1-b", "batch-budget"),
    KernelRow("COGS-002", PERIOD, "EUR", 308_650, "c2-b", "batch-budget"),
    KernelRow("OPEX-001", PERIOD, "EUR", 90_000, "op-b", "batch-budget"),
)
DRIVERS = (
    DriverAssumption(
        "c1-a", "actual", "COGS-001", PERIOD, Decimal("1200"), Money(Decimal("60.00"), EUR), "units"
    ),
    DriverAssumption(
        "c1-b", "budget", "COGS-001", PERIOD, Decimal("1000"), Money(Decimal("50.00"), EUR), "units"
    ),
    DriverAssumption(
        "c2-a",
        "actual",
        "COGS-002",
        PERIOD,
        Decimal("300"),
        Money(Decimal("12.347"), EUR),
        "payments",
    ),
    DriverAssumption(
        "c2-b",
        "budget",
        "COGS-002",
        PERIOD,
        Decimal("250"),
        Money(Decimal("12.346"), EUR),
        "payments",
    ),
    DriverAssumption(
        "rev-a", "actual", "REV-001", PERIOD, Decimal("0"), Money(Decimal("30.00"), EUR), "units"
    ),
    DriverAssumption(
        "rev-b", "budget", "REV-001", PERIOD, Decimal("80"), Money(Decimal("25.00"), EUR), "units"
    ),
)


def amount(value: Money | None) -> Decimal:
    """Return a non-optional money field as an exact decimal."""
    assert value is not None
    return value.amount


def test_golden_rate_volume_table() -> None:
    snap = build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", ACTUAL),
            Dataset("budget", "budget", BUDGET),
        ),
        model_version="0.5.0",
        drivers=DRIVERS,
    )
    lines = {line.account_id: line for line in decomposition_lines(snap, PERIOD)}
    assert set(lines) == {"REV-001", "COGS-001", "COGS-002", "OPEX-001"}

    cogs1 = lines["COGS-001"]
    assert amount(cogs1.total_variance) == Decimal("22000.00")
    assert amount(cogs1.rate_variance) == Decimal("12000.00")
    assert amount(cogs1.volume_variance) == Decimal("10000.00")
    assert amount(cogs1.unexplained) == Decimal("0")
    assert cogs1.favourability is Favourability.UNFAVOURABLE
    assert amount(cogs1.rounding_residual) == Decimal("0")

    cogs2 = lines["COGS-002"]
    assert amount(cogs2.actual_amount) == Decimal("3704.10")
    assert amount(cogs2.budget_amount) == Decimal("3086.50")
    assert amount(cogs2.total_variance) == Decimal("617.60")
    assert amount(cogs2.rate_variance) == Decimal("0.30")
    assert amount(cogs2.volume_variance) == Decimal("617.30")
    assert amount(cogs2.unexplained) == Decimal("0")
    assert amount(cogs2.rate_presented) == Decimal("0.30")
    assert amount(cogs2.residual_presented) == Decimal("0.00")
    assert cogs2.favourability is Favourability.UNFAVOURABLE

    rev = lines["REV-001"]
    assert amount(rev.total_variance) == Decimal("-2000.00")
    assert amount(rev.rate_variance) == Decimal("0")
    assert amount(rev.volume_variance) == Decimal("-2000.00")
    assert amount(rev.unexplained) == Decimal("0")
    assert rev.favourability is Favourability.UNFAVOURABLE

    opex = lines["OPEX-001"]
    assert opex.has_drivers is False
    assert opex.rate_variance is None
    assert opex.volume_variance is None
    assert amount(opex.total_variance) == Decimal("100.00")
    assert amount(opex.unexplained) == Decimal("100.00")
    assert amount(opex.rounding_residual) == Decimal("0")
    assert opex.favourability is Favourability.UNFAVOURABLE
