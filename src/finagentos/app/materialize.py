"""Materialise kernel output as stored model cells (B8/Phase 3).

A persisted snapshot is not a second calculation engine.  This module asks the
kernel for a fact pack of the selected period — the same call the verifier
uses — and copies every supported, available fact into a ``ModelCellRecord``.
Unavailable facts are stored with an empty value (never zero) so a persisted
fact pack classifies them as ``unverifiable`` exactly like the kernel pack.

Lineage is written without the snapshot's own ``state_digest``: that digest is
computed over the cells that contain the lineage, so embedding it would be
circular.  The reader fills it from the verified snapshot header, which is the
same value the digest covers.
"""

from __future__ import annotations

import decimal
from collections.abc import Mapping
from decimal import Decimal

from finagentos.data.records import ImportBatchRecord, ModelCellRecord
from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.serialization import canonical_json
from finagentos.kernel.snapshot import Snapshot
from finagentos.verify.claims import UnitKind
from finagentos.verify.fact_pack import FactCell
from finagentos.verify.fact_pack_builder import fact_pack_from_kernel

__all__ = ["materialize_cells"]


def _value_minor(value: Decimal | None, exponent: int) -> int | None:
    """Return integer minor units when the value is exactly representable."""
    if value is None:
        return None
    with decimal.localcontext() as context:
        context.prec = 64
        scaled = value.scaleb(exponent)
        if scaled != scaled.to_integral_value():
            return None
        return int(scaled)


def _lineage(
    cell: FactCell,
    snapshot: Snapshot,
    *,
    snapshot_id: str,
    batch_metadata: Mapping[str, ImportBatchRecord],
) -> dict[str, object]:
    """Return the canonical lineage object of one stored cell."""
    batch_ids = tuple(sorted(cell.lineage_batch_ids))
    shas = tuple(sorted(cell.lineage_source_sha256s))
    mapping_digests = {
        batch_metadata[batch_id].mapping_digest
        for batch_id in batch_ids
        if batch_id in batch_metadata
    }
    mapping_digest = next(iter(mapping_digests)) if len(mapping_digests) == 1 else None
    driver_ids = tuple(
        sorted(
            driver.assumption_id
            for driver in snapshot.drivers
            if driver.account_id == cell.account_id and driver.period_id == cell.period
        )
    )
    return {
        "import_batch_id": batch_ids[0] if len(batch_ids) == 1 else None,
        "import_batch_ids": list(batch_ids),
        "source_sha256": shas[0] if len(shas) == 1 else None,
        "source_sha256s": list(shas),
        "mapping_digest": mapping_digest,
        "row_ids": list(cell.evidence_row_ids),
        "account_id": cell.account_id,
        "driver_assumption_ids": list(driver_ids),
        "model_version": snapshot.model_version,
        "snapshot_id": snapshot_id,
    }


def materialize_cells(
    snapshot: Snapshot,
    *,
    period: str,
    snapshot_id: str,
    batch_metadata: Mapping[str, ImportBatchRecord],
    account_ids: Mapping[str, str] | None = None,
    contribution_account: str = "operating_result",
) -> tuple[ModelCellRecord, ...]:
    """Return the stored cells of one kernel snapshot period.

    Args:
        snapshot: the immutable kernel snapshot.
        period: the selected ``YYYY-MM`` period.
        snapshot_id: the snapshot id the cells belong to.
        batch_metadata: selected import batches, for mapping digests.
        account_ids: kernel account code -> stored account id.  The cell
            column has a foreign key to ``account.id``; the kernel speaks
            account codes, so the adapter translates.  A missing code (the
            synthesised operating result) is stored as ``None``.
        contribution_account: the line whose ranked contributions are stored.

    Raises:
        FactPackError: the kernel cannot produce a pack for the period.
    """
    pack = fact_pack_from_kernel(
        snapshot,
        period=period,
        snapshot_id=snapshot_id,
        contribution_account=contribution_account,
    )
    exponent = snapshot.currency.exponent
    identity = account_ids or {}
    cells: list[ModelCellRecord] = []
    for ordinal, cell in enumerate(sorted(pack.cells, key=lambda item: item.cell_key)):
        if cell.account_id is None:
            stored_account = None
        else:
            try:
                stored_account = identity[cell.account_id]
            except KeyError as error:
                raise ValueError(
                    f"kernel cell {cell.cell_key!r} names account code "
                    f"{cell.account_id!r}, which has no stored account id"
                ) from error
        cells.append(
            ModelCellRecord(
                snapshot_id=snapshot_id,
                cell_key=cell.cell_key,
                metric_identity=cell.metric_identity,
                account_id=stored_account,
                period_id=cell.period,
                currency=cell.currency,
                unit_kind=cell.unit.kind.value,
                unit_scale=cell.unit.scale,
                comparison_basis=cell.comparison_basis.value,
                direction=cell.direction.value,
                value_text="" if cell.value is None else canonical_decimal(cell.value),
                value_minor=(
                    _value_minor(cell.value, exponent)
                    if cell.unit.kind is UnitKind.CURRENCY
                    else None
                ),
                formula=None,
                lineage_json=canonical_json(
                    _lineage(cell, snapshot, snapshot_id=snapshot_id, batch_metadata=batch_metadata)
                ),
                ordinal=ordinal,
                value_reason=cell.value_reason,
            )
        )
    return tuple(cells)
