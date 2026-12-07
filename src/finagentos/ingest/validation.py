"""Row normalisation and validation (AC-2.4, AC-2.5).

A source row is first *normalised* — its account, period, amount and
currency cells are parsed under the mapping's explicit rules — and then
*validated* against the workspace: the chart of accounts, the calendar
horizon, the single workspace currency and the amount's minor-unit
precision.

Blocking findings stop the import (AC-2.4); recoverable anomalies such as
an extreme amount are accepted with a warning (AC-2.5).  Missing values are
never zero: an empty amount cell is a blocking ``amount_missing`` finding,
and a zero that is genuinely written is a genuine zero.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from typing import Final

from finagentos.domain.currency import Currency
from finagentos.domain.errors import PrecisionError
from finagentos.domain.precision import require_currency_precision
from finagentos.ingest.mapping import MappingSpec
from finagentos.ingest.materiality import (
    MATERIALITY_FACTOR,
    MIN_MEDIAN_SAMPLE,
    NO_HISTORY,
    MedianProvider,
)
from finagentos.ingest.parsing import MISSING, Missing, parse_amount, parse_period_text
from finagentos.ingest.report import Finding, ReasonCode
from finagentos.ingest.sources import SourceRow

__all__ = [
    "MATERIALITY_FACTOR",
    "MIN_MEDIAN_SAMPLE",
    "ParsedRow",
    "RowOutcome",
    "WorkspaceFacts",
    "amount_to_minor",
    "normalize_row",
    "validate_rows",
]

#: Largest absolute minor-unit amount storable (the writer re-checks the
#: int64 range at write time; this keeps the report deterministic).
_INT64_MIN: Final[int] = -(2**63)
_INT64_MAX: Final[int] = 2**63 - 1


@dataclasses.dataclass(frozen=True, slots=True)
class WorkspaceFacts:
    """The workspace facts an import is validated against.

    Args:
        account_ids: map of account code to stored account id.
        derived_codes: account codes that are derived subtotals; rows booked
            against them are refused (the kernel computes them itself).
        currency: the workspace's single currency.
        period_ids: the ``YYYY-MM`` keys registered in the workspace — the
            model horizon.  A period outside it is blocked (AC-2.4).
    """

    account_ids: dict[str, str]
    derived_codes: frozenset[str]
    currency: Currency
    period_ids: frozenset[str]


@dataclasses.dataclass(frozen=True, slots=True)
class ParsedRow:
    """One source row after normalisation, before workspace validation.

    ``amount`` is the exact parsed decimal, or the ``MISSING`` sentinel
    when the cell is empty.  ``findings`` carries the findings found during
    normalisation (unparseable amounts, precision, missing required fields,
    formula cells, float conversions).
    """

    source: SourceRow
    row_id: str
    account_text: str
    period_text: str
    amount: Decimal | Missing
    currency_text: str
    description: str | None
    findings: tuple[Finding, ...]
    dimensions: tuple[tuple[str, str], ...] = ()
    monthly_key: str | None = None

    @property
    def blocked(self) -> bool:
        """Whether normalisation itself already blocked this row."""
        return any(finding.blocking for finding in self.findings)


@dataclasses.dataclass(frozen=True, slots=True)
class RowOutcome:
    """The immutable disposition of one source row after validation.

    ``amount_minor`` is the exact minor-unit amount once the row is
    accepted; it is ``None`` while the row carries a blocking finding or an
    annual amount that has not yet been phased.
    """

    row: ParsedRow
    findings: tuple[Finding, ...]
    status: str
    amount_minor: int | None = None

    @property
    def blocked(self) -> bool:
        """Whether the row is blocked."""
        return self.status == "blocked"

    def replace(
        self,
        *,
        findings: tuple[Finding, ...] | None = None,
        status: str | None = None,
        amount_minor: int | None = None,
    ) -> RowOutcome:
        """Return a copy of the outcome with the given fields replaced."""
        return RowOutcome(
            row=self.row,
            findings=self.findings if findings is None else findings,
            status=self.status if status is None else status,
            amount_minor=self.amount_minor if amount_minor is None else amount_minor,
        )


def normalize_row(
    source: SourceRow,
    mapping: MappingSpec,
    *,
    workspace_currency: Currency,
) -> ParsedRow:
    """Normalise one raw source row under the mapping's explicit rules.

    The workspace currency is used here only to know the minor-unit
    precision an amount must carry; the *comparison* against the row's own
    currency happens in :func:`validate_rows`.
    """
    columns = mapping.columns
    cells = source.cells
    findings: list[Finding] = []

    for name in sorted(source.float_cells):
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.FLOAT_CELL,
                blocking=False,
                message=f"cell {name!r} arrived as a binary float and was converted "
                "on its shortest-repr decimal boundary",
            )
        )
    for name in sorted(source.formula_cells):
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.FORMULA_CELL,
                blocking=True,
                message=f"cell {name!r} holds a formula; formulas are never "
                "evaluated and formula-based financial inputs are refused",
            )
        )

    for name in sorted(source.lossy_float_cells):
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.AMOUNT_PRECISION,
                blocking=True,
                message=f"cell {name!r} arrived as a binary float whose source "
                "digits cannot be recovered exactly; refusing rather than "
                "silently rounding",
            )
        )

    account_text = cells.get(columns.account, "")
    period_text = cells.get(columns.period, "")
    amount_text = cells.get(columns.amount, "")
    currency_text = cells.get(columns.currency, "")
    explicit_row_id = (cells.get(columns.row_id, "") if columns.row_id else "").strip()
    description = (
        cells.get(columns.description, "").strip() if columns.description else ""
    ) or None

    if explicit_row_id == "" and columns.row_id is not None:
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.REQUIRED_FIELD_MISSING,
                blocking=True,
                message=f"row_id column {columns.row_id!r} is empty",
            )
        )
    row_id = explicit_row_id if explicit_row_id else f"row-{source.row_index}"
    if account_text.strip() == "":
        findings.append(_missing_field(source.row_index, "account"))
    if currency_text.strip() == "":
        findings.append(_missing_field(source.row_index, "currency"))

    amount: Decimal | Missing = MISSING
    try:
        amount = parse_amount(
            amount_text,
            decimal_separator=mapping.decimal_separator,
            thousands_separator=mapping.thousands_separator,
        )
        if not isinstance(amount, Missing):
            require_currency_precision(amount, workspace_currency)
        else:
            findings.append(
                Finding(
                    row_index=source.row_index,
                    row_id=None,
                    reason=ReasonCode.AMOUNT_MISSING,
                    blocking=True,
                    message="the amount cell is empty; a missing value is never treated as zero",
                )
            )
    except PrecisionError as error:
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.AMOUNT_PRECISION,
                blocking=True,
                message=str(error),
            )
        )
        amount = MISSING
    except ValueError as error:
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.AMOUNT_UNPARSEABLE,
                blocking=True,
                message=str(error),
            )
        )
        amount = MISSING

    monthly_key: str | None = None
    try:
        period = parse_period_text(period_text, period_format=mapping.period_format)
    except ValueError as error:
        findings.append(
            Finding(
                row_index=source.row_index,
                row_id=None,
                reason=ReasonCode.UNKNOWN_PERIOD,
                blocking=True,
                message=str(error),
            )
        )
    else:
        if mapping.period_format == "YYYY-MM" and not isinstance(period, Missing):
            monthly_key = period.key

    return ParsedRow(
        source=source,
        row_id=row_id,
        account_text=account_text,
        period_text=period_text,
        amount=amount,
        currency_text=currency_text,
        description=description,
        findings=tuple(findings),
        dimensions=_row_dimensions(cells, mapping),
        monthly_key=monthly_key,
    )


def _row_dimensions(cells: dict[str, str], mapping: MappingSpec) -> tuple[tuple[str, str], ...]:
    """Return a row's available dimensions as sorted ``(name, value)`` pairs.

    A dimension whose cell is empty or whitespace only is **missing** and is
    omitted entirely — never stored as an empty string, so a consumer can
    tell "not provided" apart from "provided as blank".  Every value is a
    string taken verbatim from the source cell (apart from surrounding
    whitespace), so a text identifier such as ``00042`` keeps its leading
    zeros; the value is never parsed as a number.
    """
    pairs: list[tuple[str, str]] = []
    for name, header in mapping.dimensions:
        text = cells.get(header, "")
        value = text.strip()
        if value:
            pairs.append((name, value))
    return tuple(pairs)


def validate_rows(
    parsed: list[ParsedRow],
    facts: WorkspaceFacts,
    *,
    medians: MedianProvider | None = None,
) -> list[RowOutcome]:
    """Validate normalised rows against the workspace; return per-row outcomes.

    Every row gets exactly one outcome (AC-2.6); blocking findings leave the
    outcome as ``blocked`` so the pipeline refuses to commit anything.

    Args:
        parsed: the normalised rows.
        facts: the workspace facts the import is validated against.
        medians: the historical trailing 12-month median provider (AC-2.5).
            ``None`` or a provider returning ``None`` for an account means
            insufficient history: the materiality check is skipped for that
            row rather than guessed.
    """
    outcomes: list[RowOutcome] = []
    seen_row_ids: dict[str, int] = {}
    period_keys: list[str | None] = []
    for parsed_row in parsed:
        findings = list(parsed_row.findings)
        row_id = parsed_row.row_id
        if row_id in seen_row_ids:
            findings.append(
                Finding(
                    row_index=parsed_row.source.row_index,
                    row_id=row_id,
                    reason=ReasonCode.DUPLICATE_ROW_ID,
                    blocking=True,
                    message=f"row id {row_id!r} already appeared at row "
                    f"{seen_row_ids[row_id]} of the same source",
                )
            )
        else:
            seen_row_ids[row_id] = parsed_row.source.row_index

        account_code = parsed_row.account_text.strip()
        if account_code and account_code not in facts.account_ids:
            findings.append(
                Finding(
                    row_index=parsed_row.source.row_index,
                    row_id=row_id,
                    reason=ReasonCode.UNKNOWN_ACCOUNT,
                    blocking=True,
                    message=f"account {account_code!r} is not in the chart of accounts",
                )
            )
        elif account_code in facts.derived_codes:
            findings.append(
                Finding(
                    row_index=parsed_row.source.row_index,
                    row_id=row_id,
                    reason=ReasonCode.DERIVED_ACCOUNT,
                    blocking=True,
                    message=f"account {account_code!r} is a derived subtotal; "
                    "the kernel computes it and entered values are refused",
                )
            )

        period_key = parsed_row.monthly_key
        period_keys.append(period_key)
        if period_key is not None and period_key not in facts.period_ids:
            findings.append(
                Finding(
                    row_index=parsed_row.source.row_index,
                    row_id=row_id,
                    reason=ReasonCode.UNKNOWN_PERIOD,
                    blocking=True,
                    message=f"period {period_key!r} is outside the model horizon "
                    f"({len(facts.period_ids)} registered periods)",
                )
            )

        currency_text = parsed_row.currency_text.strip()
        if currency_text and currency_text != facts.currency.code:
            findings.append(
                Finding(
                    row_index=parsed_row.source.row_index,
                    row_id=row_id,
                    reason=ReasonCode.CURRENCY_MISMATCH,
                    blocking=True,
                    message=f"row currency {currency_text!r} differs from the "
                    f"workspace currency {facts.currency.code!r}",
                )
            )

        blocking = any(finding.blocking for finding in findings)
        amount_minor: int | None = None
        if not blocking and not isinstance(parsed_row.amount, Missing):
            amount_minor = amount_to_minor(parsed_row.amount, facts.currency)
        outcomes.append(
            RowOutcome(
                row=parsed_row,
                findings=tuple(findings),
                status="blocked" if blocking else "accepted",
                amount_minor=amount_minor,
            )
        )

    outcomes = _apply_materiality_warnings(outcomes, medians, period_keys)
    return [
        outcome.replace(status="warning")
        if outcome.status == "accepted" and any(not f.blocking for f in outcome.findings)
        else outcome
        for outcome in outcomes
    ]


def _apply_materiality_warnings(
    outcomes: list[RowOutcome],
    medians: MedianProvider | None,
    period_keys: list[str | None],
) -> list[RowOutcome]:
    """Warn when an accepted amount exceeds 10x the trailing median (AC-2.5).

    The median is the **trailing 12-month median for the account** over
    import history from earlier batches (PRD §7.6, U-10) — never the file
    being imported, which would introduce look-ahead bias.  With
    insufficient history (fewer than :data:`MIN_MEDIAN_SAMPLE` amounts in
    the window) or a zero median the check is skipped rather than guessed.

    ``period_keys`` carries the monthly period key of each outcome, parsed
    once by :func:`validate_rows` (``None`` for annual rows).
    """
    provider = medians if medians is not None else NO_HISTORY
    result: list[RowOutcome] = []
    for outcome, period_key in zip(outcomes, period_keys, strict=True):
        if outcome.amount_minor is None or outcome.status != "accepted":
            result.append(outcome)
            continue
        code = outcome.row.account_text.strip()
        if period_key is None:
            result.append(outcome)  # annual rows: the expanded months are checked after phasing
            continue
        median = provider.median(code, period_key)
        if median is None:
            result.append(outcome)
            continue
        if abs(Decimal(outcome.amount_minor)) > MATERIALITY_FACTOR * abs(median):
            outcome = outcome.replace(
                findings=(
                    *outcome.findings,
                    Finding(
                        row_index=outcome.row.source.row_index,
                        row_id=outcome.row.row_id,
                        reason=ReasonCode.EXTREME_AMOUNT,
                        blocking=False,
                        message=f"amount {outcome.amount_minor} exceeds "
                        f"{MATERIALITY_FACTOR}x the median {median} of account {code!r}",
                    ),
                ),
                status="warning",
            )
        result.append(outcome)
    return result


def _missing_field(row_index: int, field: str) -> Finding:
    """Return a blocking finding for an empty required field."""
    return Finding(
        row_index=row_index,
        row_id=None,
        reason=ReasonCode.REQUIRED_FIELD_MISSING,
        blocking=True,
        message=f"required field {field!r} is empty",
    )


def amount_to_minor(value: Decimal, currency: Currency) -> int:
    """Convert an exact decimal amount to integer minor units.

    Raises:
        PrecisionError: the value carries more precision than the currency's
            minor unit (never rounded, AGENTS.md rule 9).
        OverflowError: the value does not fit the 64-bit storage range.
    """
    require_currency_precision(value, currency)
    scaled = value.scaleb(currency.exponent)
    minor = int(scaled)
    if not _INT64_MIN <= minor <= _INT64_MAX:
        raise OverflowError(f"amount {value} does not fit the 64-bit minor-unit range")
    return minor
