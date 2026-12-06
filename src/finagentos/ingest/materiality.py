"""Trailing 12-month materiality medians from import history (AC-2.5, U-10).

The PRD's materiality check compares an imported amount against the
**trailing 12-month median for its account** — history committed by
*earlier* imports, not the file being imported.  Rules implemented here:

* **No look-ahead bias.**  The window for a row in period ``P`` covers the
  twelve months ``P-11 .. P`` — calendar-correct across year transitions
  via :meth:`Period.shift` — and only draws on import rows committed by
  *previous* batches (the current batch is not yet in the database when
  this index is built, so it cannot contaminate the median).  Amounts
  booked in periods **after** ``P`` are never part of the window, so
  future periods cannot influence a historical anomaly check.
* **One comparison basis.**  The index only draws on batches of **one**
  dataset kind (``actual`` or ``budget``), passed by the caller.  Actual
  and budget history is never silently combined (PRD §7.3).
* **Insufficient history.**  With fewer than
  :data:`~finagentos.ingest.validation.MIN_MEDIAN_SAMPLE` (3) accepted
  amounts in the window, the check is **skipped** rather than guessed —
  an import into a fresh workspace raises no warnings (AC-2.1).
* **Zero history median.**  A zero median gives no usable ratio; the
  check is skipped rather than flagging every non-zero amount.
* **No duplicate batches.**  A source is imported once (duplicate imports
  are refused), so each committed file contributes its rows once.  When a
  superseded re-import nonetheless produced a second batch covering the
  same ``(account, period)`` — the situation the kernel refuses as
  :class:`~finagentos.kernel.errors.AmbiguousDatasetError` — the colliding
  period's amounts are **excluded** from the index entirely rather than
  silently combined or averaged.
* **Efficiency.**  The index is built with **one** SQL query over the
  accepted import rows and memoises per ``(account, period)`` medians —
  never one query per row.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Final, Protocol

from finagentos.data.reader import WorkspaceReader
from finagentos.domain.periods import Period

__all__ = ["MATERIALITY_FACTOR", "MIN_MEDIAN_SAMPLE", "MedianProvider", "TrailingMedians"]

#: The trailing window length in months (inclusive of the row's month).
_WINDOW_MONTHS: Final[int] = 12

#: An amount more than 10x the trailing median for its account is a
#: recoverable anomaly: accepted with a warning (AC-2.5, U-10).
MATERIALITY_FACTOR: Final[Decimal] = Decimal(10)

#: Minimum number of same-account amounts in the window needed before the
#: materiality median is meaningful; below this the check is skipped.
MIN_MEDIAN_SAMPLE: Final[int] = 3


class MedianProvider(Protocol):
    """The interface :func:`validate_rows` uses to fetch account medians."""

    def median(self, account_code: str, period_key: str) -> Decimal | None:
        """Return the trailing median for an account and period, or ``None``."""
        ...


class TrailingMedians:
    """Account medians over trailing 12-month windows of import history.

    The index draws on exactly one dataset kind — the kind of the import
    being validated — so actual and budget history is never combined.
    """

    def __init__(self, reader: WorkspaceReader, kind: str) -> None:
        """Build the index with one query over accepted import rows.

        ``kind`` is the dataset kind of the import being validated
        (``actual`` or ``budget``); only batches of that kind contribute.
        """
        rows = reader._connection.execute(
            "SELECT b.id, a.code, r.period_id, r.amount_minor FROM import_row r "
            "JOIN account a ON r.account_id = a.id "
            "JOIN import_batch b ON r.batch_id = b.id "
            "WHERE b.kind = ? AND r.row_status IN ('accepted', 'warning')",
            (kind,),
        ).fetchall()
        # One pass records which batches cover each (account, period); a
        # second pass adds the amounts of unambiguous pairs only.  Amounts
        # for a pair covered by several batches are excluded entirely: a
        # superseded re-import must never distort the median.
        pair_batches: dict[tuple[str, str], set[str]] = {}
        pair_amounts: dict[tuple[str, str], list[int]] = {}
        for batch_id, code, period_id, amount in rows:
            pair = (code, period_id)
            pair_batches.setdefault(pair, set()).add(batch_id)
            pair_amounts.setdefault(pair, []).append(int(amount))
        self._by_account: dict[str, dict[str, list[int]]] = {}
        for (code, period_id), batches in pair_batches.items():
            if len(batches) > 1:
                continue
            self._by_account.setdefault(code, {}).setdefault(period_id, []).extend(
                pair_amounts[(code, period_id)]
            )
        self._cache: dict[tuple[str, str], Decimal | None] = {}

    def median(self, account_code: str, period_key: str) -> Decimal | None:
        """Return the trailing 12-month median, or ``None`` when not computable.

        ``None`` means insufficient history, an ambiguous history, or a
        zero median — the materiality check is skipped in each case.
        """
        key = (account_code, period_key)
        if key in self._cache:
            return self._cache[key]
        period = Period.from_key(period_key)
        amounts: list[int] = []
        for offset in range(_WINDOW_MONTHS):
            # Calendar-correct: shift handles December/January transitions.
            window_key = period.shift(-offset).key
            amounts.extend(self._by_account.get(account_code, {}).get(window_key, ()))
        result: Decimal | None = None
        if len(amounts) >= MIN_MEDIAN_SAMPLE:
            ordered = sorted(amounts)
            middle = len(ordered) // 2
            if len(ordered) % 2 == 1:
                result = Decimal(ordered[middle])
            else:
                result = (Decimal(ordered[middle - 1]) + Decimal(ordered[middle])) / 2
            if result == 0:
                result = None
        self._cache[key] = result
        return result


class _NoHistory:
    """A provider that always reports insufficient history (skips the check)."""

    def median(self, account_code: str, period_key: str) -> Decimal | None:
        """Return ``None``: no history, no check."""
        del account_code, period_key
        return None


#: The provider used when a caller supplies no history (unit tests, fresh
#: workspaces): the materiality check is skipped, never guessed.
NO_HISTORY: Final[MedianProvider] = _NoHistory()
