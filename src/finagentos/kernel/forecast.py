"""Transparent driver-based forecast baseline (B14, v0.3; FR-21).

A forecast is **not** an actual.  It is a separate, explicitly labelled object
with its own identity, version, base period and assumptions.  This module never
writes into an actual or budget dataset; it reads a base period's documented
driver assumptions and applies caller-supplied, exact multipliers.

The base amount is ``quantity * rate`` from the base dataset.  A forecast cell
is ``(q * quantity_factor) * (r * rate_factor)``.  Both factors default to 1 in
the caller's assumption set; there is no hidden growth rate and no clock, so the
same inputs always produce the same forecast.

A missing base driver makes the cell (and the total) unavailable.  A forecast
total is never published from a partial cell set.  Uncertainty about the future
is a property of the assumptions, not of the arithmetic: this module reports
calculation correctness only and carries no accuracy claim.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from finagentos.domain.accounts import Account
from finagentos.domain.money import Money
from finagentos.domain.periods import Period
from finagentos.kernel.errors import DataIntegrityError, UnknownAccountError
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import RATIO_CONTEXT, presented_percentage

__all__ = [
    "ForecastAssumption",
    "ForecastCell",
    "ForecastResult",
    "ForecastStatus",
    "driver_forecast",
]


class ForecastStatus(StrEnum):
    """Whether a forecast baseline is complete or unavailable."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING_DATA = "missing_data"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class ForecastAssumption:
    """One explicit multiplier applied to a base driver.

    Args:
        account_id: the leaf account the assumption applies to.
        quantity_factor: exact multiplier on the base quantity (``1`` means
            unchanged).  It may be zero or negative but never a binary float.
        rate_factor: exact multiplier on the base rate (``1`` means
            unchanged).
    """

    account_id: str
    quantity_factor: Decimal
    rate_factor: Decimal

    def __post_init__(self) -> None:
        """Validate the account and the exact multipliers."""
        if not isinstance(self.account_id, str) or not self.account_id:
            raise ValueError("forecast assumption needs a non-empty account id")
        for name in ("quantity_factor", "rate_factor"):
            value = getattr(self, name)
            if isinstance(value, (bool, float)) or not isinstance(value, Decimal):
                raise ValueError(f"{name} must be an exact Decimal")
            if not value.is_finite():
                raise ValueError(f"{name} must be finite")
            if value.is_zero() and value.is_signed():
                object.__setattr__(self, name, -value)


@dataclass(frozen=True, slots=True)
class ForecastCell:
    """One account's forecast amount for one future period."""

    account_code: str
    account_name: str
    sign_rule: str
    target_period: str
    base_period: str
    base_quantity: Decimal | None
    base_rate: Money | None
    quantity_factor: Decimal
    rate_factor: Decimal
    forecast_quantity: Decimal | None
    forecast_rate: Money | None
    base_amount: Money | None
    forecast_amount: Money | None
    difference: Money | None
    difference_pct: Decimal | None
    difference_pct_presented: Decimal | None
    assumption_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    missing_reason: str | None


@dataclass(frozen=True, slots=True)
class ForecastResult:
    """A complete, explicitly labelled forecast baseline."""

    scenario_id: str
    scenario_version: str
    label: str
    kind: str
    currency: str
    target_period: str
    base_period: str
    base_dataset: str
    status: ForecastStatus
    cells: tuple[ForecastCell, ...]
    total_base: Money | None
    total_forecast: Money | None
    total_difference: Money | None
    missing_accounts: tuple[str, ...]
    assumptions: tuple[ForecastAssumption, ...]
    formula: str
    model_version: str


def _account(snapshot: Snapshot, code: str) -> Account:
    """Return a leaf account."""
    try:
        account = snapshot.account(code)
    except UnknownAccountError:
        raise
    if account.derived:
        raise DataIntegrityError(f"a forecast reads leaf drivers; {code!r} is a derived account")
    return account


def driver_forecast(
    snapshot: Snapshot,
    *,
    target_period: str,
    base_period: str,
    base_dataset: str,
    assumptions: tuple[ForecastAssumption, ...],
    scenario_id: str,
    scenario_version: str,
    label: str = "forecast",
) -> ForecastResult:
    """Build a deterministic driver-based forecast for one future period.

    Args:
        snapshot: the kernel snapshot.
        target_period: the future ``YYYY-MM`` period being forecast.
        base_period: the period whose drivers are extended.
        base_dataset: the explicit budget/driver dataset label read as the
            base.  A scenario dataset is allowed; an actual dataset is refused
            because a forecast never extends actuals.
        assumptions: one explicit multiplier pair per account.  Every base
            driver account must appear exactly once.
        scenario_id: the stable identity of this hypothetical.
        scenario_version: the assumption-set version.
        label: the wire label of the forecast ("forecast" by default).

    Raises:
        ValueError: identifiers are empty, periods are not distinct, the base
            dataset is an actual, or an assumption is duplicated.
        DataIntegrityError: a driver amount cannot be reconciled with its
            ledger value.
    """
    target = Period.from_key(target_period)
    base = Period.from_key(base_period)
    if target <= base:
        raise ValueError("a forecast target period must follow its base period")
    for text, name in (
        (scenario_id, "scenario id"),
        (scenario_version, "scenario version"),
        (label, "forecast label"),
    ):
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{name} must be a non-empty string")
    dataset = snapshot.basis(base_dataset)
    if dataset.kind == "actual":
        raise ValueError(
            "a forecast baseline must extend a budget or scenario dataset, never actuals"
        )
    codes = tuple(assumption.account_id for assumption in assumptions)
    if len(set(codes)) != len(codes):
        raise ValueError("forecast assumptions must name each account once")

    cells: list[ForecastCell] = []
    missing: list[str] = []
    total_base = Decimal(0)
    total_forecast = Decimal(0)
    for assumption in sorted(assumptions, key=lambda item: item.account_id):
        account = _account(snapshot, assumption.account_id)
        driver = snapshot.driver(dataset.label, account.code, base.key)
        value = snapshot.value(dataset.label, account.code, base.key)
        if driver is None or value is None:
            missing.append(account.code)
            cells.append(
                ForecastCell(
                    account_code=account.code,
                    account_name=account.name,
                    sign_rule=account.effective_sign_rule.value,
                    target_period=target.key,
                    base_period=base.key,
                    base_quantity=None,
                    base_rate=None,
                    quantity_factor=assumption.quantity_factor,
                    rate_factor=assumption.rate_factor,
                    forecast_quantity=None,
                    forecast_rate=None,
                    base_amount=None,
                    forecast_amount=None,
                    difference=None,
                    difference_pct=None,
                    difference_pct_presented=None,
                    assumption_ids=(),
                    lineage_row_ids=value.lineage.row_ids if value is not None else (),
                    missing_reason="missing_base_driver",
                )
            )
            continue
        if driver.unit == "":
            raise ValueError(f"driver {driver.assumption_id!r} carries no unit")
        assert value is not None
        forecast_quantity = driver.quantity * assumption.quantity_factor
        forecast_rate = driver.rate * assumption.rate_factor
        forecast_amount = forecast_rate * forecast_quantity
        base_amount = driver.rate * driver.quantity
        if base_amount != value.value:
            raise DataIntegrityError(
                f"driver {driver.assumption_id!r} computes {base_amount} but the ledger "
                f"carries {value.value}; a forecast may not extend an inconsistent driver"
            )
        total_base += base_amount.amount
        total_forecast += forecast_amount.amount
        difference = forecast_amount - base_amount
        difference_pct: Decimal | None = None
        difference_pct_presented: Decimal | None = None
        if not base_amount.is_zero():
            with decimal.localcontext(RATIO_CONTEXT):
                difference_pct = difference.amount / abs(base_amount.amount)
            difference_pct_presented = presented_percentage(difference_pct)
        cells.append(
            ForecastCell(
                account_code=account.code,
                account_name=account.name,
                sign_rule=account.effective_sign_rule.value,
                target_period=target.key,
                base_period=base.key,
                base_quantity=driver.quantity,
                base_rate=driver.rate,
                quantity_factor=assumption.quantity_factor,
                rate_factor=assumption.rate_factor,
                forecast_quantity=forecast_quantity,
                forecast_rate=forecast_rate,
                base_amount=base_amount,
                forecast_amount=forecast_amount,
                difference=difference,
                difference_pct=difference_pct,
                difference_pct_presented=difference_pct_presented,
                assumption_ids=(driver.assumption_id,),
                lineage_row_ids=value.lineage.row_ids,
                missing_reason=None,
            )
        )

    status = ForecastStatus.MISSING_DATA if missing else ForecastStatus.COMPLETE
    currency = snapshot.currency
    return ForecastResult(
        scenario_id=scenario_id,
        scenario_version=scenario_version,
        label=label,
        kind="forecast",
        currency=currency.code,
        target_period=target.key,
        base_period=base.key,
        base_dataset=dataset.label,
        status=status,
        cells=tuple(cells),
        total_base=Money(total_base, currency) if not missing else None,
        total_forecast=Money(total_forecast, currency) if not missing else None,
        total_difference=(Money(total_forecast - total_base, currency) if not missing else None),
        missing_accounts=tuple(sorted(missing)),
        assumptions=tuple(sorted(assumptions, key=lambda item: item.account_id)),
        formula="(q_base * quantity_factor) * (r_base * rate_factor)",
        model_version=snapshot.model_version,
    )
