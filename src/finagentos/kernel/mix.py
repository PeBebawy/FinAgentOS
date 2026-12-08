"""Three-factor rate / volume / mix analysis (B14, v0.3; PRD §7.5).

The documented MVP decomposition splits a line's variance into rate and
volume.  v0.3 adds **mix**: when several lines of one sign convention are
analysed together, a change in their composition is separated from a change in
total volume.

For a group of accounts ``i`` with budget ``qB_i, rB_i`` and actual
``qA_i, rA_i``::

    Q_B = sum(qB_i)                    B = sum(qB_i * rB_i)
    Q_A = sum(qA_i)                    A = sum(qA_i * rA_i)
    r_ref = B / Q_B                    (weighted budget rate)

    rate_i   = (rA_i - rB_i) * qA_i
    volume   = (Q_A - Q_B) * r_ref
    mix_i    = (qA_i - qB_i) * (rB_i - r_ref)
    identity: V = rate + volume + mix + unexplained

``unexplained`` is the ledger-versus-driver difference, exactly as in the
two-factor decomposition.  It is never absorbed into a component.

``r_ref`` must be **exact** at the money working precision.  A non-terminating
weighted rate (for example 100.00 / 3 units) makes the mix split unavailable
(``non_exact_weighted_rate``); the kernel never rounds it into a balancing
term.  A zero total budget quantity makes ``r_ref`` undefined
(``zero_budget_quantity``).
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from finagentos.domain.accounts import Account, SignRule
from finagentos.domain.context import MONEY_CONTEXT
from finagentos.domain.errors import PrecisionError
from finagentos.domain.money import Money
from finagentos.domain.variance import Favourability, classify_variance
from finagentos.kernel.errors import DataIntegrityError, UnknownAccountError
from finagentos.kernel.snapshot import Snapshot

__all__ = [
    "MixAccount",
    "MixAnalysis",
    "MixStatus",
    "mix_analysis",
]

_ROUNDING = decimal.ROUND_HALF_UP


class MixStatus(StrEnum):
    """Whether the mix split is available for the group."""

    COMPLETE = "complete"
    MISSING_DATA = "missing_data"
    UNAVAILABLE = "unavailable"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class MixAccount:
    """One account's exact contribution to a three-factor decomposition."""

    account_code: str
    account_name: str
    sign_rule: str
    actual_quantity: Decimal
    budget_quantity: Decimal
    actual_rate: Money
    budget_rate: Money
    rate_effect: Money
    mix_effect: Money | None
    assumption_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MixAnalysis:
    """One group's rate / volume / mix decomposition and reconciliation."""

    cell_key: str
    metric_identity: str
    period_id: str
    group: tuple[str, ...]
    currency: str
    actual_label: str
    comparison_label: str
    comparison_basis: str
    status: MixStatus
    sign_rule: str | None
    total_variance: Money | None
    rate_variance: Money | None
    volume_variance: Money | None
    mix_variance: Money | None
    unexplained: Money | None
    weighted_budget_rate: Money | None
    actual_quantity: Decimal | None
    budget_quantity: Decimal | None
    rate_favourability: str | None
    volume_favourability: str | None
    mix_favourability: str | None
    accounts: tuple[MixAccount, ...]
    missing_reason: str | None
    formula: str
    lineage_row_ids: tuple[str, ...]
    lineage_batch_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


def _signed_impact(sign_rule: SignRule, amount: Money) -> Favourability:
    """Return the favourability of an amount under the group's sign rule."""
    return classify_variance(amount.amount, sign_rule)


def _account(snapshot: Snapshot, code: str) -> Account:
    """Return a leaf account of the chart, refusing a derived one."""
    try:
        account = snapshot.account(code)
    except UnknownAccountError:
        raise
    if account.derived:
        raise DataIntegrityError(
            f"mix analysis reads leaf accounts only; {code!r} is a derived account"
        )
    return account


def mix_analysis(
    snapshot: Snapshot,
    *,
    period: str,
    accounts: tuple[str, ...],
    actual_label: str | None = None,
    comparison_label: str | None = None,
) -> MixAnalysis:
    """Decompose a group's variance into rate, volume and mix exactly.

    Args:
        snapshot: the kernel snapshot.
        period: the ``YYYY-MM`` period.
        accounts: the leaf accounts analysed together.  They must share one
            sign rule; mixing revenue and cost lines would make a single
            volume/mix total meaningless.
        actual_label: the actual dataset label (default: snapshot actual).
        comparison_label: the comparison dataset label (default: snapshot
            comparison basis).

    Raises:
        ValueError: the group is empty or has duplicate accounts.
        DataIntegrityError: the identity cannot be asserted with the drivers.
        UnknownAccountError: an account is not in the chart.
    """
    from finagentos.domain.periods import Period

    Period.from_key(period)
    if not accounts:
        raise ValueError("mix analysis needs at least one account")
    if len(set(accounts)) != len(accounts):
        raise ValueError("mix analysis accounts must be unique")
    actual_dataset = snapshot.basis(actual_label or snapshot.actual_label)
    comparison_dataset = snapshot.basis(comparison_label or snapshot.comparison_basis)
    if actual_dataset.label == comparison_dataset.label:
        raise ValueError("mix analysis needs two distinct datasets")
    ordered = tuple(sorted(accounts))
    chart = tuple(_account(snapshot, code) for code in ordered)
    sign_rules = {account.effective_sign_rule for account in chart}
    if len(sign_rules) != 1:
        raise ValueError(
            "mix analysis needs one sign rule per group; got "
            + ", ".join(sorted(rule.value for rule in sign_rules))
        )
    sign_rule = next(iter(sign_rules), None)
    assert sign_rule is not None

    cell_key = f"{period}:mix:{'+'.join(ordered)}"
    identity = (
        f"mix:{period}:{'+'.join(ordered)}:{actual_dataset.label}_vs_{comparison_dataset.label}"
    )
    missing: list[str] = []
    rows: set[str] = set()
    batches: set[str] = set()
    sha256s: set[str] = set()
    account_rows: list[MixAccount] = []
    assumption_ids: list[str] = []
    actual_quantity = Decimal(0)
    budget_quantity = Decimal(0)
    budget_amount = Decimal(0)
    actual_amount = Decimal(0)
    driver_actual_amount = Decimal(0)
    rate_total = Decimal(0)

    for account in chart:
        actual_driver = snapshot.driver(actual_dataset.label, account.code, period)
        budget_driver = snapshot.driver(comparison_dataset.label, account.code, period)
        actual_value = snapshot.value(actual_dataset.label, account.code, period)
        budget_value = snapshot.value(comparison_dataset.label, account.code, period)
        if actual_driver is None or budget_driver is None:
            missing.append(account.code)
            continue
        if actual_value is None or budget_value is None:
            missing.append(account.code)
            continue
        rows.update(actual_value.lineage.row_ids)
        rows.update(budget_value.lineage.row_ids)
        batches.update(actual_value.lineage.batch_ids)
        batches.update(budget_value.lineage.batch_ids)
        sha256s.update(actual_value.lineage.source_sha256s)
        sha256s.update(budget_value.lineage.source_sha256s)
        assumption_ids.extend((actual_driver.assumption_id, budget_driver.assumption_id))

        rate_delta = actual_driver.rate.amount - budget_driver.rate.amount
        rate_effect = rate_delta * actual_driver.quantity
        rate_total += rate_effect
        actual_quantity += actual_driver.quantity
        budget_quantity += budget_driver.quantity
        budget_amount += budget_driver.quantity * budget_driver.rate.amount
        actual_amount += actual_value.value.amount
        driver_actual_amount += actual_driver.quantity * actual_driver.rate.amount
        account_rows.append(
            MixAccount(
                account_code=account.code,
                account_name=account.name,
                sign_rule=account.effective_sign_rule.value,
                actual_quantity=actual_driver.quantity,
                budget_quantity=budget_driver.quantity,
                actual_rate=actual_driver.rate,
                budget_rate=budget_driver.rate,
                rate_effect=Money(rate_effect, snapshot.currency),
                mix_effect=None,
                assumption_ids=tuple(
                    sorted((actual_driver.assumption_id, budget_driver.assumption_id))
                ),
                lineage_row_ids=tuple(
                    sorted(actual_value.lineage.row_ids + budget_value.lineage.row_ids)
                ),
            )
        )

    total_variance = (
        Money(actual_amount - budget_amount, snapshot.currency) if not missing else None
    )
    missing_reason: str | None = None
    status = MixStatus.UNAVAILABLE
    weighted_rate: Money | None = None
    volume: Money | None = None
    mix: Money | None = None
    unexplained: Money | None = None
    completed: tuple[MixAccount, ...] = ()

    if missing:
        status = MixStatus.MISSING_DATA
        missing_reason = "missing_driver:" + ", ".join(missing)
    elif budget_quantity == 0:
        status = MixStatus.UNAVAILABLE
        missing_reason = "zero_budget_quantity"
    else:
        reference: Decimal | None
        try:
            with decimal.localcontext(MONEY_CONTEXT):
                reference = budget_amount / budget_quantity
        except (PrecisionError, decimal.Inexact, ZeroDivisionError):
            reference = None
        if reference is None:
            missing_reason = "non_exact_weighted_rate"
        else:
            weighted_rate = Money(reference, snapshot.currency)
            volume_amount = (actual_quantity - budget_quantity) * reference
            volume = Money(volume_amount, snapshot.currency)
            mix_total = Decimal(0)
            completed_rows: list[MixAccount] = []
            for row in account_rows:
                delta = row.actual_quantity - row.budget_quantity
                effect = delta * (row.budget_rate.amount - reference)
                mix_total += effect
                completed_rows.append(
                    MixAccount(
                        account_code=row.account_code,
                        account_name=row.account_name,
                        sign_rule=row.sign_rule,
                        actual_quantity=row.actual_quantity,
                        budget_quantity=row.budget_quantity,
                        actual_rate=row.actual_rate,
                        budget_rate=row.budget_rate,
                        rate_effect=row.rate_effect,
                        mix_effect=Money(effect, snapshot.currency),
                        assumption_ids=row.assumption_ids,
                        lineage_row_ids=row.lineage_row_ids,
                    )
                )
            mix = Money(mix_total, snapshot.currency)
            volume_from_drivers = Money(
                sum(
                    (
                        (row.actual_quantity - row.budget_quantity) * row.budget_rate.amount
                        for row in account_rows
                    ),
                    Decimal(0),
                ),
                snapshot.currency,
            )
            if volume + mix != volume_from_drivers:
                raise DataIntegrityError(
                    f"mix decomposition does not reconcile for {cell_key!r}: "
                    f"{volume} + {mix} != {volume_from_drivers}"
                )
            driver_amount = Money(driver_actual_amount, snapshot.currency)
            unexplained = Money(
                (actual_amount - budget_amount) - (rate_total + volume.amount + mix.amount),
                snapshot.currency,
            )
            if unexplained + Money(rate_total, snapshot.currency) + volume + mix != total_variance:
                raise DataIntegrityError(
                    f"mix identity does not reconcile for {cell_key!r}: "
                    f"{unexplained} + {rate_total} + {volume} + {mix} != {total_variance}"
                )
            ledger_amount = actual_amount - driver_amount.amount
            if ledger_amount and unexplained.amount != Decimal(ledger_amount):
                raise DataIntegrityError(
                    f"mix unexplained amount disagrees with the ledger/driver difference "
                    f"for {cell_key!r}"
                )
            status = MixStatus.COMPLETE
            completed = tuple(completed_rows)

    displayed_rows = completed if status is MixStatus.COMPLETE else tuple(account_rows)
    return MixAnalysis(
        cell_key=cell_key,
        metric_identity=identity,
        period_id=period,
        group=ordered,
        currency=snapshot.currency.code,
        actual_label=actual_dataset.label,
        comparison_label=comparison_dataset.label,
        comparison_basis=f"{actual_dataset.label}_vs_{comparison_dataset.label}",
        status=status,
        sign_rule=sign_rule.value,
        total_variance=total_variance,
        rate_variance=(
            Money(rate_total, snapshot.currency) if status is MixStatus.COMPLETE else None
        ),
        volume_variance=volume,
        mix_variance=mix,
        unexplained=unexplained,
        weighted_budget_rate=weighted_rate,
        actual_quantity=actual_quantity if not missing else None,
        budget_quantity=budget_quantity if not missing else None,
        rate_favourability=(
            _signed_impact(sign_rule, Money(rate_total, snapshot.currency)).value
            if status is MixStatus.COMPLETE
            else None
        ),
        volume_favourability=(
            _signed_impact(sign_rule, volume).value if volume is not None else None
        ),
        mix_favourability=(_signed_impact(sign_rule, mix).value if mix is not None else None),
        accounts=displayed_rows,
        missing_reason=missing_reason,
        formula="V = rate + volume + mix + unexplained",
        lineage_row_ids=tuple(sorted(rows)),
        lineage_batch_ids=tuple(sorted(batches)),
        lineage_source_sha256s=tuple(sorted(sha256s)),
        model_version=snapshot.model_version,
    )
