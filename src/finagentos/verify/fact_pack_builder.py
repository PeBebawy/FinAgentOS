"""Trusted construction of fact packs from authoritative artefacts.

A fact pack must be built from something the verifier can authenticate — a
stored, digest-verified model snapshot or a pure kernel computation — and
never from a caller-supplied table of values.  This module is the only place
that turns authoritative data into :class:`~finagentos.verify.fact_pack.FactPack`
objects for the verification pipeline (ARCHITECTURE.md §9.4).

Two sources are supported:

* :func:`fact_pack_from_snapshot` reads a persisted snapshot, checks its
  database rows and file artefacts against the recorded ``state_digest`` and
  copies each cell's lineage (including its source row ids) into the pack;
* :func:`fact_pack_from_kernel` computes the variance cells from an
  in-memory kernel snapshot and binds each cell to the source rows in that
  kernel output.

Neither function accepts a digest or a cell value from the caller as proof:
the stored digest is recomputed, and a kernel digest is derived from the
snapshot itself.  A cell whose recorded lineage disagrees with the snapshot
it is stored under is refused as stale/incompatible evidence.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation

from finagentos.data.errors import DataError
from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ModelCellRecord, SnapshotHeader
from finagentos.data.snapshots import lineage_from_json
from finagentos.domain.accounts import SignRule
from finagentos.domain.variance import Favourability, classify_variance
from finagentos.kernel.contributions import ContributionRanking, contributions
from finagentos.kernel.decomposition import Decomposition, decompose
from finagentos.kernel.digest import state_digest as kernel_state_digest
from finagentos.kernel.margins import MarginLine, margin_lines
from finagentos.kernel.pnl import PnlLine, pnl_lines
from finagentos.kernel.snapshot import Snapshot
from finagentos.kernel.variance import VarianceLine, variance_lines
from finagentos.verify.claims import ComparisonBasis, Direction, Unit, UnitKind
from finagentos.verify.errors import FactPackError
from finagentos.verify.fact_pack import FactCell, FactPack, FactPackProvenance

__all__ = ["fact_pack_from_kernel", "fact_pack_from_snapshot"]

_DIRECTION_BY_LABEL: dict[str, Direction] = {
    Favourability.FAVOURABLE.value: Direction.FAVOURABLE,
    Favourability.UNFAVOURABLE.value: Direction.UNFAVOURABLE,
    Favourability.NEUTRAL.value: Direction.NEUTRAL,
}


def _parse_decimal(text: str, cell_key: str) -> Decimal:
    """Return a finite exact decimal from a canonical stored value string."""
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as error:
        raise FactPackError(
            f"cell {cell_key!r} carries a value that is not a decimal: {text!r}"
        ) from error
    if not value.is_finite():
        raise FactPackError(f"cell {cell_key!r} carries a non-finite value")
    return value


def _parse_basis(token: str, cell_key: str) -> ComparisonBasis:
    """Return the documented comparison basis of a cell."""
    try:
        return ComparisonBasis.from_wire(token)
    except ValueError as error:
        raise FactPackError(
            f"cell {cell_key!r} carries an unsupported comparison basis {token!r}"
        ) from error


def _parse_direction(token: str, cell_key: str) -> Direction:
    """Return the documented favourability label of a cell."""
    try:
        return Direction.from_wire(token)
    except ValueError as error:
        raise FactPackError(
            f"cell {cell_key!r} carries an unsupported direction {token!r}"
        ) from error


def _parse_unit(kind: str, scale: int, cell_key: str) -> Unit:
    """Return the unit identity of a cell."""
    try:
        return Unit(UnitKind.from_wire(kind), scale)
    except ValueError as error:
        raise FactPackError(f"cell {cell_key!r} carries an invalid unit: {error}") from error


def _check_lineage_identity(record: ModelCellRecord, header: SnapshotHeader) -> None:
    """Refuse a cell whose stored lineage points at another snapshot.

    The snapshot digest authenticates the row as stored; this check adds the
    semantic link between a cell and the snapshot/model version it claims to
    belong to.  A lineage that omits a field falls back to the header (the
    digest already covers the stored JSON), but a lineage that *disagrees*
    is stale or incompatible evidence and is refused.
    """
    try:
        raw = json.loads(record.lineage_json)
    except json.JSONDecodeError as error:
        raise FactPackError(f"cell {record.cell_key!r} carries malformed lineage JSON") from error
    if not isinstance(raw, dict):
        raise FactPackError(f"cell {record.cell_key!r} lineage is not a JSON object")
    expected = {
        "snapshot_id": header.id,
        "state_digest": header.state_digest,
        "model_version": header.model_version,
    }
    for field, value in expected.items():
        recorded = raw.get(field)
        if recorded is not None and recorded != value:
            raise FactPackError(
                f"cell {record.cell_key!r} lineage {field} is {recorded!r}, "
                f"but the snapshot records {value!r}; stale or incompatible evidence"
            )


def _cell_from_record(
    record: ModelCellRecord,
    header: SnapshotHeader,
    *,
    period: str | None,
    id_to_code: Mapping[str, str] | None = None,
) -> FactCell | None:
    """Convert one authenticated stored cell into a fact cell."""
    if record.period_id is None:
        # A fact pack exposes period-identified facts only.  A cell without a
        # period cannot carry a claim identity, so it is excluded rather than
        # assigned an invented period.
        return None
    if period is not None and record.period_id != period:
        return None
    account_id = record.account_id
    if account_id is not None and id_to_code is not None:
        # The stored column holds the account id for its foreign key; the
        # kernel and claims speak account codes.
        account_id = id_to_code.get(account_id, account_id)
    _check_lineage_identity(record, header)
    try:
        lineage = lineage_from_json(
            record.lineage_json,
            snapshot_id=header.id,
            state_digest_value=header.state_digest,
            model_version=header.model_version,
        )
    except DataError as error:
        raise FactPackError(f"cell {record.cell_key!r} lineage is invalid: {error}") from error
    if lineage.snapshot_id != header.id or lineage.state_digest != header.state_digest:
        raise FactPackError(
            f"cell {record.cell_key!r} lineage does not belong to snapshot {header.id!r}"
        )
    if lineage.model_version != header.model_version:
        raise FactPackError(
            f"cell {record.cell_key!r} lineage model version {lineage.model_version!r} "
            f"differs from the snapshot model version {header.model_version!r}"
        )
    value = None if record.value_text == "" else _parse_decimal(record.value_text, record.cell_key)
    if value is not None and record.value_reason is not None:
        raise FactPackError(
            f"cell {record.cell_key!r} carries a value and an unavailability reason "
            f"{record.value_reason!r}; the stored evidence is inconsistent"
        )
    value_reason: str | None = None
    if value is None:
        # An empty value is explicitly unavailable, never zero.  Since schema
        # v3 the exact kernel reason is persisted verbatim.  A legacy pre-v3
        # row has no recorded reason; the documented neutral fallback is used
        # rather than inventing a historical cause.
        value_reason = record.value_reason or "missing_value"
    batches = lineage.import_batch_ids or (
        () if lineage.import_batch_id is None else (lineage.import_batch_id,)
    )
    shas = lineage.source_sha256s or (
        () if lineage.source_sha256 is None else (lineage.source_sha256,)
    )
    return FactCell(
        snapshot_id=header.id,
        cell_key=record.cell_key,
        metric_identity=record.metric_identity,
        account_id=account_id,
        period=record.period_id,
        currency=record.currency,
        unit=_parse_unit(record.unit_kind, record.unit_scale, record.cell_key),
        comparison_basis=_parse_basis(record.comparison_basis, record.cell_key),
        direction=_parse_direction(record.direction, record.cell_key),
        value=value,
        value_reason=value_reason,
        dataset_id=record.comparison_basis,
        evidence_row_ids=lineage.row_ids,
        lineage_batch_ids=batches,
        lineage_source_sha256s=shas,
    )


def fact_pack_from_snapshot(
    reader: WorkspaceReader,
    snapshot_id: str,
    *,
    period: str | None = None,
) -> FactPack:
    """Build a fact pack from a persisted, digest-verified snapshot.

    The caller names a snapshot; it does not supply values or a digest.  The
    snapshot's database rows and file artefacts are verified against the
    stored ``state_digest`` before any cell enters the pack, and each cell's
    lineage is checked for agreement with that snapshot.

    Args:
        reader: the read-only workspace interface.
        snapshot_id: the snapshot to authenticate and read.
        period: optional ``YYYY-MM`` filter; when given, only cells of that
            period enter the pack.

    Raises:
        FactPackError: the snapshot is unknown, fails digest verification,
            or carries a cell whose lineage is stale, incompatible or
            malformed.
    """
    header = reader.snapshot(snapshot_id)
    if header is None:
        raise FactPackError(f"unknown snapshot {snapshot_id!r}")
    try:
        reader.verify_snapshot(snapshot_id)
    except DataError as error:
        raise FactPackError(f"snapshot {snapshot_id!r} failed authentication: {error}") from error
    cells: list[FactCell] = []
    id_to_code = reader.account_id_codes()
    for record in reader.cells(snapshot_id):
        cell = _cell_from_record(record, header, period=period, id_to_code=id_to_code)
        if cell is not None:
            cells.append(cell)
    if not cells:
        raise FactPackError(f"snapshot {snapshot_id!r} produced an empty fact pack")
    return FactPack._trusted(
        provenance=FactPackProvenance.SNAPSHOT_VERIFIED,
        snapshot_id=header.id,
        state_digest=header.state_digest,
        model_version=header.model_version,
        cells=cells,
    )


def _direction_of(line: VarianceLine) -> Direction:
    """Return the kernel favourability label as a claim direction."""
    if line.favourability is None:
        return Direction.NA
    return _DIRECTION_BY_LABEL[line.favourability.value]


def _variance_cells(line: VarianceLine, snapshot_id: str) -> Iterable[FactCell]:
    """Yield the absolute and percentage fact cells of one variance line."""
    basis = _parse_basis(line.comparison_basis, line.cell_key)
    direction = _direction_of(line)
    yield FactCell(
        snapshot_id=snapshot_id,
        cell_key=f"{line.cell_key}:variance",
        metric_identity=line.metric_identity,
        account_id=line.account_code,
        period=line.period_id,
        currency=line.currency,
        unit=Unit(UnitKind.CURRENCY, 0),
        comparison_basis=basis,
        direction=direction,
        value=None if line.variance is None else line.variance.amount,
        dataset_id=line.comparison_basis,
        value_reason=(
            None if line.variance is not None else (line.missing_reason or "missing_value")
        ),
        evidence_row_ids=line.lineage_row_ids,
        lineage_batch_ids=line.lineage_batch_ids,
        lineage_source_sha256s=line.lineage_source_sha256s,
    )
    yield FactCell(
        snapshot_id=snapshot_id,
        cell_key=f"{line.cell_key}:pct",
        metric_identity=f"{line.metric_identity}:pct",
        account_id=line.account_code,
        period=line.period_id,
        currency=line.currency,
        unit=Unit(UnitKind.PERCENT, 0),
        comparison_basis=basis,
        direction=direction,
        value=line.variance_pct,
        dataset_id=line.comparison_basis,
        value_reason=(
            None
            if line.variance_pct is not None
            else ("zero_budget" if line.zero_budget else (line.missing_reason or "missing_value"))
        ),
        evidence_row_ids=line.lineage_row_ids,
        lineage_batch_ids=line.lineage_batch_ids,
        lineage_source_sha256s=line.lineage_source_sha256s,
    )


def _pnl_cells(line: PnlLine, snapshot: Snapshot, snapshot_id: str) -> Iterable[FactCell]:
    """Yield the authoritative actual and budget cells of one P&L line."""
    comparison = snapshot.basis(snapshot.comparison_basis)
    for suffix, value, value_reason, dataset_id in (
        (
            "actual",
            line.actual.amount if line.actual is not None else None,
            None
            if line.actual is not None
            else (line.missing_reason.value if line.missing_reason else "missing_value"),
            snapshot.actual_label,
        ),
        (
            "budget",
            line.budget.amount if line.budget is not None else None,
            None
            if line.budget is not None
            else (line.missing_reason.value if line.missing_reason else "missing_value"),
            comparison.label,
        ),
    ):
        yield FactCell(
            snapshot_id=snapshot_id,
            cell_key=f"{line.cell_key}:{suffix}",
            metric_identity=f"{line.metric_identity}:{suffix}",
            account_id=line.account_code,
            period=line.period_id,
            currency=line.currency,
            unit=Unit(UnitKind.CURRENCY, 0),
            comparison_basis=ComparisonBasis.NONE,
            direction=Direction.NA,
            value=value,
            dataset_id=dataset_id,
            value_reason=value_reason,
            evidence_row_ids=line.lineage_row_ids,
            lineage_batch_ids=line.lineage_batch_ids,
            lineage_source_sha256s=line.lineage_source_sha256s,
        )


def _margin_cells(margin: MarginLine, snapshot: Snapshot, snapshot_id: str) -> Iterable[FactCell]:
    """Yield the actual, budget and actual-minus-budget cells of a margin."""
    basis = _parse_basis(margin.comparison_basis, margin.cell_key)
    for suffix, value, value_reason, basis_value, direction, dataset_id in (
        (
            "actual",
            margin.margin_actual,
            margin.reason_actual,
            ComparisonBasis.NONE,
            Direction.NA,
            snapshot.actual_label,
        ),
        (
            "budget",
            margin.margin_budget,
            margin.reason_budget,
            ComparisonBasis.NONE,
            Direction.NA,
            snapshot.basis(snapshot.comparison_basis).label,
        ),
        (
            "difference",
            margin.difference,
            None
            if margin.difference is not None
            else (margin.reason_actual or margin.reason_budget or "undefined_margin"),
            basis,
            _direction_of_label(margin.favourability),
            margin.comparison_basis,
        ),
    ):
        yield FactCell(
            snapshot_id=snapshot_id,
            cell_key=f"{margin.cell_key}:{suffix}",
            metric_identity=f"{margin.metric_identity}:{suffix}",
            account_id=None,
            period=margin.period_id,
            currency=margin.currency,
            unit=Unit(UnitKind.RATIO, 0),
            comparison_basis=basis_value,
            direction=direction,
            value=value,
            dataset_id=dataset_id,
            value_reason=value_reason,
            evidence_row_ids=margin.lineage_row_ids,
            lineage_batch_ids=margin.lineage_batch_ids,
            lineage_source_sha256s=margin.lineage_source_sha256s,
        )


def _direction_of_label(value: Favourability | None) -> Direction:
    """Return a favourability label as a claim direction."""
    if value is None:
        return Direction.NA
    return _DIRECTION_BY_LABEL[value.value]


def _direction_of_amount(amount: object, sign_rule: str) -> Direction:
    """Classify one decomposed amount under the account's sign rule."""
    from finagentos.domain.money import Money

    if not isinstance(amount, Money):
        return Direction.NA
    return _direction_of_label(classify_variance(amount.amount, SignRule(sign_rule)))


def _contribution_cells(ranking: ContributionRanking, snapshot_id: str) -> Iterable[FactCell]:
    """Yield the signed financial impact of every ranked contribution."""
    basis = _parse_basis(ranking.comparison_basis, ranking.selected_account_id)
    for row in ranking.rows:
        yield FactCell(
            snapshot_id=snapshot_id,
            cell_key=f"{row.contribution_id}:impact",
            metric_identity=f"contribution:{row.contribution_id}:impact",
            account_id=row.account_id,
            period=row.period_id,
            currency=row.currency,
            unit=Unit(UnitKind.CURRENCY, 0),
            comparison_basis=basis,
            direction=_direction_of_label(row.favourability),
            value=row.signed_contribution.amount,
            dataset_id=ranking.comparison_basis,
            evidence_row_ids=tuple(item.row_id for item in row.evidence),
            lineage_batch_ids=tuple(sorted({item.batch_id for item in row.evidence})),
            lineage_source_sha256s=tuple(
                sorted({item.source_sha256 for item in row.evidence if item.source_sha256})
            ),
        )


def _decomposition_cells(dec: Decomposition, snapshot_id: str) -> Iterable[FactCell]:
    """Yield the rate, volume and unexplained cells of a decomposition."""
    basis = _parse_basis(dec.comparison_basis, dec.cell_key)
    for suffix, value, value_reason, direction in (
        (
            "rate",
            dec.rate_variance.amount if dec.rate_variance is not None else None,
            None if dec.rate_variance is not None else (dec.missing_reason or "missing_value"),
            _direction_of_label(dec.rate_favourability),
        ),
        (
            "volume",
            dec.volume_variance.amount if dec.volume_variance is not None else None,
            None if dec.volume_variance is not None else (dec.missing_reason or "missing_value"),
            _direction_of_label(dec.volume_favourability),
        ),
        (
            "unexplained",
            dec.unexplained.amount if dec.unexplained is not None else None,
            None if dec.unexplained is not None else (dec.missing_reason or "missing_value"),
            _direction_of_amount(dec.unexplained, dec.sign_rule),
        ),
    ):
        yield FactCell(
            snapshot_id=snapshot_id,
            cell_key=f"{dec.cell_key}:{suffix}",
            metric_identity=f"{dec.metric_identity}:{suffix}",
            account_id=dec.account_code,
            period=dec.period_id,
            currency=dec.currency,
            unit=Unit(UnitKind.CURRENCY, 0),
            comparison_basis=basis,
            direction=direction,
            value=value,
            dataset_id=dec.comparison_basis,
            value_reason=value_reason,
            evidence_row_ids=dec.lineage_row_ids,
            lineage_batch_ids=dec.lineage_batch_ids,
            lineage_source_sha256s=dec.lineage_source_sha256s,
        )


def fact_pack_from_kernel(
    snapshot: Snapshot,
    *,
    period: str,
    snapshot_id: str,
    include_margins: bool = True,
    include_contributions: bool = True,
    include_decompositions: bool = True,
    contribution_account: str = "operating_result",
) -> FactPack:
    """Build a fact pack from a pure kernel snapshot and its outputs.

    The pack's ``state_digest`` is computed from the kernel snapshot itself,
    not accepted from the caller, and every cell is bound to the source rows
    in the kernel's lineage.  The kernel outputs are recomputed here; a
    caller cannot pass a pre-cooked list of cells.

    Coverage (B6.4): P&L actual and budget values, absolute and percentage
    variances, gross profit and operating result (as P&L lines), gross and
    operating margins, ranked contribution impacts and rate/volume
    decomposition components.  A metric the kernel does not support is not
    emitted — no value is invented for it.

    Args:
        snapshot: the immutable kernel snapshot.
        period: the ``YYYY-MM`` period to expose.
        snapshot_id: the label under which this kernel state is recorded.
            The digest, not the label, is the authenticity anchor.
        include_margins: emit gross and operating margin cells.
        include_contributions: emit the operating-result contribution ranking.
        include_decompositions: emit rate/volume/unexplained cells for every
            leaf account that the kernel can decompose.
        contribution_account: the selected line whose contributions are
            emitted (default ``"operating_result"``).

    Raises:
        FactPackError: a kernel line carries another period, currency or
            model version than the snapshot that supposedly produced it.
    """
    if not isinstance(snapshot_id, str) or not snapshot_id:
        raise FactPackError("a kernel fact pack requires a non-empty snapshot id")
    cells: list[FactCell] = []
    statement = pnl_lines(snapshot, period)
    for line in statement.lines:
        _check_kernel_identity(
            line.period_id, line.currency, line.model_version, period, snapshot, line.cell_key
        )
        cells.extend(_pnl_cells(line, snapshot, snapshot_id))
    for variance in variance_lines(snapshot, period, statement):
        _check_kernel_identity(
            variance.period_id,
            variance.currency,
            variance.model_version,
            period,
            snapshot,
            variance.cell_key,
        )
        cells.extend(_variance_cells(variance, snapshot_id))
    if include_margins:
        for margin in margin_lines(snapshot, period, statement):
            _check_kernel_identity(
                margin.period_id,
                margin.currency,
                margin.model_version,
                period,
                snapshot,
                margin.cell_key,
            )
            cells.extend(_margin_cells(margin, snapshot, snapshot_id))
    if include_contributions:
        ranking = contributions(snapshot, period, contribution_account)
        _check_kernel_identity(
            ranking.period_id,
            ranking.currency,
            ranking.model_version,
            period,
            snapshot,
            ranking.selected_account_id,
        )
        cells.extend(_contribution_cells(ranking, snapshot_id))
    if include_decompositions:
        for account in snapshot.leaf_accounts():
            dec = decompose(snapshot, period, account.code)
            _check_kernel_identity(
                dec.period_id, dec.currency, dec.model_version, period, snapshot, dec.cell_key
            )
            cells.extend(_decomposition_cells(dec, snapshot_id))
    if not cells:
        raise FactPackError(f"kernel snapshot produced no cells for {period!r}")
    return FactPack._trusted(
        provenance=FactPackProvenance.KERNEL_DERIVED,
        snapshot_id=snapshot_id,
        state_digest=kernel_state_digest(snapshot),
        model_version=snapshot.model_version,
        cells=cells,
    )


def _check_kernel_identity(
    line_period: str,
    line_currency: str,
    line_model_version: str,
    period: str,
    snapshot: Snapshot,
    label: str,
) -> None:
    """Refuse a kernel output that does not belong to the snapshot/period."""
    if line_period != period:
        raise FactPackError(f"kernel line {label!r} covers {line_period!r}, not {period!r}")
    if line_currency != snapshot.currency.code:
        raise FactPackError(
            f"kernel line {label!r} carries {line_currency!r}, "
            f"not the snapshot currency {snapshot.currency.code!r}"
        )
    if line_model_version != snapshot.model_version:
        raise FactPackError(
            f"kernel line {label!r} carries model version "
            f"{line_model_version!r}, not {snapshot.model_version!r}"
        )
