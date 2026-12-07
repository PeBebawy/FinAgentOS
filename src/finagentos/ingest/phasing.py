"""Annual budget phasing (FR-5).

An annual budget amount is optionally phased across the twelve calendar
months of its year.  The ``equal_split`` rule is exact and deterministic:

* the year amount is split into twelve equal *minor-unit* shares;
* the remainder — 0 to 11 minor units, or 0 to -11 for a negative amount —
  is distributed one minor unit at a time to the earliest months, so the
  twelve monthly amounts always sum back to the annual amount exactly
  (AGENTS.md rule 6: the same input always produces the same output, and
  no rounding is invented mid-computation).

No phasing happens for monthly budget mappings: their rows already carry a
month.
"""

from __future__ import annotations

from finagentos.ingest.validation import ParsedRow, RowOutcome

__all__ = ["phase_annual_row"]


def phase_annual_row(outcome: RowOutcome, *, year: int) -> list[RowOutcome]:
    """Expand one annual budget outcome into twelve monthly outcomes.

    Args:
        outcome: the accepted annual row outcome.
        year: the four-digit year the annual amount belongs to.

    Returns:
        Twelve outcomes, one per month ``YYYY-01`` .. ``YYYY-12``, whose
        amounts sum exactly to the annual amount.  Row ids carry a
        ``-mMM`` suffix so each month has its own stable identity.
    """
    if outcome.amount_minor is None:
        return [outcome]
    amount = outcome.amount_minor
    base, remainder = divmod(amount, 12)
    results: list[RowOutcome] = []
    for month in range(1, 13):
        monthly = base + (1 if month <= remainder else 0)
        row = outcome.row
        phased = ParsedRow(
            source=row.source,
            row_id=f"{row.row_id}-m{month:02d}",
            account_text=row.account_text,
            period_text=f"{year:04d}-{month:02d}",
            amount=row.amount,
            currency_text=row.currency_text,
            description=row.description,
            findings=row.findings,
            dimensions=row.dimensions,
            monthly_key=f"{year:04d}-{month:02d}",
        )
        results.append(
            RowOutcome(
                row=phased,
                findings=outcome.findings,
                status=outcome.status,
                amount_minor=monthly,
            )
        )
    return results
