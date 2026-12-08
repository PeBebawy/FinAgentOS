"""Unit tests of B15 deterministic audit controls and evidence packs.

Every expected value is hand-derived from the fixture rows.  The fixture is
deliberately synthetic; it contains no real company data.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.audit import (
    CONTROL_DEFINITIONS,
    ControlStatus,
    FindingClass,
    evidence_pack,
    evidence_pack_markdown,
    run_controls,
)
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.kernel import Dataset, KernelRow, build_snapshot
from finagentos.kernel.snapshot import Snapshot

EUR = Currency.of("EUR")
PERIODS = ("2026-09", "2026-10", "2026-11", "2026-12")

ACCOUNTS = (
    Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),
    Account("COGS-001", "Cost of sales", AccountType.COGS, ordinal=20),
    Account("OPEX-001", "Payroll", AccountType.OPEX, ordinal=30, category=AccountCategory.PEOPLE),
)


def rows(
    *,
    revenue: tuple[int, int, int, int] = (100_000, 100_000, 100_000, 100_000),
    duplicate: bool = False,
) -> tuple[tuple[KernelRow, ...], tuple[KernelRow, ...]]:
    """Build four months of exact minor-unit rows."""
    actual: list[KernelRow] = []
    budget: list[KernelRow] = []
    for index, period in enumerate(PERIODS):
        actual.append(
            KernelRow(
                "REV-001",
                period,
                "EUR",
                revenue[index],
                f"a-r-{index}",
                "batch-a",
                "sha-a",
                dimensions=(("cost_centre", "CC-01"),),
            )
        )
        actual.append(
            KernelRow("COGS-001", period, "EUR", 40_000, f"a-c-{index}", "batch-a", "sha-a")
        )
        actual.append(
            KernelRow("OPEX-001", period, "EUR", 20_000, f"a-o-{index}", "batch-a", "sha-a")
        )
        budget.append(
            KernelRow("REV-001", period, "EUR", 100_000, f"b-r-{index}", "batch-b", "sha-b")
        )
        budget.append(
            KernelRow("COGS-001", period, "EUR", 40_000, f"b-c-{index}", "batch-b", "sha-b")
        )
        budget.append(
            KernelRow("OPEX-001", period, "EUR", 20_000, f"b-o-{index}", "batch-b", "sha-b")
        )
    if duplicate:
        actual.append(KernelRow("REV-001", PERIODS[0], "EUR", 1, "a-r-0", "batch-a", "sha-a"))
    return tuple(actual), tuple(budget)


def snapshot(
    *,
    revenue: tuple[int, int, int, int] = (100_000, 100_000, 100_000, 100_000),
    duplicate: bool = False,
) -> Snapshot:
    """Build the audit fixture snapshot."""
    actual, budget = rows(revenue=revenue, duplicate=duplicate)
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", tuple(actual)),
            Dataset("budget", "budget", tuple(budget)),
        ),
        model_version="0.7.0",
    )


def test_control_definitions_are_versioned_and_bounded() -> None:
    ids = [definition.control_id for definition in CONTROL_DEFINITIONS]
    assert ids == ["C-101", "C-102", "C-103", "C-104", "C-105", "C-106"]
    assert all(definition.version for definition in CONTROL_DEFINITIONS)
    assert all(definition.limitations for definition in CONTROL_DEFINITIONS)


def test_clean_snapshot_passes_integrity_controls() -> None:
    report = run_controls(snapshot(), snapshot_id="snap-1", periods=PERIODS)
    by_id = {control.definition.control_id: control for control in report.controls}
    assert by_id["C-101"].status is ControlStatus.PASS
    assert by_id["C-101"].evaluated == 8  # four periods x two sides
    assert by_id["C-102"].status is ControlStatus.PASS
    assert by_id["C-105"].status is ControlStatus.PASS
    assert by_id["C-106"].status is ControlStatus.PASS
    assert by_id["C-104"].status is ControlStatus.UNAVAILABLE
    assert report.findings == ()


def test_duplicate_source_row_is_an_exception() -> None:
    report = run_controls(snapshot(duplicate=True), snapshot_id="snap-1", periods=PERIODS)
    control = next(item for item in report.controls if item.definition.control_id == "C-102")
    assert control.status is ControlStatus.EXCEPTION
    assert len(control.findings) == 1
    finding = control.findings[0]
    assert finding.evidence_row_ids == ("a-r-0",)
    assert finding.observed == "2"
    assert finding.classification is FindingClass.EXCEPTION
    assert len(finding.finding_id) == 64


def test_negative_revenue_is_an_exception_with_evidence() -> None:
    report = run_controls(
        snapshot(revenue=(-50_000, 100_000, 100_000, 100_000)),
        snapshot_id="snap-1",
        periods=PERIODS,
    )
    control = next(item for item in report.controls if item.definition.control_id == "C-105")
    assert control.status is ControlStatus.EXCEPTION
    assert control.findings[0].observed == "-500"
    assert control.findings[0].evidence_row_ids == ("a-r-0",)


def test_unexpected_movement_is_a_warning_not_a_fraud_claim() -> None:
    report = run_controls(
        snapshot(revenue=(100_000, 100_000, 100_000, 2_000_000)),
        snapshot_id="snap-1",
        periods=PERIODS,
    )
    control = next(item for item in report.controls if item.definition.control_id == "C-103")
    assert control.status is ControlStatus.WARNING
    finding = control.findings[0]
    assert finding.period_id == "2026-12"
    assert finding.observed == "20000"
    assert "fraud" not in finding.reason.lower()
    assert finding.classification is FindingClass.WARNING


def test_required_dimension_presence() -> None:
    report = run_controls(
        snapshot(),
        snapshot_id="snap-1",
        periods=PERIODS,
        required_dimension="cost_centre",
    )
    control = next(item for item in report.controls if item.definition.control_id == "C-104")
    assert control.status is ControlStatus.WARNING
    # Every row of both datasets lacks the dimension except the actual revenue rows.
    assert control.evaluated == 24
    assert len(control.findings) == 20


def test_missing_period_is_reported() -> None:
    # A period outside the data is separately requested to keep the window valid.
    report = run_controls(
        snapshot(),
        snapshot_id="snap-1",
        periods=("2026-12", "2027-01"),
    )
    control = next(item for item in report.controls if item.definition.control_id == "C-106")
    assert control.status is ControlStatus.WARNING
    assert [finding.period_id for finding in control.findings] == ["2027-01"]


def test_finding_ids_are_stable_for_the_same_snapshot() -> None:
    first = run_controls(snapshot(duplicate=True), snapshot_id="snap-1", periods=PERIODS)
    second = run_controls(snapshot(duplicate=True), snapshot_id="snap-1", periods=PERIODS)
    assert [finding.finding_id for finding in first.findings] == [
        finding.finding_id for finding in second.findings
    ]
    changed = run_controls(
        snapshot(duplicate=True, revenue=(90_000, 100_000, 100_000, 100_000)),
        snapshot_id="snap-1",
        periods=PERIODS,
    )
    assert [finding.finding_id for finding in first.findings] != [
        finding.finding_id for finding in changed.findings
    ]


def test_evidence_pack_is_bound_to_the_snapshot_and_deterministic() -> None:
    snap = snapshot(revenue=(100_000, 100_000, 100_000, 2_000_000))
    report = run_controls(snap, snapshot_id="snap-1", periods=PERIODS)
    pack = evidence_pack(report, snap)
    assert pack["kind"] == "finagentos.audit_evidence_pack"
    assert pack["input_digest"] == report.input_digest
    assert sum(pack["counts"].values()) == 6
    assert pack["counts"]["warning"] == 1
    assert pack["counts"]["unavailable"] == 1
    assert "not an audit opinion" in pack["banner"]
    finding = next(item for item in pack["findings"] if item["control_id"] == "C-103")
    assert finding["evidence"][0]["row_id"] == "a-r-3"
    assert finding["evidence"][0]["amount_minor"] == 2_000_000
    markdown = evidence_pack_markdown(report, snap)
    assert "Deterministic financial review evidence only" in markdown
    assert "C-103" in markdown


def test_evidence_pack_refuses_another_snapshots_report() -> None:
    snap = snapshot()
    report = run_controls(snap, snapshot_id="snap-1", periods=PERIODS)
    with pytest.raises(ValueError, match="does not belong"):
        evidence_pack(report, snapshot(revenue=(1, 1, 1, 1)))


def test_invalid_inputs_are_refused() -> None:
    with pytest.raises(ValueError):
        run_controls(snapshot(), snapshot_id="", periods=PERIODS)
    with pytest.raises(ValueError):
        run_controls(snapshot(), snapshot_id="s", periods=(), movement_multiple=Decimal(1))
