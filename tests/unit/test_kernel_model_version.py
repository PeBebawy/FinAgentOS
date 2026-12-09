"""FR-20 model-version comparison (two snapshots side by side)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import Dataset, KernelRow, build_snapshot, compare_model_versions

EUR = Currency.of("EUR")
ACCOUNTS = (
    Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Hosting", AccountType.COGS, ordinal=20),
)


def snapshot(amount_minor: int, *, model_version: str = "0.6.0"):
    """Build a one-month operating snapshot with a chosen revenue amount."""
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    KernelRow("REV-001", "2026-11", "EUR", amount_minor, "a-1", "b-a", "sha-a"),
                    KernelRow("COGS-001", "2026-11", "EUR", 40_000, "a-2", "b-a", "sha-a"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    KernelRow("REV-001", "2026-11", "EUR", 100_000, "b-1", "b-b", "sha-b"),
                    KernelRow("COGS-001", "2026-11", "EUR", 40_000, "b-2", "b-b", "sha-b"),
                ),
            ),
        ),
        model_version=model_version,
    )


def test_model_versions_are_compared_with_both_identities() -> None:
    result = compare_model_versions(
        snapshot(120_000, model_version="0.6.0"),
        snapshot(110_000, model_version="0.7.0"),
        left_snapshot_id="S-left",
        right_snapshot_id="S-right",
        periods=("2026-11",),
    )
    assert result.comparison_type == "model_version"
    assert result.left_snapshot_id == "S-left"
    assert result.right_snapshot_id == "S-right"
    assert result.left_model_version == "0.6.0"
    assert result.right_model_version == "0.7.0"
    assert result.left_state_digest != result.right_state_digest
    assert result.status.value == "complete"
    operating = next(line for line in result.lines if line.account_code is None)
    assert operating.difference == Money(Decimal("100.00"), EUR)
    assert result.total_difference == Money(Decimal("100.00"), EUR)


def test_comparing_a_snapshot_with_itself_is_refused() -> None:
    same = snapshot(120_000)
    with pytest.raises(ValueError, match="same state digest"):
        compare_model_versions(
            same,
            snapshot(120_000),
            left_snapshot_id="S-left",
            right_snapshot_id="S-right",
            periods=("2026-11",),
        )


def test_the_same_snapshot_id_is_refused() -> None:
    with pytest.raises(ValueError, match="distinct snapshots"):
        compare_model_versions(
            snapshot(120_000),
            snapshot(110_000),
            left_snapshot_id="S",
            right_snapshot_id="S",
            periods=("2026-11",),
        )


def test_dataset_comparison_is_not_labelled_model_version() -> None:
    from finagentos.kernel import compare_datasets

    result = compare_datasets(
        snapshot(120_000), left_label="actual", right_label="budget", periods=("2026-11",)
    )
    assert not hasattr(result, "comparison_type")
    assert not hasattr(result, "left_state_digest")
