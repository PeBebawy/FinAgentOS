"""Compact, authoritative claim descriptors for financial tool output.

The verifier resolves a claim's ``evidence.cell_ids`` by exact cell key.  A
tool therefore has to return the *evidence key* (not only a metric identity),
together with every identity field the claim contract requires.  Returning a
metric identity that merely looks like a cell key is a contract bug: the model
cannot know the difference and a correct reading of the tool output still
fails verification with ``unknown_cell_id``.

This module is the single place that renders that descriptor.  It copies every
value from the authenticated :class:`~finagentos.verify.fact_pack.FactCell`;
it never computes a financial number and never invents an identity.  A role
whose cell is absent from the pack is a contract error, not a descriptor with
``None``.

The descriptor deliberately uses the claim contract's own field names so a
model can copy it into a ``claim_type: fact`` payload without translation::

    {"claim_type": "fact", "cell_key": ..., "metric_identity": ...,
     "account": ..., "period": ..., "currency": ..., "unit": {...},
     "comparison_basis": ..., "direction": ..., "value": ...,
     "evidence": {"cell_ids": [...], "row_ids": []}}

``value`` is the canonical decimal string (never a JSON float).  A cell the
kernel reports as unavailable keeps ``value: null`` and its explicit reason;
it is never rendered as zero.  A model must report it as unavailable.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from finagentos.agent.errors import ToolExecutionError
from finagentos.domain.canonical import canonical_decimal
from finagentos.verify.fact_pack import FactCell, FactPack

__all__ = [
    "claim_cell",
    "claim_cells",
    "contribution_cell_keys",
    "decomposition_cell_keys",
    "leaf_cell_keys",
    "require_cell",
]


def require_cell(pack: FactPack, cell_key: str, *, role: str) -> FactCell:
    """Return one authenticated cell, or refuse the whole tool result.

    Raises:
        ToolExecutionError: the cell is not part of this authenticated pack,
            so no verifiable claim can be built from it.
    """
    cell = pack.cell(cell_key)
    if cell is None:
        raise ToolExecutionError(
            f"the authenticated evidence pack has no cell {cell_key!r} for role "
            f"{role!r}; no verifiable claim can be returned",
            code="E_TOOL_UNSUPPORTED_METRIC",
        )
    return cell


def claim_cell(
    cell: FactCell,
    *,
    role: str,
    label: str | None = None,
    account_name: str | None = None,
) -> dict[str, object]:
    """Render one authenticated cell as claim-construction metadata.

    Compact on purpose: a tool that emits hundreds of cells must not double
    the model's context.  ``label``/``account_name`` are accepted for callers
    that already render them but are not repeated here; the enclosing tool
    record carries the human label.
    """
    descriptor: dict[str, object] = {
        "role": role,
        "metric_identity": cell.metric_identity,
        "cell_key": cell.cell_key,
        "account": cell.account_id,
        "period": cell.period,
        "currency": cell.currency,
        "unit": {"kind": cell.unit.kind.value, "scale": cell.unit.scale},
        "comparison_basis": cell.comparison_basis.value,
        "direction": cell.direction.value,
        "value": None if cell.value is None else canonical_decimal(cell.value),
        "evidence": {"cell_ids": [cell.cell_key]},
    }
    if cell.value is None:
        descriptor["value_reason"] = cell.value_reason
    return descriptor


def claim_cells(
    pack: FactPack,
    keys: Mapping[str, str],
    *,
    labels: Mapping[str, str] | None = None,
    account_name: str | None = None,
) -> list[dict[str, object]]:
    """Render the authenticated descriptors of ``role -> cell key``, in order."""
    descriptors: list[dict[str, object]] = []
    for role, cell_key in keys.items():
        cell = require_cell(pack, cell_key, role=role)
        descriptors.append(
            claim_cell(
                cell,
                role=role,
                label=None if labels is None else labels.get(role),
                account_name=account_name,
            )
        )
    return descriptors


def leaf_cell_keys(cell_key: str) -> dict[str, str]:
    """Return the stored fact-cell keys of one P&L line's four roles.

    ``cell_key`` is the kernel line key (``YYYY-MM:<kind>:<code>``); the stored
    snapshot cells append the role suffix.  The variance cell intentionally
    keeps the base identity, matching the kernel's documented claim identity.
    """
    return {
        "actual": f"{cell_key}:actual",
        "budget": f"{cell_key}:budget",
        "variance": f"{cell_key}:variance",
        "percentage": f"{cell_key}:pct",
    }


def contribution_cell_keys(contribution_id: str) -> dict[str, str]:
    """Return the signed-impact evidence key of one ranked contribution."""
    return {"impact": f"{contribution_id}:impact"}


def decomposition_cell_keys(cell_key: str, roles: Sequence[str]) -> dict[str, str]:
    """Return the evidence keys of one rate/volume decomposition."""
    return {role: f"{cell_key}:{role}" for role in roles}
