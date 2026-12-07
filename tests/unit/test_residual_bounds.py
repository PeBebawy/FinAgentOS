"""Phase 2: presentation-rounding residual bounds are tight and signed.

The PRD states ``<= 1`` for two components and ``<= 1.5`` for three.  The
actual residual of ``n`` independently half-up-rounded components is an
integer count of minor units; the tight bound proven in
``residual_bound_minor_units`` is ``floor(n/2)``.  These tests exercise
positive, negative, mixed-sign and exact half-up ties, and show that the
tight bound is attained — so it is not merely a loose ceiling.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext
from itertools import product

import pytest

from finagentos.kernel.decomposition import residual_bound_minor_units

#: Fractional parts in quarter-minor-unit steps, including both tie signs.
_PARTS: tuple[Decimal, ...] = tuple(
    Decimal(value) / Decimal(4) for value in (-3, -2, -1, 0, 1, 2, 3)
)


def _round(value: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 40
        context.rounding = ROUND_HALF_UP
        return value.quantize(Decimal(1))


def _residual(parts: tuple[Decimal, ...]) -> Decimal:
    total = sum(parts, Decimal(0))
    return _round(total) - sum((_round(part) for part in parts), Decimal(0))


def test_tight_bound_is_attained_and_never_exceeded() -> None:
    for count in (1, 2, 3, 4):
        observed: set[Decimal] = set()
        for parts in product(_PARTS, repeat=count):
            residual = _residual(parts)
            assert abs(residual) <= residual_bound_minor_units(count), parts
            observed.add(residual)
        assert max(abs(value) for value in observed) == residual_bound_minor_units(count)


def test_positive_half_up_ties_cancel_one_unit() -> None:
    # 0.5 + 0.5 = 1.0 exactly; rounding each component away from zero gives
    # 2 minor units, so the reported residual is -1.
    parts = (Decimal("0.5"), Decimal("0.5"))
    assert _residual(parts) == Decimal(-1)
    assert abs(_residual(parts)) <= residual_bound_minor_units(2)


def test_negative_half_up_ties_cancel_one_unit() -> None:
    # -0.5 + -0.5 = -1.0 exactly; each tie rounds to -1, so residual is +1.
    parts = (Decimal("-0.5"), Decimal("-0.5"))
    assert _residual(parts) == Decimal(1)
    assert abs(_residual(parts)) <= residual_bound_minor_units(2)


def test_mixed_sign_half_up_ties_reconcile_exactly() -> None:
    parts = (Decimal("0.5"), Decimal("-0.5"))
    assert _residual(parts) == Decimal(0)


def test_three_component_residual_cannot_reach_one_and_a_half() -> None:
    # The old ``n/2`` ceiling allowed 1.5 for three components; the integer
    # residual cannot reach it, so a 1.5 result would signal an arithmetic
    # defect rather than a rounding artefact.
    for parts in product(_PARTS, repeat=3):
        assert abs(_residual(parts)) <= Decimal(1)
    assert residual_bound_minor_units(3) == Decimal(1)


def test_bound_rejects_non_positive_and_boolean_counts() -> None:
    with pytest.raises(ValueError):
        residual_bound_minor_units(0)
    with pytest.raises(ValueError):
        residual_bound_minor_units(-1)
    with pytest.raises(ValueError):
        residual_bound_minor_units(True)
