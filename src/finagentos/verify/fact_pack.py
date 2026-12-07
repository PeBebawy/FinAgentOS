"""The immutable fact pack a verifier compares claims against.

A fact pack is a bounded, immutable view of the authoritative model cells
plus the source row ids that may be cited.  It is not a second calculation:
every value is copied from kernel output (or from a stored ``ModelCell``),
and the pack carries the snapshot id, state digest and dataset identity so a
verdict can always be replayed (ARCHITECTURE.md §9.3, §9.4).

The verifier never imports the storage layer; callers pass this in-memory
pack.  Trusted construction from a persisted snapshot or kernel output lives
in :mod:`finagentos.verify.fact_pack_builder`, and durable persistence of
verdicts lives in :mod:`finagentos.verify.ledger`.
"""

from __future__ import annotations

import decimal
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Final

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.context import WORKING_PRECISION
from finagentos.domain.errors import DomainError
from finagentos.domain.periods import Period
from finagentos.domain.serialization import canonical_json_bytes, sha256_hexdigest
from finagentos.verify.claims import (
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Unit,
)

__all__ = ["FactCell", "FactPack", "FactPackProvenance"]


#: The provenance of a fact pack.  Only the two trusted provenances may be
#: used by the production verification and reporting path; a pack built
#: directly by a caller is ``unattested`` and can never be promoted.
class FactPackProvenance(StrEnum):
    """Where a fact pack's values came from."""

    UNATTESTED = "unattested"
    SNAPSHOT_VERIFIED = "snapshot_verified"
    KERNEL_DERIVED = "kernel_derived"

    def __str__(self) -> str:
        """Return the wire value of the provenance."""
        return self.value


#: A module-private seal.  A caller can construct a dataclass with any public
#: field, but cannot obtain this object through the public API, so
#: ``FactPack.is_authenticated`` is a capability, not a caller-supplied flag.
_TRUSTED_SEAL: Final[object] = object()

#: Significant digits accepted for a claim or cell value.  The working
#: precision is 28 digits (PRD §7.1); a value carrying more digits could not
#: have been produced by the kernel and is refused rather than rounded.
MAX_VALUE_DIGITS: Final[int] = WORKING_PRECISION


def _check_precision(value: Decimal, what: str) -> None:
    """Refuse a value carrying more than the working precision."""
    digits = len(value.as_tuple().digits)
    if digits > MAX_VALUE_DIGITS:
        raise ValueError(
            f"{what} carries {digits} significant digits; the working precision is "
            f"{MAX_VALUE_DIGITS}"
        )


def _exact_value(value: object) -> Decimal:
    """Return a finite exact decimal, refusing binary floating point."""
    if isinstance(value, (bool, float)):
        raise ValueError("cell value must be an exact Decimal")
    if not isinstance(value, Decimal):
        raise ValueError(f"cell value must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError("cell value must be finite")
    _check_precision(value, "cell value")
    if value.is_zero() and value.is_signed():
        return Decimal("0")
    return value


def _currency_code(value: object) -> str:
    """Validate a three-letter uppercase currency code."""
    if (
        not isinstance(value, str)
        or len(value) != 3
        or not value.isalpha()
        or value != value.upper()
    ):
        raise ValueError("currency must be a three-letter uppercase ISO 4217 code")
    return value


def _non_empty(value: object, name: str) -> str:
    """Return a required non-empty string."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


@dataclass(frozen=True, slots=True)
class FactCell:
    """One authoritative model cell (the unit of evidence).

    ``value`` is ``None`` only when the kernel explicitly reports that no
    value exists — for example the percentage of a zero-budget variance
    (``zero_budget``) or an undefined margin.  A missing value is never
    replaced by zero.
    """

    snapshot_id: str
    cell_key: str
    metric_identity: str
    account_id: str | None
    period: str
    currency: str
    unit: Unit
    comparison_basis: ComparisonBasis
    direction: Direction
    value: Decimal | None
    dataset_id: str
    value_reason: str | None = None
    #: The import rows this cell is authorised to cite, copied from the
    #: kernel/storage lineage.  A citation is evidence only when it belongs
    #: to the cited fact; an unbound row can never be used to decorate it.
    evidence_row_ids: tuple[str, ...] = ()
    #: The import batches and source-file hashes behind those rows.
    lineage_batch_ids: tuple[str, ...] = ()
    lineage_source_sha256s: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the cell and its unavailable-value contract."""
        _non_empty(self.snapshot_id, "snapshot id")
        _non_empty(self.cell_key, "cell key")
        _non_empty(self.metric_identity, "metric identity")
        if self.account_id is not None:
            _non_empty(self.account_id, "account id")
        _non_empty(self.period, "period")
        try:
            Period.from_key(self.period)
        except DomainError as error:
            raise ValueError(f"period is not a valid YYYY-MM key: {self.period!r}") from error
        _currency_code(self.currency)
        if not isinstance(self.unit, Unit):
            raise ValueError("unit must be a Unit")
        if not isinstance(self.comparison_basis, ComparisonBasis):
            raise ValueError("comparison basis must be a ComparisonBasis")
        if not isinstance(self.direction, Direction):
            raise ValueError("direction must be a Direction")
        _non_empty(self.dataset_id, "dataset id")
        if len(set(self.evidence_row_ids)) != len(self.evidence_row_ids):
            raise ValueError("a cell cannot cite the same source row twice")
        for row_id in self.evidence_row_ids:
            _non_empty(row_id, "evidence row id")
        for name, values in (
            ("lineage batch id", self.lineage_batch_ids),
            ("lineage source SHA-256", self.lineage_source_sha256s),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"a cell cannot carry a duplicate {name}")
            for value in values:
                _non_empty(value, name)
        # Evidence is a set, not a sequence: normalise its order so the
        # fact-pack digest is independent of the emitter's iteration order.
        object.__setattr__(self, "evidence_row_ids", tuple(sorted(self.evidence_row_ids)))
        object.__setattr__(self, "lineage_batch_ids", tuple(sorted(self.lineage_batch_ids)))
        object.__setattr__(
            self, "lineage_source_sha256s", tuple(sorted(self.lineage_source_sha256s))
        )
        if self.value is None:
            if not isinstance(self.value_reason, str) or not self.value_reason:
                raise ValueError("an unavailable cell value requires a value reason")
        else:
            object.__setattr__(self, "value", _exact_value(self.value))
            if self.value_reason is not None:
                raise ValueError("an available cell value must not carry a value reason")

    @property
    def identity(self) -> ComparisonIdentity:
        """Return this cell's comparison identity."""
        return ComparisonIdentity(
            metric_identity=self.metric_identity,
            account_id=self.account_id,
            period=self.period,
            currency=self.currency,
            unit=self.unit,
            comparison_basis=self.comparison_basis,
            direction=self.direction,
        )

    @property
    def has_value(self) -> bool:
        """Return whether the kernel produced a value for this cell."""
        return self.value is not None


@dataclass(frozen=True, slots=True)
class FactPack:
    """An immutable set of model cells belonging to one snapshot.

    Args:
        snapshot_id: the immutable snapshot the cells come from.
        state_digest: the kernel/storage digest of that snapshot.
        model_version: the model version recorded for the cells.
        cells: the cells, each with a unique ``cell_key``.
        row_ids: the source import row ids that claims may cite.
    """

    snapshot_id: str
    state_digest: str
    model_version: str
    cells: tuple[FactCell, ...]
    row_ids: tuple[str, ...] = ()
    #: Per-cell evidence binding: ``((cell_key, (row_id, ...)), ...)``.
    #: Empty on a legacy pack built from a bare row set; a pack produced by
    #: the trusted builders always carries it.
    cell_row_ids: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: Where the pack was built.  A caller-built pack is ``unattested``.
    provenance: FactPackProvenance = FactPackProvenance.UNATTESTED
    #: Capability seal set only by :meth:`_trusted`; not a public field.
    _trusted_seal: object | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate snapshot identity and the uniqueness of cell and row ids."""
        _non_empty(self.snapshot_id, "snapshot id")
        _non_empty(self.state_digest, "state digest")
        _non_empty(self.model_version, "model version")
        keys = [cell.cell_key for cell in self.cells]
        if len(set(keys)) != len(keys):
            raise ValueError("fact pack contains duplicate cell keys")
        for cell in self.cells:
            if cell.snapshot_id != self.snapshot_id:
                raise ValueError(
                    f"cell {cell.cell_key!r} belongs to snapshot {cell.snapshot_id!r}, "
                    f"not {self.snapshot_id!r}"
                )
        if len(set(self.row_ids)) != len(self.row_ids):
            raise ValueError("fact pack contains duplicate row ids")
        for row_id in self.row_ids:
            _non_empty(row_id, "row id")
        bound_keys = [key for key, _rows in self.cell_row_ids]
        if len(set(bound_keys)) != len(bound_keys):
            raise ValueError("fact pack binds evidence for a cell more than once")
        known_keys = set(keys)
        for key, rows in self.cell_row_ids:
            if key not in known_keys:
                raise ValueError(f"evidence binding names unknown cell {key!r}")
            if len(set(rows)) != len(rows):
                raise ValueError(f"evidence binding for {key!r} contains duplicate row ids")
            for row_id in rows:
                _non_empty(row_id, "evidence row id")
                if row_id not in self.row_ids:
                    raise ValueError(
                        f"evidence binding for {key!r} names row {row_id!r} "
                        "that is not present in the pack"
                    )

    @classmethod
    def build(
        cls,
        *,
        snapshot_id: str,
        state_digest: str,
        model_version: str,
        cells: Iterable[FactCell],
        row_ids: Iterable[str] = (),
        cell_row_ids: Mapping[str, Iterable[str]] | None = None,
    ) -> FactPack:
        """Build a fact pack, sorting cells and evidence for determinism.

        Evidence is bound in two ways:

        * a cell may carry ``evidence_row_ids`` copied from lineage;
        * the caller may pass an explicit ``cell_row_ids`` mapping.

        The two are merged.  ``row_ids`` remains the authoritative set of
        rows present in the pack; bound rows are always included in it, so a
        pack can never bind a row it does not contain.
        """
        ordered = tuple(sorted(cells, key=lambda cell: cell.cell_key))
        binding: dict[str, set[str]] = {}
        for cell in ordered:
            if cell.evidence_row_ids:
                binding.setdefault(cell.cell_key, set()).update(cell.evidence_row_ids)
        if cell_row_ids is not None:
            known = {cell.cell_key for cell in ordered}
            for key, rows in cell_row_ids.items():
                if key not in known:
                    raise ValueError(f"evidence binding names unknown cell {key!r}")
                binding.setdefault(key, set()).update(rows)
        bound_rows = {row_id for rows in binding.values() for row_id in rows}
        all_rows = set(row_ids) | bound_rows
        normalized = tuple((key, tuple(sorted(rows))) for key, rows in sorted(binding.items()))
        return cls(
            snapshot_id=snapshot_id,
            state_digest=state_digest,
            model_version=model_version,
            cells=ordered,
            row_ids=tuple(sorted(all_rows)),
            cell_row_ids=normalized,
        )

    def cell(self, cell_key: str) -> FactCell | None:
        """Return the cell with exactly this key, or ``None``."""
        for cell in self.cells:
            if cell.cell_key == cell_key:
                return cell
        return None

    def has_row(self, row_id: str) -> bool:
        """Return whether the source row id exists in this pack."""
        return row_id in self.row_ids

    def rows_for_cell(self, cell_key: str) -> frozenset[str]:
        """Return the source rows bound to one cell (empty when unbound)."""
        for key, rows in self.cell_row_ids:
            if key == cell_key:
                return frozenset(rows)
        return frozenset()

    @property
    def has_bound_evidence(self) -> bool:
        """Return whether this pack carries per-cell evidence lineage."""
        return bool(self.cell_row_ids)

    @property
    def is_authenticated(self) -> bool:
        """Return whether a trusted builder produced this pack.

        The property is a capability, not a caller-supplied boolean: the
        seal object is module-private and only :meth:`_trusted` sets it.
        A hash supplied by a caller is never proof of authenticity.
        """
        return (
            self._trusted_seal is _TRUSTED_SEAL
            and self.provenance
            in (FactPackProvenance.SNAPSHOT_VERIFIED, FactPackProvenance.KERNEL_DERIVED)
            and self.has_bound_evidence
        )

    @classmethod
    def _trusted(
        cls,
        *,
        provenance: FactPackProvenance,
        snapshot_id: str,
        state_digest: str,
        model_version: str,
        cells: Iterable[FactCell],
        row_ids: Iterable[str] = (),
        cell_row_ids: Mapping[str, Iterable[str]] | None = None,
    ) -> FactPack:
        """Build and seal a pack from an authorised source.

        Private by convention and by capability: this is the only way to
        obtain a pack that ``is_authenticated`` reports as true.  Every cell
        receives a binding entry (possibly empty) so a legacy shared-row-set
        pack can never masquerade as authenticated evidence.
        """
        if provenance not in (
            FactPackProvenance.SNAPSHOT_VERIFIED,
            FactPackProvenance.KERNEL_DERIVED,
        ):
            raise ValueError("only snapshot-verified or kernel-derived packs may be trusted")
        pack = cls.build(
            snapshot_id=snapshot_id,
            state_digest=state_digest,
            model_version=model_version,
            cells=cells,
            row_ids=row_ids,
            cell_row_ids=cell_row_ids,
        )
        binding = dict(pack.cell_row_ids)
        for cell in pack.cells:
            binding.setdefault(cell.cell_key, ())
        object.__setattr__(
            pack,
            "cell_row_ids",
            tuple((key, tuple(sorted(rows))) for key, rows in sorted(binding.items())),
        )
        object.__setattr__(pack, "provenance", provenance)
        object.__setattr__(pack, "_trusted_seal", _TRUSTED_SEAL)
        return pack

    @property
    def digest(self) -> str:
        """Return the deterministic SHA-256 digest of the pack."""
        payload: dict[str, object] = {
            "snapshot_id": self.snapshot_id,
            "state_digest": self.state_digest,
            "model_version": self.model_version,
            "provenance": self.provenance.value,
            "row_ids": list(self.row_ids),
            "cell_row_ids": [[key, list(rows)] for key, rows in self.cell_row_ids],
            "cells": [
                {
                    "cell_key": cell.cell_key,
                    "snapshot_id": cell.snapshot_id,
                    "metric_identity": cell.metric_identity,
                    "account_id": cell.account_id,
                    "period": cell.period,
                    "currency": cell.currency,
                    "unit_kind": cell.unit.kind.value,
                    "unit_scale": cell.unit.scale,
                    "comparison_basis": cell.comparison_basis.value,
                    "direction": cell.direction.value,
                    "value": None if cell.value is None else canonical_decimal(cell.value),
                    "value_reason": cell.value_reason,
                    "dataset_id": cell.dataset_id,
                    "evidence_row_ids": list(cell.evidence_row_ids),
                    "lineage_batch_ids": list(cell.lineage_batch_ids),
                    "lineage_source_sha256s": list(cell.lineage_source_sha256s),
                }
                for cell in sorted(self.cells, key=lambda cell: cell.cell_key)
            ],
        }
        return sha256_hexdigest(canonical_json_bytes(payload))


#: Tolerance for a percentage claim: 0.1 percentage points, expressed as a
#: ratio because model ratio values use ``1 == 100 %`` (PRD §7.4).
PERCENTAGE_TOLERANCE: Final[Decimal] = Decimal("0.001")


def exact_difference(left: Decimal, right: Decimal) -> Decimal:
    """Return ``left - right`` exactly, independent of the ambient context.

    Subtraction of two finite decimals can require more precision than the
    default 28 digits when their exponents differ.  The context here is wide
    enough for any value the domain layer accepts, and carries no rounding
    trap because the subtraction is exact by construction.
    """
    left_exponent = left.as_tuple().exponent
    right_exponent = right.as_tuple().exponent
    if not isinstance(left_exponent, int) or not isinstance(right_exponent, int):
        raise ValueError("cannot difference a non-finite decimal")
    left_digits = len(left.as_tuple().digits) + abs(left_exponent)
    right_digits = len(right.as_tuple().digits) + abs(right_exponent)
    precision = max(left_digits, right_digits, 1) + 2
    with decimal.localcontext() as context:
        context.prec = precision
        context.rounding = decimal.ROUND_HALF_UP
        return left - right
