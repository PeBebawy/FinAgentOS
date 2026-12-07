"""Deterministic narrative for verified claims (B7, AC-6.3 boundary).

A verified claim may carry arbitrary submitted prose.  Only the typed fields
were verified, so the report must not present that prose as an independently
verified statement.  This module renders the verified fact from the typed
claim and the authoritative kernel value using a fixed template; the original
submitted text is preserved in the verification appendix and clearly labelled
as unverified prose.

Nothing here computes a financial value: ``kernel_value`` is copied from the
cited cell by the report builder.
"""

from __future__ import annotations

from decimal import Decimal

from finagentos.report.formatting import format_money, format_percentage, format_ratio
from finagentos.report.model import ClaimView

__all__ = ["verified_statement"]


def _rendered_value(value: Decimal, unit_kind: str, currency: str, exponent: int) -> str:
    """Render one exact value under the presentation rule of its unit."""
    if unit_kind == "currency":
        return f"{currency} {format_money(value, exponent)}"
    if unit_kind == "percent":
        return format_percentage(value)
    if unit_kind == "ratio":
        return format_ratio(value)
    return f"{value:,}" if value == value.to_integral_value() else str(value)


def verified_statement(claim: ClaimView, exponent: int) -> str:
    """Return a deterministic statement of one verified fact.

    The sentence is generated from the typed identity, the value checked
    against the authoritative cell and the kernel's favourability label.  No
    word of the submitted claim text is reused, so a correct number in
    misleading prose cannot make the prose look verified.
    """
    value = claim.kernel_value if claim.kernel_value is not None else claim.value
    rendered = _rendered_value(value, claim.unit_kind, claim.currency, exponent)
    scope = f"account {claim.account_id}" if claim.account_id else "the workspace total"
    return (
        f"{claim.metric_identity} for {scope} in {claim.period} is {rendered} "
        f"(comparison basis {claim.comparison_basis}; "
        f"favourability {claim.direction})."
    )
