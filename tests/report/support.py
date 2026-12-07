"""Shared reporting test data (imported by report tests and their conftest)."""

from __future__ import annotations

from decimal import Decimal

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import Dataset, DriverAssumption, KernelRow, build_snapshot

PERIOD = "2026-11"
MODEL_VERSION = "0.6.0"
REGISTRY = "1.0.0"
EUR = Currency.of("EUR")


def make_snapshot(*, revenue_budget_minor: int = 100_000):
    """Return the synthetic reporting snapshot with hand-calculated values."""
    accounts = (
        Account("REV-001", "Subscription revenue", AccountType.REVENUE, ordinal=10),
        Account("COGS-001", "Cloud infrastructure", AccountType.COGS, ordinal=20),
        Account(
            "OPX-001",
            "People",
            AccountType.OPEX,
            category=AccountCategory.PEOPLE,
            ordinal=30,
        ),
    )

    def row(account: str, amount_minor: int, row_id: str, dataset: str) -> KernelRow:
        return KernelRow(account, PERIOD, "EUR", amount_minor, row_id, f"batch-{dataset}")

    return build_snapshot(
        accounts=accounts,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    row("REV-001", 120_000, "a-rev", "actual"),
                    row("COGS-001", 50_000, "a-cogs", "actual"),
                    row("OPX-001", 20_000, "a-opex", "actual"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    row("REV-001", revenue_budget_minor, "b-rev", "budget"),
                    row("COGS-001", 60_000, "b-cogs", "budget"),
                    row("OPX-001", 25_000, "b-opex", "budget"),
                ),
            ),
        ),
        drivers=(
            DriverAssumption(
                "d-a",
                "actual",
                "COGS-001",
                PERIOD,
                Decimal("1000"),
                Money.of(Decimal("0.50"), EUR),
                "units",
            ),
            DriverAssumption(
                "d-b",
                "budget",
                "COGS-001",
                PERIOD,
                Decimal("1200"),
                Money.of(Decimal("0.50"), EUR),
                "units",
            ),
        ),
        model_version=MODEL_VERSION,
    )
