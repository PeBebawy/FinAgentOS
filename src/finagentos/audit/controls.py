"""B15 deterministic financial controls over an authoritative snapshot.

A control is a documented, reproducible check.  It reports a **measured
exception** (a failed arithmetic or evidence rule), a **heuristic warning**
(a threshold-based signal that deserves review), or **unavailable** (the
inputs the rule needs are missing).  It never reports fraud, legality or an
assurance opinion: a failed control is not wrongdoing and a passed control is
not proof that the financial information is correct.

Every finding carries a stable id derived from the control version, the
snapshot digest, the period, the account, the observed and expected values and
the evidence row ids.  Re-running the same control over the same snapshot
therefore produces the same finding ids; changing any input changes them.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from finagentos.domain.accounts import AccountType
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.money import Money
from finagentos.domain.periods import Period
from finagentos.domain.serialization import canonical_json
from finagentos.kernel.digest import state_digest
from finagentos.kernel.pnl import LineKind, articulation_residual, pnl_lines
from finagentos.kernel.snapshot import KernelRow, Snapshot

__all__ = [
    "CONTROL_DEFINITIONS",
    "AuditControlResult",
    "AuditFinding",
    "AuditReport",
    "ControlDefinition",
    "ControlStatus",
    "FindingClass",
    "run_controls",
]

#: Trailing window used by the unexpected-movement control (PRD U-10 context).
_MOVEMENT_WINDOW: Final[int] = 12
#: Minimum number of prior observations before the movement rule is evaluable.
_MIN_HISTORY: Final[int] = 3
#: Default multiple of the trailing median (PRD U-10: 10x).
_DEFAULT_MOVEMENT_MULTIPLE: Final[Decimal] = Decimal(10)


class ControlStatus(StrEnum):
    """The outcome of one deterministic control."""

    PASS = "pass"
    EXCEPTION = "exception"
    WARNING = "warning"
    UNAVAILABLE = "unavailable"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


class FindingClass(StrEnum):
    """What kind of statement a finding is."""

    EXCEPTION = "exception"
    WARNING = "warning"
    UNAVAILABLE = "unavailable"

    def __str__(self) -> str:
        """Return the wire value of the class."""
        return self.value


@dataclass(frozen=True, slots=True)
class ControlDefinition:
    """The documented definition of one control."""

    control_id: str
    version: str
    title: str
    objective: str
    rule: str
    classification: FindingClass
    threshold: str
    missing_data_behavior: str
    limitations: str


CONTROL_DEFINITIONS: Final[tuple[ControlDefinition, ...]] = (
    ControlDefinition(
        control_id="C-101",
        version="1.0.0",
        title="P&L articulation",
        objective="Revenue - COGS - Opex equals the operating result on each side.",
        rule="articulation_residual(statement, side) == 0",
        classification=FindingClass.EXCEPTION,
        threshold="exactly zero, in minor units",
        missing_data_behavior="unavailable when the operating result is unavailable",
        limitations="checks internal consistency only; it does not validate source amounts",
    ),
    ControlDefinition(
        control_id="C-102",
        version="1.0.0",
        title="Source-row identity uniqueness",
        objective="One source row id identifies one imported record inside each dataset.",
        rule="count(row_id) == 1 within each selected dataset",
        classification=FindingClass.EXCEPTION,
        threshold="any duplicate",
        missing_data_behavior="not applicable; every row carries an id",
        limitations=(
            "the same id may legitimately exist in two different batches; evidence "
            "uniqueness is a within-dataset property"
        ),
    ),
    ControlDefinition(
        control_id="C-103",
        version="1.0.0",
        title="Unexpected period movement",
        objective="Flag an actual value that moves far beyond its trailing median.",
        rule=(
            "abs(actual) > multiple * abs(trailing median of up to 12 prior periods); "
            "evaluated only with at least 3 prior observations"
        ),
        classification=FindingClass.WARNING,
        threshold="multiple = 10 by default; configurable",
        missing_data_behavior="unavailable when fewer than 3 prior periods exist",
        limitations=(
            "a statistical signal only; seasonality and one-off events are not modelled "
            "and unusualness is not materiality"
        ),
    ),
    ControlDefinition(
        control_id="C-104",
        version="1.0.0",
        title="Required dimension presence",
        objective="Every selected row carries the requested dimension.",
        rule="row.dimensions contains the required dimension name with a non-empty value",
        classification=FindingClass.WARNING,
        threshold="any missing value",
        missing_data_behavior="unavailable when no dimension is requested",
        limitations="validates presence only; it does not validate the dimension value",
    ),
    ControlDefinition(
        control_id="C-105",
        version="1.0.0",
        title="Negative revenue",
        objective="Revenue accounts carry non-negative amounts under the positive-cost convention.",
        rule="actual revenue leaf value >= 0",
        classification=FindingClass.EXCEPTION,
        threshold="below zero",
        missing_data_behavior="unavailable when revenue is unavailable",
        limitations="a credit note or reversal may legitimately be negative; review is required",
    ),
    ControlDefinition(
        control_id="C-106",
        version="1.0.0",
        title="Period coverage",
        objective="Every requested reporting period has actual data.",
        rule="the actual dataset carries at least one accepted row for each requested period",
        classification=FindingClass.WARNING,
        threshold="any missing period",
        missing_data_behavior="unavailable when no period is requested",
        limitations="presence is not completeness of the underlying business activity",
    ),
)


@dataclass(frozen=True, slots=True)
class AuditFinding:
    """One immutable, evidence-bound control finding."""

    finding_id: str
    control_id: str
    control_version: str
    snapshot_id: str
    input_digest: str
    period_id: str
    account_code: str | None
    classification: FindingClass
    status: ControlStatus
    observed: str | None
    expected: str | None
    reason: str
    evidence_row_ids: tuple[str, ...]
    dimensions: tuple[tuple[str, str], ...]
    currency: str


@dataclass(frozen=True, slots=True)
class AuditControlResult:
    """The result of one control over one snapshot scope."""

    definition: ControlDefinition
    status: ControlStatus
    evaluated: int
    findings: tuple[AuditFinding, ...]
    unavailable_reason: str | None


@dataclass(frozen=True, slots=True)
class AuditReport:
    """A deterministic bundle of control results for one snapshot."""

    snapshot_id: str
    input_digest: str
    model_version: str
    currency: str
    periods: tuple[str, ...]
    controls: tuple[AuditControlResult, ...]
    limitations: str

    @property
    def findings(self) -> tuple[AuditFinding, ...]:
        """Return every finding, deterministically ordered."""
        return tuple(
            sorted(
                (finding for control in self.controls for finding in control.findings),
                key=lambda item: (item.control_id, item.period_id, item.finding_id),
            )
        )

    @property
    def counts(self) -> dict[str, int]:
        """Return counts by control status."""
        counts = {status.value: 0 for status in ControlStatus}
        for control in self.controls:
            counts[control.status.value] += 1
        return counts


def _finding_id(
    *,
    control: ControlDefinition,
    snapshot_id: str,
    digest: str,
    period_id: str,
    account_code: str | None,
    classification: FindingClass,
    observed: str | None,
    expected: str | None,
    evidence_row_ids: tuple[str, ...],
) -> str:
    """Return a stable SHA-256 finding identity."""
    payload = canonical_json(
        {
            "control_id": control.control_id,
            "control_version": control.version,
            "snapshot_id": snapshot_id,
            "input_digest": digest,
            "period": period_id,
            "account": account_code or "",
            "classification": classification.value,
            "observed": observed or "",
            "expected": expected or "",
            "evidence": sorted(evidence_row_ids),
        }
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _finding(
    *,
    control: ControlDefinition,
    snapshot_id: str,
    digest: str,
    currency: str,
    period_id: str,
    account_code: str | None,
    classification: FindingClass,
    status: ControlStatus,
    observed: str | None,
    expected: str | None,
    reason: str,
    evidence_row_ids: tuple[str, ...] = (),
    dimensions: tuple[tuple[str, str], ...] = (),
) -> AuditFinding:
    """Build one finding with a stable identity."""
    return AuditFinding(
        finding_id=_finding_id(
            control=control,
            snapshot_id=snapshot_id,
            digest=digest,
            period_id=period_id,
            account_code=account_code,
            classification=classification,
            observed=observed,
            expected=expected,
            evidence_row_ids=evidence_row_ids,
        ),
        control_id=control.control_id,
        control_version=control.version,
        snapshot_id=snapshot_id,
        input_digest=digest,
        period_id=period_id,
        account_code=account_code,
        classification=classification,
        status=status,
        observed=observed,
        expected=expected,
        reason=reason,
        evidence_row_ids=tuple(sorted(evidence_row_ids)),
        dimensions=dimensions,
        currency=currency,
    )


def _decimal_text(value: Decimal) -> str:
    """Return the canonical decimal string of a value."""
    return canonical_decimal(value)


def _money_text(value: Money | None) -> str | None:
    """Return the canonical amount of a money value."""
    return None if value is None else canonical_decimal(value.amount)


def _control_definition(control_id: str) -> ControlDefinition:
    """Return a declared control by id."""
    for definition in CONTROL_DEFINITIONS:
        if definition.control_id == control_id:
            return definition
    raise AssertionError(f"control {control_id!r} is not declared")


def _articulation(
    snapshot: Snapshot, *, snapshot_id: str, digest: str, periods: tuple[str, ...]
) -> AuditControlResult:
    """C-101: P&L articulation is exactly zero on both sides."""
    definition = _control_definition("C-101")
    findings: list[AuditFinding] = []
    evaluated = 0
    unavailable = 0
    for key in periods:
        statement = pnl_lines(snapshot, key)
        for side in ("actual", "budget"):
            residual = articulation_residual(statement, side)
            if residual is None:
                unavailable += 1
                findings.append(
                    _finding(
                        control=definition,
                        snapshot_id=snapshot_id,
                        digest=digest,
                        currency=snapshot.currency.code,
                        period_id=key,
                        account_code=None,
                        classification=FindingClass.UNAVAILABLE,
                        status=ControlStatus.UNAVAILABLE,
                        observed=None,
                        expected="0",
                        reason=f"operating result unavailable on the {side} side",
                    )
                )
                continue
            evaluated += 1
            if residual != 0:
                findings.append(
                    _finding(
                        control=definition,
                        snapshot_id=snapshot_id,
                        digest=digest,
                        currency=snapshot.currency.code,
                        period_id=key,
                        account_code=None,
                        classification=FindingClass.EXCEPTION,
                        status=ControlStatus.EXCEPTION,
                        observed=_decimal_text(residual),
                        expected="0",
                        reason=f"articulation residual on the {side} side",
                    )
                )
    if not evaluated and unavailable:
        status = ControlStatus.UNAVAILABLE
        reason = "no evaluable side in the requested periods"
    elif any(item.classification is FindingClass.EXCEPTION for item in findings):
        status = ControlStatus.EXCEPTION
        reason = None
    elif unavailable:
        status = ControlStatus.UNAVAILABLE
        reason = "some periods carry no operating result"
    else:
        status = ControlStatus.PASS
        reason = None
    return AuditControlResult(
        definition=definition,
        status=status,
        evaluated=evaluated,
        findings=tuple(findings),
        unavailable_reason=reason,
    )


def _duplicate_rows(snapshot: Snapshot, *, snapshot_id: str, digest: str) -> AuditControlResult:
    """C-102: a source row id appears once inside each selected dataset.

    The same source identifier may legitimately exist in two different import
    batches (for example a budget and an actual file exported from one
    template); evidence uniqueness is a *within-dataset* property.
    """
    definition = _control_definition("C-102")
    findings: list[AuditFinding] = []
    evaluated = 0
    for dataset in snapshot.datasets:
        seen: dict[str, list[KernelRow]] = {}
        for row in dataset.rows:
            seen.setdefault(row.row_id, []).append(row)
        evaluated += len(seen)
        for row_id in sorted(seen):
            rows = seen[row_id]
            if len(rows) < 2:
                continue
            first = rows[0]
            findings.append(
                _finding(
                    control=definition,
                    snapshot_id=snapshot_id,
                    digest=digest,
                    currency=snapshot.currency.code,
                    period_id=first.period_id,
                    account_code=first.account_id,
                    classification=FindingClass.EXCEPTION,
                    status=ControlStatus.EXCEPTION,
                    observed=str(len(rows)),
                    expected="1",
                    reason=(
                        f"source row id {row_id!r} appears more than once in dataset "
                        f"{dataset.label!r}"
                    ),
                    evidence_row_ids=(row_id,),
                    dimensions=first.dimensions,
                )
            )
    return AuditControlResult(
        definition=definition,
        status=ControlStatus.EXCEPTION if findings else ControlStatus.PASS,
        evaluated=evaluated,
        findings=tuple(findings),
        unavailable_reason=None,
    )


def _trailing_median(values: list[Decimal]) -> Decimal | None:
    """Return the exact median of a small history window, or ``None``."""
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal(2)


def _unexpected_movement(
    snapshot: Snapshot,
    *,
    snapshot_id: str,
    digest: str,
    periods: tuple[str, ...],
    multiple: Decimal,
) -> AuditControlResult:
    """C-103: flag an actual value far beyond its trailing median."""
    definition = _control_definition("C-103")
    actual = snapshot.basis(snapshot.actual_label)
    available_keys = sorted({row.period_id for row in actual.rows})
    series: dict[str, dict[str, Money]] = {}
    for account in snapshot.leaf_accounts():
        values: dict[str, Money] = {}
        for key in available_keys:
            value = snapshot.value(actual.label, account.code, key)
            if value is not None:
                values[key] = value.value
        if values:
            series[account.code] = values
    findings: list[AuditFinding] = []
    evaluated = 0
    for account_code in sorted(series):
        values = series[account_code]
        ordered_keys = sorted(values)
        for key in periods:
            if key not in values:
                continue
            index = ordered_keys.index(key)
            previous = [
                values[ordered_keys[i]].amount
                for i in range(max(0, index - _MOVEMENT_WINDOW), index)
            ]
            if len(previous) < _MIN_HISTORY:
                continue
            median = _trailing_median(previous)
            assert median is not None
            current = values[key].amount
            evaluated += 1
            threshold = multiple * abs(median)
            if median == 0 or abs(current) <= threshold:
                continue
            value = snapshot.value(actual.label, account_code, key)
            findings.append(
                _finding(
                    control=definition,
                    snapshot_id=snapshot_id,
                    digest=digest,
                    currency=snapshot.currency.code,
                    period_id=key,
                    account_code=account_code,
                    classification=FindingClass.WARNING,
                    status=ControlStatus.WARNING,
                    observed=_decimal_text(current),
                    expected=f"<= {_decimal_text(threshold)}",
                    reason=(
                        f"absolute amount exceeds {multiple} x trailing median "
                        f"{_decimal_text(median)}"
                    ),
                    evidence_row_ids=value.lineage.row_ids if value is not None else (),
                )
            )
    if findings:
        status = ControlStatus.WARNING
    elif evaluated == 0:
        status = ControlStatus.UNAVAILABLE
    else:
        status = ControlStatus.PASS
    return AuditControlResult(
        definition=definition,
        status=status,
        evaluated=evaluated,
        findings=tuple(findings),
        unavailable_reason=(
            "no account has at least 3 prior observations"
            if status is ControlStatus.UNAVAILABLE
            else None
        ),
    )


def _required_dimension(
    snapshot: Snapshot,
    *,
    snapshot_id: str,
    digest: str,
    dimension: str | None,
) -> AuditControlResult:
    """C-104: every selected row carries the requested dimension."""
    definition = _control_definition("C-104")
    if not dimension:
        return AuditControlResult(
            definition=definition,
            status=ControlStatus.UNAVAILABLE,
            evaluated=0,
            findings=(),
            unavailable_reason="no required dimension was requested",
        )
    findings: list[AuditFinding] = []
    evaluated = 0
    for dataset in snapshot.datasets:
        for row in dataset.rows:
            evaluated += 1
            dimension_map = dict(row.dimensions)
            if dimension_map.get(dimension):
                continue
            findings.append(
                _finding(
                    control=definition,
                    snapshot_id=snapshot_id,
                    digest=digest,
                    currency=snapshot.currency.code,
                    period_id=row.period_id,
                    account_code=row.account_id,
                    classification=FindingClass.WARNING,
                    status=ControlStatus.WARNING,
                    observed=None,
                    expected=f"{dimension} present",
                    reason=f"row {row.row_id!r} has no {dimension!r} value",
                    evidence_row_ids=(row.row_id,),
                    dimensions=row.dimensions,
                )
            )
    return AuditControlResult(
        definition=definition,
        status=ControlStatus.WARNING if findings else ControlStatus.PASS,
        evaluated=evaluated,
        findings=tuple(findings),
        unavailable_reason=None,
    )


def _negative_revenue(
    snapshot: Snapshot, *, snapshot_id: str, digest: str, periods: tuple[str, ...]
) -> AuditControlResult:
    """C-105: actual revenue is non-negative."""
    definition = _control_definition("C-105")
    findings: list[AuditFinding] = []
    evaluated = 0
    unavailable = 0
    for key in periods:
        statement = pnl_lines(snapshot, key)
        for line in statement.lines:
            if line.kind is not LineKind.LEAF:
                continue
            if line.account_type != AccountType.REVENUE.value:
                continue
            if line.actual is None:
                unavailable += 1
                continue
            evaluated += 1
            if line.actual.is_negative():
                actual_value = snapshot.value(snapshot.actual_label, line.account_code or "", key)
                findings.append(
                    _finding(
                        control=definition,
                        snapshot_id=snapshot_id,
                        digest=digest,
                        currency=snapshot.currency.code,
                        period_id=key,
                        account_code=line.account_code,
                        classification=FindingClass.EXCEPTION,
                        status=ControlStatus.EXCEPTION,
                        observed=_money_text(line.actual),
                        expected=">= 0",
                        reason="actual revenue is negative",
                        evidence_row_ids=(
                            actual_value.lineage.row_ids if actual_value is not None else ()
                        ),
                    )
                )
    if findings:
        status = ControlStatus.EXCEPTION
        reason = None
    elif evaluated == 0:
        status = ControlStatus.UNAVAILABLE
        reason = "no actual revenue value in the requested periods"
    else:
        status = ControlStatus.PASS
        reason = None
    return AuditControlResult(
        definition=definition,
        status=status,
        evaluated=evaluated,
        findings=tuple(findings),
        unavailable_reason=reason,
    )


def _period_coverage(
    snapshot: Snapshot, *, snapshot_id: str, digest: str, periods: tuple[str, ...]
) -> AuditControlResult:
    """C-106: every requested period carries actual rows."""
    definition = _control_definition("C-106")
    if not periods:
        return AuditControlResult(
            definition=definition,
            status=ControlStatus.UNAVAILABLE,
            evaluated=0,
            findings=(),
            unavailable_reason="no period was requested",
        )
    actual = snapshot.basis(snapshot.actual_label)
    present = {row.period_id for row in actual.rows}
    findings: list[AuditFinding] = []
    for key in periods:
        if key in present:
            continue
        findings.append(
            _finding(
                control=definition,
                snapshot_id=snapshot_id,
                digest=digest,
                currency=snapshot.currency.code,
                period_id=key,
                account_code=None,
                classification=FindingClass.WARNING,
                status=ControlStatus.WARNING,
                observed="0 rows",
                expected="at least 1 actual row",
                reason=f"period {key} has no actual data",
            )
        )
    return AuditControlResult(
        definition=definition,
        status=ControlStatus.WARNING if findings else ControlStatus.PASS,
        evaluated=len(periods),
        findings=tuple(findings),
        unavailable_reason=None,
    )


def run_controls(
    snapshot: Snapshot,
    *,
    snapshot_id: str,
    periods: tuple[str, ...],
    required_dimension: str | None = None,
    movement_multiple: Decimal = _DEFAULT_MOVEMENT_MULTIPLE,
) -> AuditReport:
    """Run the deterministic control set over one snapshot and window.

    Args:
        snapshot: the kernel snapshot (its digest anchors every finding).
        snapshot_id: the recorded snapshot label.
        periods: the explicit contiguous window to review.
        required_dimension: an optional dimension every row must carry.
        movement_multiple: the explicit threshold multiple for C-103.

    Raises:
        ValueError: identifiers are empty, a period is invalid, or the
            multiple is not a positive exact decimal.
    """
    if not isinstance(snapshot_id, str) or not snapshot_id.strip():
        raise ValueError("snapshot id must be a non-empty string")
    if not isinstance(movement_multiple, Decimal) or not movement_multiple.is_finite():
        raise ValueError("movement multiple must be a finite exact Decimal")
    if movement_multiple <= 0:
        raise ValueError("movement multiple must be positive")
    if not periods:
        raise ValueError("a control run needs at least one period")
    for key in periods:
        Period.from_key(key)
    digest = state_digest(snapshot)

    controls = (
        _articulation(snapshot, snapshot_id=snapshot_id, digest=digest, periods=periods),
        _duplicate_rows(snapshot, snapshot_id=snapshot_id, digest=digest),
        _unexpected_movement(
            snapshot,
            snapshot_id=snapshot_id,
            digest=digest,
            periods=periods,
            multiple=movement_multiple,
        ),
        _required_dimension(
            snapshot,
            snapshot_id=snapshot_id,
            digest=digest,
            dimension=required_dimension,
        ),
        _negative_revenue(snapshot, snapshot_id=snapshot_id, digest=digest, periods=periods),
        _period_coverage(snapshot, snapshot_id=snapshot_id, digest=digest, periods=periods),
    )
    return AuditReport(
        snapshot_id=snapshot_id,
        input_digest=digest,
        model_version=snapshot.model_version,
        currency=snapshot.currency.code,
        periods=periods,
        controls=controls,
        limitations=(
            "Deterministic financial controls only. A finding is not evidence of fraud, "
            "misconduct or a legal breach, and a passed control is not an assurance "
            "opinion or a substitute for a statutory audit."
        ),
    )
