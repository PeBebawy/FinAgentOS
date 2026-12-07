"""Ranked contributions to a P&L line's budget variance (B5.2, AC-5.1-AC-5.5).

The kernel is the only producer of financial numbers (AGENTS.md rule 8).
This module answers one question: *which underlying accounts explain the
authoritative variance of a selected P&L line, and by how much?*

Grain and selection
-------------------

A contribution is one **leaf account's** signed impact on the selected line.
Derived subtotals are never contributions themselves: selecting gross profit
ranks its revenue and COGS leaves, and selecting the operating result ranks
its revenue, COGS and OPEX leaves.  A parent total and its children can
therefore never both appear, which would double-count the same money.

The signed impact preserves the economics of the selected line:

* a leaf selection uses the account's own ``actual - budget`` variance;
* gross profit uses ``+revenue`` and ``-COGS``;
* the operating result uses ``+revenue``, ``-COGS`` and ``-OPEX``.

Favourability is decided by :mod:`finagentos.domain.variance` from the
selected line's sign rule, never from the raw sign of a contribution.

Ranking, materiality and reconciliation
---------------------------------------

Contributions are ranked by **absolute signed impact** (descending), with the
documented deterministic tie-break ``absolute desc, account id asc, row id
asc`` (AC-5.3).  The row-id leg is the smallest source-row id behind the
account, so the order never depends on input or dictionary order.

The default materiality threshold follows PRD U-9::

    threshold = max(1 % of total absolute unfavourable variance, 1 minor unit)

applied to the unrounded contributions before top-N selection.  A
contribution whose absolute impact is **strictly below** the threshold is
aggregated into the single signed "other" row; it is never dropped
(AC-5.4).  The threshold is returned on the ranking so a report can print it.
Callers may pass an explicit ``materiality_threshold`` instead; the default
rate is an explicit argument, not a hidden global constant.

``top_n`` keeps the N largest material contributions; every remaining
material contribution is added to "other" as well.  "Other" is aggregated
from **unrounded** signed contributions and rounded once, so the presented
identity holds exactly::

    R(total) = sum(R(contributions)) + R(other) + rounding_residual

The rounding bound is ``floor(n/2)`` minor units for the ``n`` contributed
values actually rounded (top-N rows plus "other"), the tight integer bound
derived in :func:`~finagentos.kernel.decomposition.residual_bound_minor_units`.
Because kernel contributions are exact minor-unit amounts, the residual is
normally zero; it is still computed, bounded and reported rather than assumed.

Explicit states
---------------

* **Missing data**: if the selected line has no authoritative variance (one
  side absent), the ranking is empty with status ``missing_data`` and the
  P&L reason.  Missing is never treated as zero.
* **Zero variance**: an exactly zero authoritative variance has no
  favourable/unfavourable ranking (PRD §7.3, AC-3.3); the result is empty
  with status ``zero_variance`` and total zero.
* **Unavailable evidence**: a contribution keeps its numeric impact but
  reports ``evidence_status = "unavailable"`` when its source rows cannot be
  found in the selected datasets.  Drill-through never invents a row.

No causal explanation is produced here: the ranking states signed amounts,
not reasons.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from finagentos.domain.accounts import Account, AccountType, SignRule
from finagentos.domain.context import MONEY_CONTEXT
from finagentos.domain.currency import Currency
from finagentos.domain.money import Money
from finagentos.domain.rounding import round_to_exponent
from finagentos.domain.variance import Favourability, classify_variance
from finagentos.kernel.decomposition import residual_bound_minor_units
from finagentos.kernel.errors import DataIntegrityError
from finagentos.kernel.pnl import LineKind, pnl_lines
from finagentos.kernel.snapshot import KernelRow, Snapshot
from finagentos.kernel.variance import VarianceLine, variance_lines

__all__ = [
    "DEFAULT_MATERIALITY_RATE",
    "Contribution",
    "ContributionEvidence",
    "ContributionRanking",
    "RankingStatus",
    "contributions",
    "drill_through",
]

#: Default materiality rate from PRD U-9 (1 % of total absolute unfavourable
#: variance).  It is an explicit argument default so configuration can
#: override it without touching the calculation.
DEFAULT_MATERIALITY_RATE: Final[Decimal] = Decimal("0.01")

#: Synthetic line keys for the two derived subtotals when the chart does not
#: declare an account for them.
GROSS_PROFIT_KEY: Final[str] = "gross_profit"
OPERATING_RESULT_KEY: Final[str] = "operating_result"


class RankingStatus(StrEnum):
    """Whether a contribution ranking is computable and what it explains."""

    OK = "ok"
    ZERO_VARIANCE = "zero_variance"
    MISSING_DATA = "missing_data"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


@dataclass(frozen=True, slots=True)
class ContributionEvidence:
    """One source row behind a contribution (drill-through evidence).

    ``dimensions`` carries the source row's imported dimension values (e.g.
    cost centre, vendor) as sorted ``(name, value)`` pairs.  A dimension that
    was missing at import is absent; it is never replaced with an empty
    value.
    """

    dataset_label: str
    dataset_kind: str
    account_id: str
    period_id: str
    row_id: str
    batch_id: str
    source_sha256: str | None
    amount: Money
    dimensions: tuple[tuple[str, str], ...] = ()

    @property
    def dimension_map(self) -> dict[str, str]:
        """Return the available dimensions of this source row by name."""
        return dict(self.dimensions)


@dataclass(frozen=True, slots=True)
class Contribution:
    """One ranked contribution, or the aggregated signed "other" row.

    ``variance`` is the account's natural ``actual - budget`` amount;
    ``signed_contribution`` is its financial impact on the selected line.
    ``impact_sign`` records the mapping (``+1`` revenue, ``-1`` cost) so the
    signed amount can be read without reconstructing the P&L identity.
    """

    contribution_id: str
    rank: int | None
    is_other: bool
    account_id: str | None
    account_code: str | None
    account_name: str
    account_type: str
    sign_rule: str
    period_id: str
    currency: str
    impact_sign: int | None
    actual: Money | None
    budget: Money | None
    variance: Money | None
    signed_contribution: Money
    favourability: Favourability
    evidence: tuple[ContributionEvidence, ...]
    evidence_status: str
    reason: str | None

    @property
    def absolute_contribution(self) -> Money:
        """Return the absolute signed impact used for ranking and materiality."""
        return abs(self.signed_contribution)

    @property
    def sort_row_id(self) -> str:
        """Return the documented row-id tie-break value (smallest evidence row)."""
        if not self.evidence:
            return ""
        return min(item.row_id for item in self.evidence)


@dataclass(frozen=True, slots=True)
class ContributionRanking:
    """A reconciled ranked contribution table for one selected P&L line."""

    selected_account_id: str
    selected_account_name: str
    selected_line_kind: LineKind
    period_id: str
    currency: str
    comparison_basis: str
    status: RankingStatus
    missing_reason: str | None
    materiality_threshold: Money | None
    materiality_threshold_presented: Money | None
    materiality_rate: Decimal | None
    materiality_basis: Money | None
    top_n: int | None
    contributions: tuple[Contribution, ...]
    other: Contribution | None
    neutral_count: int
    total_variance: Money | None
    total_presented: Money | None
    sum_presented: Money | None
    rounding_residual: Money | None
    residual_bound_minor_units: Decimal | None
    lineage_batch_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str

    @property
    def rows(self) -> tuple[Contribution, ...]:
        """Return the ranked rows followed by the signed "other" row."""
        if self.other is None:
            return self.contributions
        return (*self.contributions, self.other)

    def drill_through(self, contribution_id: str) -> Contribution:
        """Return one row with its account, period, datasets and source rows.

        Raises:
            KeyError: no row of this ranking carries ``contribution_id``.
        """
        for row in self.rows:
            if row.contribution_id == contribution_id:
                return row
        raise KeyError(f"no contribution {contribution_id!r} in this ranking")


@dataclass(frozen=True, slots=True)
class _Selection:
    """Internal resolution of the selected line and its contributing leaves."""

    account_id: str
    name: str
    kind: LineKind
    sign_rule: SignRule
    line: VarianceLine
    accounts: tuple[Account, ...]


def _presented(value: Money, exponent: int) -> Money:
    """Return the half-up minor-unit presentation of a money value."""
    return Money(round_to_exponent(value.amount, exponent), value.currency)


def _signed_impact(account: Account, variance: Money, kind: LineKind) -> tuple[Money, int]:
    """Return ``(signed contribution, impact sign)`` for one leaf account."""
    if kind is LineKind.LEAF or account.account_type is AccountType.REVENUE:
        sign = 1
    elif account.account_type in (AccountType.COGS, AccountType.OPEX):
        sign = -1
    else:  # pragma: no cover - derived selections only contain revenue/COGS/OPEX
        raise DataIntegrityError(
            f"account {account.code!r} of type {account.account_type} has no "
            "defined impact on the selected subtotal"
        )
    return variance * sign, sign


def _underlying_accounts(snapshot: Snapshot, kind: LineKind) -> tuple[Account, ...]:
    """Return the leaf accounts that make up the selected line, in P&L order."""
    if kind is LineKind.LEAF:
        raise AssertionError("leaf selections resolve their single account directly")
    allowed = {AccountType.REVENUE, AccountType.COGS}
    if kind is LineKind.OPERATING_RESULT:
        allowed.add(AccountType.OPEX)
    return tuple(
        account
        for account in snapshot.leaf_accounts()
        if account.account_type in allowed and not account.derived
    )


def _variance_line(
    lines: list[VarianceLine], account_code: str | None, kind: LineKind
) -> VarianceLine:
    """Return one authoritative variance line."""
    for line in lines:
        if line.kind is kind and line.account_code == account_code:
            return line
    raise DataIntegrityError(
        f"the P&L holds no {kind.value} line for account {account_code!r}; "
        "the contribution ranking cannot reconcile to an authoritative variance"
    )


def _select(
    snapshot: Snapshot, period: str, account_id: str, lines: list[VarianceLine]
) -> _Selection:
    """Resolve a leaf account or a derived subtotal to its contributing leaves."""
    statement = pnl_lines(snapshot, period)
    if account_id in (GROSS_PROFIT_KEY, OPERATING_RESULT_KEY):
        kind = (
            LineKind.GROSS_PROFIT if account_id == GROSS_PROFIT_KEY else LineKind.OPERATING_RESULT
        )
        line = (
            statement.gross_profit()
            if kind is LineKind.GROSS_PROFIT
            else statement.operating_result()
        )
        variance_line = _variance_line(lines, line.account_code, kind)
        return _Selection(
            account_id=account_id,
            name=line.account_name,
            kind=kind,
            sign_rule=SignRule.PROFIT_TYPE,
            line=variance_line,
            accounts=_underlying_accounts(snapshot, kind),
        )

    account = snapshot.account(account_id)
    if account.derived:
        if account.account_type is AccountType.GROSS_PROFIT:
            line = statement.gross_profit()
            variance_line = _variance_line(lines, line.account_code, LineKind.GROSS_PROFIT)
            return _Selection(
                account_id=account.code,
                name=account.name,
                kind=LineKind.GROSS_PROFIT,
                sign_rule=SignRule.PROFIT_TYPE,
                line=variance_line,
                accounts=_underlying_accounts(snapshot, LineKind.GROSS_PROFIT),
            )
        raise DataIntegrityError(
            f"account {account.code!r} is derived but is not a gross-profit subtotal; "
            "the kernel has no contribution definition for it"
        )

    variance_line = _variance_line(lines, account.code, LineKind.LEAF)
    return _Selection(
        account_id=account.code,
        name=account.name,
        kind=LineKind.LEAF,
        sign_rule=account.effective_sign_rule,
        line=variance_line,
        accounts=(account,),
    )


def _evidence_for(
    snapshot: Snapshot, account_id: str, period_id: str
) -> tuple[tuple[ContributionEvidence, ...], str]:
    """Collect the source rows of one account from the selected datasets."""
    actual_label = snapshot.basis(snapshot.actual_label).label
    comparison_label = snapshot.basis(snapshot.comparison_basis).label
    evidence: list[ContributionEvidence] = []
    actual_rows = 0
    budget_rows = 0
    for label in (actual_label, comparison_label):
        dataset = snapshot.basis(label)
        for row in dataset.rows:
            if row.account_id != account_id or row.period_id != period_id:
                continue
            evidence.append(_evidence_row(dataset.label, dataset.kind, row, snapshot.currency))
            if label == actual_label:
                actual_rows += 1
            else:
                budget_rows += 1
    evidence.sort(key=lambda item: (item.dataset_label, item.row_id, item.batch_id))
    if actual_rows and budget_rows:
        status = "available"
    elif actual_rows or budget_rows:
        status = "partial"
    else:
        status = "unavailable"
    return tuple(evidence), status


def _evidence_row(
    label: str, kind: str, row: KernelRow, currency: Currency
) -> ContributionEvidence:
    """Build one evidence row from a kernel row."""
    return ContributionEvidence(
        dataset_label=label,
        dataset_kind=kind,
        account_id=row.account_id,
        period_id=row.period_id,
        row_id=row.row_id,
        batch_id=row.batch_id,
        source_sha256=row.source_sha256,
        amount=Money.from_minor_units(row.amount_minor, currency),
        dimensions=row.dimensions,
    )


def _contribution_id(period: str, selected: str, key: str) -> str:
    """Return a stable contribution id."""
    return f"{period}:contribution:{selected}:{key}"


def _validate_top_n(top_n: int | None) -> int | None:
    """Validate the top-N argument."""
    if top_n is None:
        return None
    if isinstance(top_n, bool) or not isinstance(top_n, int):
        raise ValueError("top_n must be an integer or None")
    if top_n < 0:
        raise ValueError("top_n must be zero or positive")
    return top_n


def _validate_rate(rate: object) -> Decimal:
    """Validate the materiality rate (an exact, non-negative decimal)."""
    if isinstance(rate, (bool, float)) or not isinstance(rate, Decimal):
        raise ValueError("materiality_rate must be an exact Decimal")
    if not rate.is_finite():
        raise ValueError("materiality_rate must be finite")
    if rate < 0:
        raise ValueError("materiality_rate must not be negative")
    return rate


def _validate_threshold(threshold: Money | None, currency: Currency) -> Money | None:
    """Validate an explicit materiality threshold."""
    if threshold is None:
        return None
    if not isinstance(threshold, Money):
        raise ValueError("materiality_threshold must be a Money amount")
    if threshold.currency != currency:
        raise ValueError("materiality_threshold must use the snapshot currency")
    if threshold.is_negative():
        raise ValueError("materiality_threshold must not be negative")
    return threshold


def _threshold(basis: Money, rate: Decimal, currency: Currency, explicit: Money | None) -> Money:
    """Return the materiality threshold: documented default or explicit override."""
    if explicit is not None:
        return explicit
    with decimal.localcontext(MONEY_CONTEXT):
        scaled = basis.amount * rate
    one_minor_unit = Money.from_minor_units(1, currency)
    amount = scaled if scaled >= one_minor_unit.amount else one_minor_unit.amount
    return Money(amount, currency)


def _other_row(
    *,
    period: str,
    selected: str,
    currency: Currency,
    sign_rule: SignRule,
    grouped: list[Contribution],
) -> Contribution:
    """Aggregate grouped contributions into the signed "other" row."""
    zero = Money.zero(currency)
    if grouped:
        amount = grouped[0].signed_contribution
        for item in grouped[1:]:
            amount = amount + item.signed_contribution
    else:
        amount = zero
    evidence: list[ContributionEvidence] = []
    for item in grouped:
        evidence.extend(item.evidence)
    evidence.sort(key=lambda entry: (entry.dataset_label, entry.row_id, entry.batch_id))
    if not grouped:
        status = "not_applicable"
    elif evidence:
        status = "available"
    else:
        status = "unavailable"
    return Contribution(
        contribution_id=_contribution_id(period, selected, "other"),
        rank=None,
        is_other=True,
        account_id=None,
        account_code=None,
        account_name="Other (below materiality / beyond top N)",
        account_type="other",
        sign_rule=sign_rule.value,
        period_id=period,
        currency=currency.code,
        impact_sign=None,
        actual=None,
        budget=None,
        variance=amount,
        signed_contribution=amount,
        favourability=classify_variance(amount.amount, sign_rule),
        evidence=tuple(evidence),
        evidence_status=status,
        reason="aggregate_materiality_or_top_n",
    )


def contributions(
    snapshot: Snapshot,
    period: str,
    account_id: str,
    *,
    top_n: int | None = None,
    materiality_threshold: Money | None = None,
    materiality_rate: Decimal = DEFAULT_MATERIALITY_RATE,
) -> ContributionRanking:
    """Rank the underlying accounts' contributions to a line's variance.

    Args:
        snapshot: the kernel snapshot holding both datasets.
        period: the ``YYYY-MM`` period.
        account_id: a leaf account code, a declared gross-profit account code,
            or the synthetic key ``"gross_profit"`` / ``"operating_result"``.
        top_n: keep at most this many material contributions; the rest join
            the signed "other" row.  ``None`` keeps every material row.
        materiality_threshold: explicit absolute threshold in the snapshot
            currency.  When omitted, PRD U-9's default is used.
        materiality_rate: default threshold rate (1 %).  Ignored when an
            explicit threshold is supplied.

    Returns:
        A reconciled :class:`ContributionRanking`.

    Raises:
        UnknownAccountError: the account is not in the chart.
        DataIntegrityError: a derived subtotal is selected without a defined
            composition, or the contributions do not reconcile to the
            authoritative variance.
        ValueError: ``top_n``, the rate or the explicit threshold is invalid.
    """
    top_n = _validate_top_n(top_n)
    rate = _validate_rate(materiality_rate)
    explicit = _validate_threshold(materiality_threshold, snapshot.currency)
    lines = variance_lines(snapshot, period)
    selection = _select(snapshot, period, account_id, lines)
    total = selection.line.variance
    exponent = snapshot.currency.exponent

    if total is None:
        return _empty_ranking(
            snapshot,
            selection,
            RankingStatus.MISSING_DATA,
            selection.line.missing_reason,
            top_n,
            explicit,
            rate,
        )
    if total.is_zero():
        return _empty_ranking(
            snapshot,
            selection,
            RankingStatus.ZERO_VARIANCE,
            "zero_variance",
            top_n,
            explicit,
            rate,
        )

    ranked_rows: list[Contribution] = []
    for account in selection.accounts:
        actual_value = snapshot.value(
            snapshot.basis(snapshot.actual_label).label, account.code, period
        )
        budget_value = snapshot.value(
            snapshot.basis(snapshot.comparison_basis).label, account.code, period
        )
        if actual_value is None or budget_value is None:
            raise DataIntegrityError(
                f"account {account.code!r} has no authoritative variance while "
                f"{selection.account_id!r} has one; refusing to rank partial data"
            )
        variance = actual_value.value - budget_value.value
        signed, sign = _signed_impact(account, variance, selection.kind)
        evidence, evidence_status = _evidence_for(snapshot, account.code, period)
        ranked_rows.append(
            Contribution(
                contribution_id=_contribution_id(period, selection.account_id, account.code),
                rank=None,
                is_other=False,
                account_id=account.code,
                account_code=account.code,
                account_name=account.name,
                account_type=account.account_type.value,
                sign_rule=account.effective_sign_rule.value,
                period_id=period,
                currency=snapshot.currency.code,
                impact_sign=sign,
                actual=actual_value.value,
                budget=budget_value.value,
                variance=variance,
                signed_contribution=signed,
                favourability=classify_variance(signed.amount, selection.sign_rule),
                evidence=evidence,
                evidence_status=evidence_status,
                reason=None,
            )
        )

    _assert_reconciles(ranked_rows, total, selection.account_id)

    neutral = [row for row in ranked_rows if row.signed_contribution.is_zero()]
    active = [row for row in ranked_rows if not row.signed_contribution.is_zero()]
    basis = _materiality_basis(active, selection.sign_rule, snapshot.currency)
    threshold = _threshold(basis, rate, snapshot.currency, explicit)

    material: list[Contribution] = []
    below: list[Contribution] = []
    for row in active:
        if row.absolute_contribution < threshold:
            below.append(row)
        else:
            material.append(row)

    material.sort(
        key=lambda item: (
            -item.absolute_contribution.amount,
            item.account_id or "",
            item.sort_row_id,
        )
    )
    if top_n is None:
        top = material
        overflow: list[Contribution] = []
    else:
        top = material[:top_n]
        overflow = material[top_n:]
    grouped = [*below, *overflow]

    ranked: list[Contribution] = []
    for index, row in enumerate(top, start=1):
        ranked.append(_replace_rank(row, index))

    other = _other_row(
        period=period,
        selected=selection.account_id,
        currency=snapshot.currency,
        sign_rule=selection.sign_rule,
        grouped=grouped,
    )
    total_presented = _presented(total, exponent)
    sum_presented = _presented(other.signed_contribution, exponent)
    for row in ranked:
        sum_presented = sum_presented + _presented(row.signed_contribution, exponent)
    residual = total_presented - sum_presented
    bound = residual_bound_minor_units(len(ranked) + 1)
    _check_residual(residual, bound)

    return ContributionRanking(
        selected_account_id=selection.account_id,
        selected_account_name=selection.name,
        selected_line_kind=selection.kind,
        period_id=period,
        currency=snapshot.currency.code,
        comparison_basis=selection.line.comparison_basis,
        status=RankingStatus.OK,
        missing_reason=None,
        materiality_threshold=threshold,
        materiality_threshold_presented=_presented(threshold, exponent),
        materiality_rate=None if explicit is not None else rate,
        materiality_basis=basis,
        top_n=top_n,
        contributions=tuple(ranked),
        other=other,
        neutral_count=len(neutral),
        total_variance=total,
        total_presented=total_presented,
        sum_presented=sum_presented,
        rounding_residual=residual,
        residual_bound_minor_units=bound,
        lineage_batch_ids=selection.line.lineage_batch_ids,
        lineage_row_ids=selection.line.lineage_row_ids,
        lineage_source_sha256s=selection.line.lineage_source_sha256s,
        model_version=snapshot.model_version,
    )


def _empty_ranking(
    snapshot: Snapshot,
    selection: _Selection,
    status: RankingStatus,
    reason: str | None,
    top_n: int | None,
    explicit: Money | None,
    rate: Decimal,
) -> ContributionRanking:
    """Return an explicit empty ranking for missing or zero variance."""
    total = selection.line.variance
    total_presented = _presented(total, snapshot.currency.exponent) if total is not None else None
    return ContributionRanking(
        selected_account_id=selection.account_id,
        selected_account_name=selection.name,
        selected_line_kind=selection.kind,
        period_id=selection.line.period_id,
        currency=snapshot.currency.code,
        comparison_basis=selection.line.comparison_basis,
        status=status,
        missing_reason=reason,
        materiality_threshold=explicit,
        materiality_threshold_presented=(
            _presented(explicit, snapshot.currency.exponent) if explicit is not None else None
        ),
        materiality_rate=None if explicit is not None else rate,
        materiality_basis=None,
        top_n=top_n,
        contributions=(),
        other=None,
        neutral_count=0,
        total_variance=total,
        total_presented=total_presented,
        sum_presented=total_presented,
        rounding_residual=None,
        residual_bound_minor_units=None,
        lineage_batch_ids=selection.line.lineage_batch_ids,
        lineage_row_ids=selection.line.lineage_row_ids,
        lineage_source_sha256s=selection.line.lineage_source_sha256s,
        model_version=snapshot.model_version,
    )


def _replace_rank(row: Contribution, rank: int) -> Contribution:
    """Return ``row`` with its rank set (the dataclass is frozen)."""
    return Contribution(
        contribution_id=row.contribution_id,
        rank=rank,
        is_other=row.is_other,
        account_id=row.account_id,
        account_code=row.account_code,
        account_name=row.account_name,
        account_type=row.account_type,
        sign_rule=row.sign_rule,
        period_id=row.period_id,
        currency=row.currency,
        impact_sign=row.impact_sign,
        actual=row.actual,
        budget=row.budget,
        variance=row.variance,
        signed_contribution=row.signed_contribution,
        favourability=row.favourability,
        evidence=row.evidence,
        evidence_status=row.evidence_status,
        reason=row.reason,
    )


def _materiality_basis(rows: list[Contribution], sign_rule: SignRule, currency: Currency) -> Money:
    """Return the total absolute unfavourable variance (PRD U-9 basis)."""
    total: Money | None = None
    for row in rows:
        label = classify_variance(row.signed_contribution.amount, sign_rule)
        if label is not Favourability.UNFAVOURABLE:
            continue
        value = row.absolute_contribution
        total = value if total is None else total + value
    if total is None:
        return Money.zero(currency)
    return total


def _assert_reconciles(rows: list[Contribution], total: Money, selected: str) -> None:
    """Refuse to publish contributions that do not sum to the authoritative variance."""
    running = rows[0].signed_contribution if rows else Money.zero(total.currency)
    for row in rows[1:]:
        running = running + row.signed_contribution
    if running != total:
        raise DataIntegrityError(
            f"contributions to {selected!r} sum to {running} but the authoritative "
            f"variance is {total}; refusing to publish an unreconciled ranking"
        )


def _check_residual(residual: Money, bound: Decimal) -> None:
    """Raise when the presented rounding residual exceeds its provable bound."""
    residual_minor = abs(residual.to_minor_units())
    if Decimal(residual_minor) > bound:
        raise DataIntegrityError(
            f"contribution residual {residual_minor} minor units exceeds the "
            f"{bound} minor-unit bound; this is an arithmetic failure, not a "
            "rounding artefact"
        )


def drill_through(ranking: ContributionRanking, contribution_id: str) -> Contribution:
    """Return the account, period, datasets and source rows of one contribution."""
    return ranking.drill_through(contribution_id)
