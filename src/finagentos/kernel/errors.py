"""Error taxonomy for the deterministic kernel.

The kernel is the only component that computes a financial value (AGENTS.md
rule 8), so its failure modes are their own category, distinct from the
domain value errors and the storage errors:

* :class:`DataIntegrityError` — the inputs would double-count: a duplicate
  ``(account, period)`` pair inside one dataset, or a row entered against a
  *derived* account, which the kernel computes itself.
* :class:`AmbiguousDatasetError` — dataset selection is ambiguous and the
  caller did not make it explicit: rows for one ``(account, period)`` spread
  over several import batches inside one dataset, or a comparison basis that
  matches more than one dataset label.
* :class:`CurrencyConsistencyError` — rows of more than one currency would
  be combined; the MVP supports exactly one currency per workspace.
* :class:`UnknownAccountError`, :class:`UnknownBatchError`,
  :class:`DuplicateDatasetLabelError` and
  :class:`InvalidComparisonBasisError` — reference errors on the inputs.

Every kernel error derives from :class:`KernelError` and from a built-in
exception category, mirroring the domain convention.
"""

from __future__ import annotations

__all__ = [
    "AmbiguousDatasetError",
    "CurrencyConsistencyError",
    "DataIntegrityError",
    "DuplicateDatasetLabelError",
    "InvalidComparisonBasisError",
    "KernelError",
    "UnknownAccountError",
    "UnknownBatchError",
    "UnknownDatasetError",
]


class KernelError(Exception):
    """Base class for every error raised by the kernel."""


class DataIntegrityError(KernelError, ValueError):
    """Raised when the inputs would double-count a financial value.

    Covers a duplicate ``(account, period)`` pair inside one dataset and a
    row booked against a derived account (the kernel computes derived
    subtotals itself; entered derived values would count them twice).
    """


class AmbiguousDatasetError(KernelError, ValueError):
    """Raised when dataset selection is ambiguous and no explicit choice was made.

    The kernel never silently combines actual, budget or scenario datasets
    (PRD §7.3): an ``(account, period)`` group that spans several import
    batches inside one dataset, or a basis name that matches more than one
    dataset, must be resolved explicitly by the caller.
    """


class CurrencyConsistencyError(KernelError, ValueError):
    """Raised when a dataset mixes currencies.

    The MVP supports exactly one currency per workspace (PRD §7.1); a
    mixed-currency dataset is refused, never silently combined.
    """


class UnknownAccountError(KernelError, ValueError):
    """Raised when a row references an account outside the chart of accounts."""


class UnknownBatchError(KernelError, ValueError):
    """Raised when a selected import batch does not exist."""


class UnknownDatasetError(KernelError, ValueError):
    """Raised when a driver assumption names a dataset the snapshot does not hold."""


class DuplicateDatasetLabelError(KernelError, ValueError):
    """Raised when two datasets carry the same label."""


class InvalidComparisonBasisError(KernelError, ValueError):
    """Raised when a comparison basis is not a dataset of the snapshot."""
