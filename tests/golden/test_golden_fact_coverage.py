"""Golden coverage tests for trusted fact-pack construction (B6.4).

The hand calculation (EUR, minor unit 0.01, period 2026-11):

| Account  | Type    | Actual | Budget |
|----------|---------|--------|--------|
| REV-001  | revenue | 1200.00 | 1000.00 |
| COGS-001 | cogs    |  500.00 |  600.00 |
| OPX-001  | opex    |  200.00 |  250.00 |

Gross profit 700.00 / 400.00; operating result 500.00 / 150.00.
Gross margin 0.58333... / 0.4; operating margin 0.41666... / 0.15.
COGS drivers: actual 1000 units at 0.50 EUR; budget 1200 units at 0.50 EUR,
so rate variance is 0.00 and volume variance is (1000-1200)*0.50 = -100.00.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Final

from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.kernel import (
    Dataset,
    DriverAssumption,
    KernelRow,
    build_snapshot,
    decomposition_lines,
    margin_lines,
    pnl_lines,
)
from finagentos.verify import (
    ClaimStatus,
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    Unit,
    UnitKind,
    fact_pack_from_kernel,
    verify_claim_authenticated,
)

PERIOD: Final = "2026-11"
SNAPSHOT: Final = "snap-coverage"
MODEL_VERSION: Final = "0.6.0"
REGISTRY: Final = "1.0.0"
EUR = Currency.of("EUR")
ACCOUNTS = (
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


def _row(account: str, amount_minor: int, row_id: str, dataset: str) -> KernelRow:
    return KernelRow(account, PERIOD, "EUR", amount_minor, row_id, f"batch-{dataset}")


def _snapshot():
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    _row("REV-001", 120_000, "a-rev", "actual"),
                    _row("COGS-001", 50_000, "a-cogs", "actual"),
                    _row("OPX-001", 20_000, "a-opex", "actual"),
                ),
            ),
            Dataset(
                "budget",
                "budget",
                (
                    _row("REV-001", 100_000, "b-rev", "budget"),
                    _row("COGS-001", 60_000, "b-cogs", "budget"),
                    _row("OPX-001", 25_000, "b-opex", "budget"),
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


def _claim(
    *,
    value: Decimal,
    cell_key: str,
    metric: str,
    account: str | None,
    unit: Unit,
    basis: ComparisonBasis,
    direction: Direction,
    row_ids: tuple[str, ...] = (),
) -> FinancialClaim:
    return FinancialClaim(
        claim_id=f"claim:{cell_key}",
        claim_type=ClaimType.FACT,
        text=f"Kernel figure {value}.",
        value=value,
        identity=ComparisonIdentity(
            metric_identity=metric,
            account_id=account,
            period=PERIOD,
            currency="EUR",
            unit=unit,
            comparison_basis=basis,
            direction=direction,
        ),
        evidence=Evidence(cell_ids=(cell_key,), row_ids=row_ids),
    )


def _check(pack, claim):
    return verify_claim_authenticated(claim, pack, registry_version=REGISTRY)


def test_pack_covers_pnl_actual_and_budget_values() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    statement = pnl_lines(_snapshot(), PERIOD)
    revenue = statement.line("REV-001")
    assert revenue is not None and revenue.actual is not None and revenue.budget is not None
    for suffix, money, dataset in (
        ("actual", revenue.actual, "actual"),
        ("budget", revenue.budget, "budget"),
    ):
        cell_key = f"{revenue.cell_key}:{suffix}"
        cell = pack.cell(cell_key)
        assert cell is not None
        assert cell.value == money.amount
        assert cell.dataset_id == dataset
        verdict = _check(
            pack,
            _claim(
                value=money.amount,
                cell_key=cell_key,
                metric=f"{revenue.metric_identity}:{suffix}",
                account="REV-001",
                unit=Unit(UnitKind.CURRENCY),
                basis=ComparisonBasis.NONE,
                direction=Direction.NA,
            ),
        )
        assert verdict.status is ClaimStatus.VERIFIED


def test_pack_covers_gross_profit_and_operating_result() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    statement = pnl_lines(_snapshot(), PERIOD)
    for line, account, expected_actual, expected_budget in (
        (statement.gross_profit(), None, Decimal("700.00"), Decimal("400.00")),
        (statement.operating_result(), None, Decimal("500.00"), Decimal("150.00")),
    ):
        for suffix, expected in (("actual", expected_actual), ("budget", expected_budget)):
            cell_key = f"{line.cell_key}:{suffix}"
            cell = pack.cell(cell_key)
            assert cell is not None
            assert cell.value == expected
            verdict = _check(
                pack,
                _claim(
                    value=expected,
                    cell_key=cell_key,
                    metric=f"{line.metric_identity}:{suffix}",
                    account=account,
                    unit=Unit(UnitKind.CURRENCY),
                    basis=ComparisonBasis.NONE,
                    direction=Direction.NA,
                ),
            )
            assert verdict.status is ClaimStatus.VERIFIED


def test_pack_covers_supported_margin_metrics() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    gross, operating = margin_lines(_snapshot(), PERIOD)
    assert gross.margin_actual is not None and gross.difference is not None
    assert operating.margin_actual is not None and operating.difference is not None
    for margin in (gross, operating):
        for suffix, value, basis, direction in (
            ("actual", margin.margin_actual, ComparisonBasis.NONE, Direction.NA),
            ("budget", margin.margin_budget, ComparisonBasis.NONE, Direction.NA),
            (
                "difference",
                margin.difference,
                ComparisonBasis.BUDGET_VS_ACTUAL,
                Direction.FAVOURABLE,
            ),
        ):
            assert value is not None
            cell_key = f"{margin.cell_key}:{suffix}"
            cell = pack.cell(cell_key)
            assert cell is not None
            assert cell.value == value
            verdict = _check(
                pack,
                _claim(
                    value=value,
                    cell_key=cell_key,
                    metric=f"{margin.metric_identity}:{suffix}",
                    account=None,
                    unit=Unit(UnitKind.RATIO),
                    basis=basis,
                    direction=direction,
                ),
            )
            assert verdict.status is ClaimStatus.VERIFIED


def test_pack_covers_ranked_contribution_impacts() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    for account, expected in (
        ("REV-001", Decimal("200.00")),
        ("COGS-001", Decimal("100.00")),
        ("OPX-001", Decimal("50.00")),
    ):
        cell_key = f"{PERIOD}:contribution:operating_result:{account}:impact"
        cell = pack.cell(cell_key)
        assert cell is not None
        assert cell.value == expected
        assert cell.account_id == account
        verdict = _check(
            pack,
            _claim(
                value=expected,
                cell_key=cell_key,
                metric=cell.metric_identity,
                account=account,
                unit=Unit(UnitKind.CURRENCY),
                basis=ComparisonBasis.BUDGET_VS_ACTUAL,
                direction=Direction.FAVOURABLE,
            ),
        )
        assert verdict.status is ClaimStatus.VERIFIED


def test_pack_covers_rate_and_volume_decomposition_metrics() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    cogs = next(
        item for item in decomposition_lines(_snapshot(), PERIOD) if item.account_id == "COGS-001"
    )
    assert cogs.rate_variance is not None and cogs.volume_variance is not None
    assert cogs.rate_variance.amount == Decimal("0.00")
    assert cogs.volume_variance.amount == Decimal("-100.00")
    for suffix, value, direction in (
        ("rate", cogs.rate_variance.amount, Direction.NEUTRAL),
        ("volume", cogs.volume_variance.amount, Direction.FAVOURABLE),
        ("unexplained", Decimal("0.00"), Direction.NEUTRAL),
    ):
        cell_key = f"{cogs.cell_key}:{suffix}"
        cell = pack.cell(cell_key)
        assert cell is not None
        assert cell.value == value
        verdict = _check(
            pack,
            _claim(
                value=value,
                cell_key=cell_key,
                metric=cell.metric_identity,
                account="COGS-001",
                unit=Unit(UnitKind.CURRENCY),
                basis=ComparisonBasis.BUDGET_VS_ACTUAL,
                direction=direction,
            ),
        )
        assert verdict.status is ClaimStatus.VERIFIED


def test_unsupported_metric_is_refused_instead_of_invented() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    assert pack.cell("2026-11:metric:ebitda:actual") is None
    verdict = _check(
        pack,
        _claim(
            value=Decimal("1"),
            cell_key="2026-11:metric:ebitda:actual",
            metric="metric:ebitda:2026-11:actual",
            account=None,
            unit=Unit(UnitKind.CURRENCY),
            basis=ComparisonBasis.NONE,
            direction=Direction.NA,
        ),
    )
    assert verdict.status is ClaimStatus.UNSUPPORTED
    assert verdict.reason == "unknown_cell_id"


def test_every_trusted_cell_is_bound_to_its_evidence() -> None:
    pack = fact_pack_from_kernel(_snapshot(), period=PERIOD, snapshot_id=SNAPSHOT)
    assert pack.is_authenticated
    assert pack.has_bound_evidence
    for cell in pack.cells:
        assert cell.cell_key in {key for key, _rows in pack.cell_row_ids}
        for row_id in cell.evidence_row_ids:
            assert row_id in pack.rows_for_cell(cell.cell_key)
