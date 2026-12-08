"""Unit tests of explicit two-dataset scenario comparison (B14, v0.3; FR-20).

| Period  | Budget  | Scenario A | Difference (A - budget) |
|---------|---------|------------|-------------------------|
| 2026-10 | 1,000.00| 1,200.00   | +200.00                 |
| 2026-11 | 2,000.00| 1,800.00   | -200.00                 |
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import (
    Dataset,
    KernelRow,
    ScenarioStatus,
    build_snapshot,
    compare_datasets,
)
from finagentos.kernel.snapshot import Snapshot

EUR = Currency.of("EUR")

ACCOUNTS = (Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),)
ACTUAL = (
    KernelRow("REV-001", "2026-10", "EUR", 110_000, "a-10", "batch-a", "sha-a"),
    KernelRow("REV-001", "2026-11", "EUR", 210_000, "a-11", "batch-a", "sha-a"),
)
BUDGET = (
    KernelRow("REV-001", "2026-10", "EUR", 100_000, "b-10", "batch-b", "sha-b"),
    KernelRow("REV-001", "2026-11", "EUR", 200_000, "b-11", "batch-b", "sha-b"),
)
SCENARIO = (
    KernelRow("REV-001", "2026-10", "EUR", 120_000, "s-10", "batch-s", "sha-s"),
    KernelRow("REV-001", "2026-11", "EUR", 180_000, "s-11", "batch-s", "sha-s"),
)


def snapshot(scenario: tuple[KernelRow, ...] = SCENARIO) -> Snapshot:
    """Build the scenario fixture snapshot."""
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", ACTUAL),
            Dataset("budget", "budget", BUDGET),
            Dataset("scenario-a", "scenario", scenario),
        ),
        model_version="0.6.0",
    )


def line(result, period: str, account: str):
    """Return the scenario line for one period and account."""
    return next(
        item for item in result.lines if item.period_id == period and item.account_code == account
    )


def test_scenario_comparison_is_exact_and_labelled() -> None:
    result = compare_datasets(
        snapshot(),
        left_label="scenario-a",
        right_label="budget",
        periods=("2026-10", "2026-11"),
    )
    assert result.status is ScenarioStatus.COMPLETE
    assert result.left_label == "scenario-a"
    assert result.right_label == "budget"
    assert result.left_kind == "scenario"
    assert result.right_kind == "budget"
    assert line(result, "2026-10", "REV-001").difference == Money(Decimal("200.00"), EUR)
    assert line(result, "2026-11", "REV-001").difference == Money(Decimal("-200.00"), EUR)
    assert line(result, "2026-10", "REV-001").metric_identity == (
        "scenario:2026-10:scenario-a_vs_budget:REV-001"
    )
    assert result.total_difference == Money(Decimal("0.00"), EUR)
    assert result.total_metric == "operating_result"
    assert "left - right" in result.formula


def test_missing_period_is_reported_not_zero() -> None:
    result = compare_datasets(
        snapshot(SCENARIO[:1]),
        left_label="scenario-a",
        right_label="budget",
        periods=("2026-10", "2026-11"),
    )
    assert result.status is ScenarioStatus.PARTIAL
    assert result.missing_periods == ("2026-11",)
    assert result.total_difference is None
    assert line(result, "2026-11", "REV-001").difference is None
    assert line(result, "2026-11", "REV-001").missing_reason == "missing_actual"


def test_same_dataset_is_refused() -> None:
    with pytest.raises(ValueError, match="two distinct"):
        compare_datasets(
            snapshot(), left_label="budget", right_label="budget", periods=("2026-10",)
        )
