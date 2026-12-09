"""Monthly P&L articulation (PRD §7.3, M3, AC-3.1).

The kernel is the only producer of financial numbers (AGENTS.md rule 8).  It
derives the management P&L explicitly from the underlying accounts, never by
summing a mixed-sign column:

    Revenue - COGS = Gross Profit
    Gross Profit - Opex = Operating Result

Sign conventions (PRD §7.3, docs/FINANCIAL-MODEL.md §3):

* amounts are stored **signed by their economic direction**: revenue is
  positive and costs are positive in the account's own type;
* a derived subtotal is computed only when **all** its inputs are available;
  when an input is missing the subtotal is unavailable (``None``) with an
  explicit reason — missing data is never treated as a genuine zero;
* ``OTHER`` accounts are reported as informational lines and are excluded
  from the articulation above (owner assumption, documented in
  docs/FINANCIAL-MODEL.md §7);
* amounts are exact minor-unit values.  Because every kernel input is an
  integer count of minor units, presentation rounding is the identity here;
  the rounding boundary for sub-minor-unit values (drivers, ratios) is
  applied only at export (B7) and never mid-computation.

Every line carries its lineage: the import batches, the source row ids, the
source file digests and the model version the value was computed under.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.money import Money
from finagentos.domain.periods import Period
from finagentos.kernel.snapshot import AccountValue, Snapshot

__all__ = [
    "LineKind",
    "MissingReason",
    "PnlLine",
    "PnlStatement",
    "articulation_residual",
    "cost_of_goods_total",
    "operating_expenses_total",
    "pnl_lines",
    "revenue_total",
    "revenue_variance",
    "section_total",
]

LineageTriple = tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]

#: The ``YYYY-MM`` period a P&L statement covers; part of every cell key.
_REVENUE_TYPES: frozenset[AccountType] = frozenset({AccountType.REVENUE})
_COGS_TYPES: frozenset[AccountType] = frozenset({AccountType.COGS})
_OPEX_TYPES: frozenset[AccountType] = frozenset({AccountType.OPEX})


class LineKind(StrEnum):
    """Whether a P&L line is read from a dataset or derived by the kernel."""

    LEAF = "leaf"
    GROSS_PROFIT = "gross_profit"
    OPERATING_RESULT = "operating_result"

    def __str__(self) -> str:
        """Return the wire value of the kind."""
        return self.value


class MissingReason(StrEnum):
    """Why a financial value is unavailable rather than zero."""

    NO_ROWS = "no_rows"
    MISSING_INPUT = "missing_input"

    def __str__(self) -> str:
        """Return the wire value of the reason."""
        return self.value


@dataclass(frozen=True, slots=True)
class PnlLine:
    """One line of the monthly management P&L.

    ``actual`` and ``budget`` are exact, unrounded amounts (``Money``) or
    ``None`` when the value is unavailable — which is distinct from a
    genuine zero.  ``missing_reason`` states why the value is ``None``.
    """

    cell_key: str
    metric_identity: str
    account_id: str | None
    account_code: str | None
    account_name: str
    account_type: str
    sign_rule: str
    kind: LineKind
    period_id: str
    currency: str
    actual: Money | None
    budget: Money | None
    missing_reason: MissingReason | None
    formula: str
    lineage_batch_ids: tuple[str, ...]
    lineage_row_ids: tuple[str, ...]
    lineage_source_sha256s: tuple[str, ...]
    model_version: str


@dataclass(frozen=True, slots=True)
class PnlStatement:
    """A complete monthly P&L: leaf lines, derived subtotals, articulation."""

    period_id: str
    currency: str
    comparison_basis: str
    lines: tuple[PnlLine, ...]

    def line(self, account_code: str) -> PnlLine | None:
        """Return the line of one account, or ``None``."""
        for line in self.lines:
            if line.account_code == account_code:
                return line
        return None

    def gross_profit(self) -> PnlLine:
        """Return the gross-profit line."""
        for line in self.lines:
            if line.kind is LineKind.GROSS_PROFIT:
                return line
        raise AssertionError("a P&L statement always carries a gross-profit line")

    def operating_result(self) -> PnlLine:
        """Return the operating-result line."""
        for line in self.lines:
            if line.kind is LineKind.OPERATING_RESULT:
                return line
        raise AssertionError("a P&L statement always carries an operating-result line")


def _cell_key(kind: LineKind, account_code: str | None, period_id: str) -> str:
    """Return the stable cell key of a P&L line."""
    return f"{period_id}:{kind.value}:{account_code if account_code else 'operating_result'}"


def _metric_identity(kind: LineKind, account_code: str | None, period_id: str) -> str:
    """Return the metric identity of a P&L line."""
    return f"pnl:{kind.value}:{account_code if account_code else 'operating_result'}:{period_id}"


def _lineage_of(value: AccountValue | None) -> LineageTriple:
    """Return ``(batch_ids, row_ids, sha256s)`` of an aggregated value."""
    if value is None:
        return (), (), ()
    lineage = value.lineage
    return lineage.batch_ids, lineage.row_ids, lineage.source_sha256s


def _merge_lineage(
    *lineages: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]],
) -> tuple[
    tuple[str, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    """Merge several lineage triples into sorted, de-duplicated tuples."""
    batches: set[str] = set()
    rows: set[str] = set()
    sha256s: set[str] = set()
    for batch_ids, row_ids, sources in lineages:
        batches.update(batch_ids)
        rows.update(row_ids)
        sha256s.update(sources)
    return tuple(sorted(batches)), tuple(sorted(rows)), tuple(sorted(sha256s))


def _leaf_line(
    snapshot: Snapshot,
    account: Account,
    period_id: str,
    actual: AccountValue | None,
    budget: AccountValue | None,
    kind: LineKind = LineKind.LEAF,
) -> PnlLine:
    """Build one leaf P&L line from the two dataset views."""
    actual_value = actual.value if actual is not None else None
    budget_value = budget.value if budget is not None else None
    missing = None if actual is not None and budget is not None else MissingReason.NO_ROWS
    actual_batches, actual_rows, actual_sha256s = _lineage_of(actual)
    budget_batches, budget_rows, budget_sha256s = _lineage_of(budget)
    batches, rows, sha256s = _merge_lineage(
        (actual_batches, actual_rows, actual_sha256s),
        (budget_batches, budget_rows, budget_sha256s),
    )
    formula = "import rows (actual, budget)"
    return PnlLine(
        cell_key=_cell_key(kind, account.code, period_id),
        metric_identity=_metric_identity(kind, account.code, period_id),
        account_id=account.code,
        account_code=account.code,
        account_name=account.name,
        account_type=account.account_type.value,
        sign_rule=account.effective_sign_rule.value,
        kind=kind,
        period_id=period_id,
        currency=snapshot.currency.code,
        actual=actual_value,
        budget=budget_value,
        missing_reason=missing,
        formula=formula,
        lineage_batch_ids=batches,
        lineage_row_ids=rows,
        lineage_source_sha256s=sha256s,
        model_version=snapshot.model_version,
    )


def _subtotal_line(
    snapshot: Snapshot,
    period_id: str,
    kind: LineKind,
    name: str,
    account: Account | None,
    components: list[tuple[str, int, PnlLine]],
    missing_actual: list[str],
    missing_budget: list[str],
) -> PnlLine:
    """Build a derived subtotal line from its authoritative children.

    ``components`` is a list of ``(account_code, sign, line)``; the subtotal
    is ``sum(sign * value)``.  Each side is computed only when **every**
    component on that side is available; a missing component makes that side
    unavailable (missing data is never treated as zero).
    """
    actual: Money | None = None
    budget: Money | None = None
    if not missing_actual:
        for _code, sign, line in components:
            if line.actual is not None:
                actual = line.actual if actual is None else actual + (line.actual * sign)
    if not missing_budget:
        for _code, sign, line in components:
            if line.budget is not None:
                budget = line.budget if budget is None else budget + (line.budget * sign)
    reason = None if actual is not None and budget is not None else MissingReason.MISSING_INPUT
    batches, rows, sha256s = _merge_lineage(
        *[_lineage_of_child(line) for _code, _sign, line in components]
    )
    sign_rule = account.effective_sign_rule.value if account is not None else "profit_type"
    formula = " - ".join(f"{'+' if sign > 0 else '-'} {code}" for code, sign, _line in components)
    account_code = account.code if account is not None else None
    account_type = account.account_type.value if account is not None else "operating_result"
    return PnlLine(
        cell_key=_cell_key(kind, account_code, period_id),
        metric_identity=_metric_identity(kind, account_code, period_id),
        account_id=account_code,
        account_code=account_code,
        account_name=name,
        account_type=account_type,
        sign_rule=sign_rule,
        kind=kind,
        period_id=period_id,
        currency=snapshot.currency.code,
        actual=actual,
        budget=budget,
        missing_reason=reason,
        formula=formula,
        lineage_batch_ids=batches,
        lineage_row_ids=rows,
        lineage_source_sha256s=sha256s,
        model_version=snapshot.model_version,
    )


def _lineage_of_child(line: PnlLine) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Return the lineage triple of an existing P&L line."""
    return line.lineage_batch_ids, line.lineage_row_ids, line.lineage_source_sha256s


def pnl_lines(snapshot: Snapshot, period: str) -> PnlStatement:
    """Compute the monthly P&L for one period (ARCHITECTURE.md §7).

    The statement reads the ``actual`` dataset and the dataset named by the
    snapshot's comparison basis (by default the sole ``budget`` dataset).
    Derived subtotals — gross profit and the operating result — are computed
    from the authoritative leaf values and are unavailable when any input is
    unavailable.

    Raises:
        AmbiguousDatasetError: the comparison basis matches more than one
            dataset or no dataset at all.
    """
    period_id = period
    Period.from_key(period_id)
    actual_dataset = snapshot.basis(snapshot.actual_label)
    comparison_dataset = snapshot.basis(snapshot.comparison_basis)

    leaf_lines: list[PnlLine] = []
    revenue_lines: list[PnlLine] = []
    cogs_lines: list[PnlLine] = []
    opex_lines: list[PnlLine] = []
    other_lines: list[PnlLine] = []

    for account in snapshot.leaf_accounts():
        actual_value = snapshot.value(actual_dataset.label, account.code, period_id)
        budget_value = snapshot.value(comparison_dataset.label, account.code, period_id)
        line = _leaf_line(snapshot, account, period_id, actual_value, budget_value)
        leaf_lines.append(line)
        if account.account_type in _REVENUE_TYPES:
            revenue_lines.append(line)
        elif account.account_type in _COGS_TYPES:
            cogs_lines.append(line)
        elif account.account_type in _OPEX_TYPES:
            opex_lines.append(line)
        else:
            other_lines.append(line)

    # Gross profit: a derived account of the chart when declared, otherwise
    # the kernel synthesises the line.
    derived = snapshot.derived_accounts()
    gross_profit_account = next(
        (item for item in derived if item.account_type is AccountType.GROSS_PROFIT), None
    )
    gp_components = [(line.account_code or "", 1, line) for line in revenue_lines] + [
        (line.account_code or "", -1, line) for line in cogs_lines
    ]
    gp_missing_actual = [
        line.account_code or "" for line in revenue_lines + cogs_lines if line.actual is None
    ]
    gp_missing_budget = [
        line.account_code or "" for line in revenue_lines + cogs_lines if line.budget is None
    ]
    gross_profit = _subtotal_line(
        snapshot,
        period_id,
        LineKind.GROSS_PROFIT,
        gross_profit_account.name if gross_profit_account else "Gross profit",
        gross_profit_account,
        gp_components,
        gp_missing_actual,
        gp_missing_budget,
    )

    opex_missing_actual = [line.account_code or "" for line in opex_lines if line.actual is None]
    opex_missing_budget = [line.account_code or "" for line in opex_lines if line.budget is None]
    operating_result = _subtotal_line(
        snapshot,
        period_id,
        LineKind.OPERATING_RESULT,
        "Operating result",
        None,
        [
            (gross_profit.account_code or "gross_profit", 1, gross_profit),
            *[(line.account_code or "", -1, line) for line in opex_lines],
        ],
        gp_missing_actual + opex_missing_actual,
        gp_missing_budget + opex_missing_budget,
    )

    ordered = (
        [line for line in leaf_lines if line.account_type == AccountType.REVENUE.value]
        + [line for line in leaf_lines if line.account_type == AccountType.COGS.value]
        + [gross_profit]
        + [line for line in leaf_lines if line.account_type == AccountType.OPEX.value]
        + [operating_result]
        + other_lines
    )
    return PnlStatement(
        period_id=period_id,
        currency=snapshot.currency.code,
        comparison_basis=f"actual_vs_{comparison_dataset.label}",
        lines=tuple(ordered),
    )


def articulation_residual(statement: PnlStatement, side: str) -> Decimal | None:
    """Return the articulation error of one side of the statement.

    The P&L must articulate exactly (AC-3.1): ``Revenue - COGS = Gross
    Profit`` and ``Gross Profit - Opex = Operating Result``, so the residual

        Revenue - COGS - Opex - Operating Result

    is exactly ``0.00``.  ``OTHER`` lines are informational and are excluded
    from the articulation (owner assumption, docs/FINANCIAL-MODEL.md §7).
    When the operating result is unavailable (missing input) the articulation
    cannot be asserted and ``None`` is returned.

    Args:
        statement: the computed statement.
        side: ``"actual"`` or ``"budget"``.

    Raises:
        ValueError: the side name is not ``actual`` or ``budget``.
    """
    if side not in ("actual", "budget"):
        raise ValueError(f"side must be 'actual' or 'budget', got {side!r}")
    operating = statement.operating_result()
    operating_value = operating.actual if side == "actual" else operating.budget
    if operating_value is None:
        return None
    total = Decimal(0)
    for line in statement.lines:
        if line.kind is not LineKind.LEAF or line.account_type not in (
            AccountType.REVENUE.value,
            AccountType.COGS.value,
            AccountType.OPEX.value,
        ):
            continue
        value = line.actual if side == "actual" else line.budget
        if value is None:
            continue
        sign = (
            Decimal(-1)
            if line.account_type in (AccountType.COGS.value, AccountType.OPEX.value)
            else Decimal(1)
        )
        total += sign * value.amount
    return total - operating_value.amount


def revenue_variance(snapshot: Snapshot, statement: PnlStatement) -> Money | None:
    """Return the exact actual-minus-budget revenue variance, or ``None``.

    The variance is unavailable when either side's revenue total is
    unavailable; it is never substituted with zero.
    """
    actual = revenue_total(snapshot, statement, "actual")
    budget = revenue_total(snapshot, statement, "budget")
    if actual is None or budget is None:
        return None
    return Money(actual.amount - budget.amount, snapshot.currency)


def revenue_total(
    snapshot: Snapshot, statement: PnlStatement, side: str = "actual"
) -> Money | None:
    """Return the summed revenue of one statement side, exactly.

    Revenue is the sum of the leaf revenue lines on the requested side.  A
    missing leaf input makes the total unavailable — never zero — and an empty
    revenue chart is likewise unavailable rather than a fabricated zero.

    Args:
        snapshot: the snapshot the statement was computed from (its currency
            is the exact money currency).
        statement: the P&L statement of one period.
        side: ``"actual"`` or ``"budget"``.

    Raises:
        ValueError: the side name is not ``actual`` or ``budget``.
    """
    return section_total(snapshot, statement, AccountType.REVENUE, side)


def cost_of_goods_total(
    snapshot: Snapshot, statement: PnlStatement, side: str = "actual"
) -> Money | None:
    """Return the summed cost of goods sold of one statement side, exactly."""
    return section_total(snapshot, statement, AccountType.COGS, side)


def operating_expenses_total(
    snapshot: Snapshot, statement: PnlStatement, side: str = "actual"
) -> Money | None:
    """Return the summed operating expenses of one statement side, exactly."""
    return section_total(snapshot, statement, AccountType.OPEX, side)


def section_total(
    snapshot: Snapshot,
    statement: PnlStatement,
    account_type: AccountType,
    side: str = "actual",
) -> Money | None:
    """Return the exact sum of one account section on one statement side.

    The total is a *sum of leaf lines*, never a derived line.  It is
    unavailable (``None``) when any leaf on that side is unavailable — missing
    data is never treated as zero — and when the chart declares no leaf of the
    section at all.

    Args:
        snapshot: the snapshot the statement was computed from.
        statement: the P&L statement of one period.
        account_type: the leaf account type to sum.
        side: ``"actual"`` or ``"budget"``.

    Raises:
        ValueError: the side name is not ``actual`` or ``budget``, or the
            account type is a derived type rather than a leaf section.
    """
    if side not in ("actual", "budget"):
        raise ValueError(f"side must be 'actual' or 'budget', got {side!r}")
    if account_type not in (AccountType.REVENUE, AccountType.COGS, AccountType.OPEX):
        raise ValueError(f"{account_type!r} is not a leaf P&L section")
    total = Decimal(0)
    found = False
    for line in statement.lines:
        if line.kind is not LineKind.LEAF or line.account_type != account_type.value:
            continue
        value = line.actual if side == "actual" else line.budget
        if value is None:
            return None
        total += value.amount
        found = True
    return Money(total, snapshot.currency) if found else None
