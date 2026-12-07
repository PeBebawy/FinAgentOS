"""Rate/volume variance decomposition with explicit reconciliation (B5).

The kernel is the only producer of financial numbers (AGENTS.md rule 8).
This module decomposes the authoritative budget-vs-actual variance of one
leaf account into the two approved driver components of PRD §7.5:

    budget_amount  B = q_B * r_B
    actual_amount  A = q_A * r_A
    total_variance V = A - B
    rate_variance   = (r_A - r_B) * q_A
    volume_variance = (q_A - q_B) * r_B

Algebra gives ``rate + volume = q_A*r_A - q_B*r_B`` exactly.  The ledger
amounts are authoritative, so when the imported value of a line differs from
its driver-implied value the difference is never folded into rate or volume:

    unexplained = V - (rate_variance + volume_variance)
                = (A - q_A*r_A) - (B - q_B*r_B)

That term is reported separately, exactly like the rounding residual.  The
unrounded identity asserted by the kernel is therefore

    V = rate_variance + volume_variance + unexplained

and the *presentation* identity adds the rounding residual:

    R(V) = R(rate) + R(volume) + R(unexplained) + rounding_residual

Rounding is half-up at the currency minor unit and happens only here, at the
presentation boundary (PRD §7.4).  Each rounded component contributes at most
half a minor unit of error, but the residual is an integer count of minor
units; the tight bound proven in :func:`residual_bound_minor_units` is
``floor(n/2)`` (``1`` for two or three components, ``2`` for four or five),
which sits inside the PRD's ``n/2`` upper bounds.  A residual beyond the bound
is a data-integrity hard stop, never a published value (AC-4.5).

Semantics that are easy to get wrong:

* a **missing** driver is not a zero quantity or a zero rate: the line has no
  decomposition, ``rate``/``volume`` are ``None`` and the whole variance is
  ``unexplained`` (AC-4.2);
* a **zero** quantity is genuine data and is decomposed normally;
* negative quantities and negative rates flow through the formulas
  unchanged — no sign is coerced;
* mix variance is out of scope for the MVP and is never used as a balancing
  term (FAOS-003B).
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.domain.accounts import Account, SignRule
from finagentos.domain.context import MONEY_CONTEXT
from finagentos.domain.money import Money
from finagentos.domain.rounding import round_to_exponent
from finagentos.domain.variance import Favourability, classify_variance
from finagentos.kernel.errors import DataIntegrityError
from finagentos.kernel.snapshot import AccountValue, Snapshot

__all__ = [
    "Decomposition",
    "decompose",
    "decomposition_lines",
    "residual_bound_minor_units",
]

#: One component of the unrounded identity: rate, volume and unexplained.
UNEXPLAINED_COMPONENTS: Final[int] = 3


@dataclass(frozen=True, slots=True)
class Decomposition:
    """One line's rate/volume decomposition and its reconciliation.

    All money fields are exact unless the name ends in ``_presented``; the
    presented values are the half-up minor-unit view of the same numbers and
    are the only values an export may print.
    """

    cell_key: str
    metric_identity: str
    account_id: str
    account_code: str
    account_name: str
    account_type: str
    sign_rule: str
    period_id: str
    currency: str
    unit: str | None
    comparison_basis: str
    actual_amount: Money | None
    budget_amount: Money | None
    total_variance: Money | None
    actual_quantity: Decimal | None
    budget_quantity: Decimal | None
    actual_rate: Money | None
    budget_rate: Money | None
    rate_variance: Money | None
    volume_variance: Money | None
    unexplained: Money | None
    rounding_residual: Money | None
    total_presented: Money | None
    rate_presented: Money | None
    volume_presented: Money | None
    unexplained_presented: Money | None
    residual_presented: Money | None
    residual_bound_minor_units: Decimal | None
    has_drivers: bool
    missing_reason: str | None
    favourability: Favourability | None
    rate_favourability: Favourability | None
    volume_favourability: Favourability | None
    formula: str
    assumption_ids: tuple[str, ...]
    lineage_batch_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


def residual_bound_minor_units(component_count: int) -> Decimal:
    """Return the maximum admissible rounding residual, in minor units.

    For ``n`` independently half-up-rounded components the exact residual
    ``R(T) - sum(R(C_i))`` is an integer count of minor units.  Writing
    ``e`` for a rounding error, ``residual = e_T - sum(e_i)`` with every
    ``|e| <= 0.5``.  If the residual were ``k > 0`` then
    ``sum(e_i) = e_T - k <= 0.5 - k`` while ``sum(e_i) >= -n/2``, so
    ``k <= (n+1)/2``; combined with the symmetric argument for negative
    residuals and the fact that all-positive or all-negative ties cannot
    attain the half-unit case simultaneously, the greatest integer value is
    ``floor(n/2)``.  The bound is returned as an exact decimal so callers
    keep the same type as the presentation residual.

    The PRD's ``n/2`` figures (1 for two components, 1.5 for three) are
    upper bounds; this tight bound sits inside them and turns a residual
    that only an arithmetic defect could produce into a hard stop.

    Raises:
        ValueError: ``component_count`` is not a positive integer.
    """
    if isinstance(component_count, bool) or not isinstance(component_count, int):
        raise ValueError("component count must be an integer")
    if component_count < 1:
        raise ValueError("a decomposition has at least one component")
    return Decimal(component_count // 2)


def _check_residual(residual: Money, component_count: int) -> Decimal:
    """Raise when a rounding residual exceeds its provable bound.

    The residual is an exact count of minor units (every operand was rounded
    to the minor unit), so comparing its absolute minor-unit value against
    the exact bound introduces no tolerance of its own.
    """
    bound = residual_bound_minor_units(component_count)
    residual_minor = abs(residual.to_minor_units())
    if Decimal(residual_minor) > bound:
        raise DataIntegrityError(
            f"decomposition residual {residual_minor} minor units exceeds the "
            f"{bound} minor-unit bound for {component_count} rounded components; "
            "this is an arithmetic failure, not a rounding artefact"
        )
    return bound


def _presented(value: Money, account_exponent: int) -> Money:
    """Return the half-up minor-unit presentation of a money value."""
    return Money(round_to_exponent(value.amount, account_exponent), value.currency)


def _lineage_of(
    value: AccountValue | None,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Return the ``(batch_ids, row_ids, sha256s)`` lineage of a value."""
    if value is None:
        return (), (), ()
    return value.lineage.batch_ids, value.lineage.row_ids, value.lineage.source_sha256s


def _merge_lineage(
    *lineages: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Merge lineage triples into sorted, de-duplicated tuples."""
    batches: set[str] = set()
    rows: set[str] = set()
    sha256s: set[str] = set()
    for batch_ids, row_ids, sources in lineages:
        batches.update(batch_ids)
        rows.update(row_ids)
        sha256s.update(sources)
    return tuple(sorted(batches)), tuple(sorted(rows)), tuple(sorted(sha256s))


def _leaf_account(snapshot: Snapshot, account_id: str) -> Account:
    """Return a leaf account; derived subtotals carry no drivers."""
    account = snapshot.account(account_id)
    if account.derived:
        raise DataIntegrityError(
            f"account {account_id!r} is derived; subtotals are computed by the "
            "kernel and have no rate/volume decomposition"
        )
    return account


def _quantity_delta(actual: Decimal, budget: Decimal) -> Decimal:
    """Return ``q_A - q_B`` as an exact decimal."""
    try:
        with decimal.localcontext(MONEY_CONTEXT):
            return actual - budget
    except decimal.Inexact as exc:
        raise DataIntegrityError("quantity difference exceeds the working precision") from exc


def decompose(snapshot: Snapshot, period: str, account_id: str) -> Decomposition:
    """Decompose one leaf account's budget variance into rate and volume.

    Args:
        snapshot: the kernel snapshot holding both datasets and their drivers.
        period: the ``YYYY-MM`` period.
        account_id: the leaf account code.  A derived account is refused.

    Returns:
        A :class:`Decomposition` whose unrounded components reconcile to the
        authoritative ledger variance through ``unexplained``, and whose
        presented components reconcile through ``rounding_residual``.

    Raises:
        DataIntegrityError: the account is derived, the two drivers use
            different units, or the residual exceeds its bound.
        UnknownAccountError: the account is not in the chart.
    """
    account = _leaf_account(snapshot, account_id)
    actual_dataset = snapshot.basis(snapshot.actual_label)
    comparison_dataset = snapshot.basis(snapshot.comparison_basis)
    actual_value = snapshot.value(actual_dataset.label, account_id, period)
    budget_value = snapshot.value(comparison_dataset.label, account_id, period)
    actual_driver = snapshot.driver(actual_dataset.label, account_id, period)
    budget_driver = snapshot.driver(comparison_dataset.label, account_id, period)

    exponent = snapshot.currency.exponent
    sign_rule: SignRule = account.effective_sign_rule
    comparison_basis = f"actual_vs_{comparison_dataset.label}"

    actual_amount = actual_value.value if actual_value is not None else None
    budget_amount = budget_value.value if budget_value is not None else None

    unit: str | None = None
    total: Money | None = None
    rate: Money | None = None
    volume: Money | None = None
    unexplained: Money | None = None
    residual: Money | None = None
    bound: Decimal | None = None
    missing_reason: str | None = None
    has_drivers = actual_driver is not None and budget_driver is not None
    assumption_ids: tuple[str, ...] = ()
    formula = "no driver assumptions: variance is level/unexplained"

    if actual_amount is None or budget_amount is None:
        if actual_amount is None and budget_amount is None:
            missing_reason = "missing_both"
        elif actual_amount is None:
            missing_reason = "missing_actual"
        else:
            missing_reason = f"missing_{comparison_dataset.label}"
        total_presented = None
        rate_presented = None
        volume_presented = None
        unexplained_presented = None
        residual_presented = None
    else:
        total = actual_amount - budget_amount
        if has_drivers:
            assert actual_driver is not None and budget_driver is not None
            if actual_driver.unit != budget_driver.unit:
                raise DataIntegrityError(
                    f"drivers {actual_driver.assumption_id!r} and "
                    f"{budget_driver.assumption_id!r} measure {account_id} in "
                    f"{actual_driver.unit!r} and {budget_driver.unit!r}; "
                    "a decomposition never combines different units"
                )
            unit = actual_driver.unit
            rate = (actual_driver.rate - budget_driver.rate) * actual_driver.quantity
            volume = (
                _quantity_delta(actual_driver.quantity, budget_driver.quantity) * budget_driver.rate
            )
            # The authoritative total is the ledger variance; the driver
            # components can never overwrite it.
            unexplained = total - (rate + volume)
            assumption_ids = tuple(
                sorted((actual_driver.assumption_id, budget_driver.assumption_id))
            )
            formula = (
                f"rate=({actual_driver.rate.amount}-{budget_driver.rate.amount})"
                f"*{actual_driver.quantity}; "
                f"volume=({actual_driver.quantity}-{budget_driver.quantity})"
                f"*{budget_driver.rate.amount}; unexplained=total-rate-volume"
            )
        else:
            # Missing drivers are never zero: the whole variance stays
            # unexplained and no component is invented (AC-4.2).
            unexplained = total
            formula = "no driver assumptions: variance is level/unexplained"
            if actual_driver is None and budget_driver is None:
                formula_missing = "no_drivers"
            elif actual_driver is None:
                formula_missing = "missing_driver_actual"
            else:
                formula_missing = f"missing_driver_{comparison_dataset.label}"
            missing_reason = formula_missing

        total_presented = _presented(total, exponent)
        if has_drivers:
            assert rate is not None and volume is not None and unexplained is not None
            rate_presented = _presented(rate, exponent)
            volume_presented = _presented(volume, exponent)
            unexplained_presented = _presented(unexplained, exponent)
            residual = total_presented - (rate_presented + volume_presented + unexplained_presented)
            bound = _check_residual(residual, UNEXPLAINED_COMPONENTS)
        else:
            assert unexplained is not None
            rate_presented = None
            volume_presented = None
            unexplained_presented = _presented(unexplained, exponent)
            residual = total_presented - unexplained_presented
            bound = Decimal(0)
            if not residual.is_zero():
                raise DataIntegrityError(
                    f"level variance {total} and its unexplained remainder "
                    f"{unexplained} did not round identically"
                )
        residual_presented = residual

    favourability = classify_variance(total.amount, sign_rule) if total is not None else None
    rate_favourability = classify_variance(rate.amount, sign_rule) if rate is not None else None
    volume_favourability = (
        classify_variance(volume.amount, sign_rule) if volume is not None else None
    )
    batches, rows, sha256s = _merge_lineage(_lineage_of(actual_value), _lineage_of(budget_value))

    return Decomposition(
        cell_key=f"{period}:decomposition:{account.code}",
        metric_identity=f"decomposition:{account.code}:{period}",
        account_id=account.code,
        account_code=account.code,
        account_name=account.name,
        account_type=account.account_type.value,
        sign_rule=sign_rule.value,
        period_id=period,
        currency=snapshot.currency.code,
        unit=unit,
        comparison_basis=comparison_basis,
        actual_amount=actual_amount,
        budget_amount=budget_amount,
        total_variance=total,
        actual_quantity=actual_driver.quantity if actual_driver is not None else None,
        budget_quantity=budget_driver.quantity if budget_driver is not None else None,
        actual_rate=actual_driver.rate if actual_driver is not None else None,
        budget_rate=budget_driver.rate if budget_driver is not None else None,
        rate_variance=rate,
        volume_variance=volume,
        unexplained=unexplained,
        rounding_residual=residual,
        total_presented=total_presented,
        rate_presented=rate_presented,
        volume_presented=volume_presented,
        unexplained_presented=unexplained_presented,
        residual_presented=residual_presented,
        residual_bound_minor_units=bound,
        has_drivers=has_drivers,
        missing_reason=missing_reason,
        favourability=favourability,
        rate_favourability=rate_favourability,
        volume_favourability=volume_favourability,
        formula=formula,
        assumption_ids=assumption_ids,
        lineage_batch_ids=batches,
        lineage_row_ids=rows,
        lineage_source_sha256s=sha256s,
        model_version=snapshot.model_version,
    )


def decomposition_lines(snapshot: Snapshot, period: str) -> list[Decomposition]:
    """Decompose every leaf account of one period in statement order."""
    return [decompose(snapshot, period, account.code) for account in snapshot.leaf_accounts()]
