"""Deterministic, evidence-grounded financial commentary (Phase D/E).

The commentary must explain performance without inventing a financial value.
Values in these tests are deliberately different from the Northwind golden
references so a hardcoded sentence cannot pass.
"""

from __future__ import annotations

from decimal import Decimal

from finagentos.agent.commentary import build_financial_commentary
from finagentos.agent.response import render_verified_fact
from finagentos.agent.response_types import VerifiedFact
from finagentos.verify.claims import FinancialClaim, parse_claim


def _fact(
    identity: str,
    value: str,
    *,
    unit: str = "currency",
    direction: str = "n_a",
    account: str | None = None,
    account_name: str | None = None,
    period: str = "2026-11",
    currency: str = "EUR",
) -> VerifiedFact:
    return VerifiedFact(
        claim_id=f"c-{identity}",
        metric_identity=identity,
        account_id=account,
        period=period,
        currency=currency,
        comparison_basis="budget_vs_actual",
        direction=direction,
        value=value,
        unit=unit,
        text="",
        cell_ids=(f"cell-{identity}",),
        account_name=account_name,
    )


def test_a_favourable_variance_on_a_loss_never_implies_profitability() -> None:
    facts = (
        _fact("aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:actual", "-12500"),
        _fact(
            "aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:variance",
            "900",
            direction="favourable",
        ),
    )
    statements = build_financial_commentary(facts)
    assert "Operating result for November 2026 was a loss of EUR 12,500.00." in statements
    assert any("remained a loss" in statement for statement in statements)
    assert not any("profitable" in statement for statement in statements)


def test_a_favourable_variance_without_the_level_does_not_assert_the_result() -> None:
    facts = (
        _fact(
            "aggregate:pnl:month:gross_profit:2026-11:actual_vs_budget:variance",
            "700",
            direction="favourable",
        ),
    )
    statements = build_financial_commentary(facts)
    assert any("does not by itself establish" in statement for statement in statements)


def test_a_margin_difference_is_percentage_points_not_a_percent_change() -> None:
    facts = (
        _fact(
            "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:difference",
            "0.0303534303534303534303534304",
            unit="ratio",
            direction="favourable",
        ),
    )
    statements = build_financial_commentary(facts)
    assert statements == ("Gross margin improved by 3.04 percentage points against budget.",)
    assert "%" not in statements[0]


def test_a_negative_operating_margin_is_stated_as_negative() -> None:
    facts = (
        _fact(
            "aggregate:margin:month:operating_margin:2026-11:actual_vs_budget:actual",
            "-0.4591476091476091476091476091",
            unit="ratio",
        ),
    )
    statements = build_financial_commentary(facts)
    assert statements == ("Operating margin for November 2026 was negative at -45.91%.",)


def test_margin_difference_reports_the_remaining_negative_level() -> None:
    facts = (
        _fact(
            "aggregate:margin:month:operating_margin:2026-11:actual_vs_budget:actual",
            "-0.31",
            unit="ratio",
        ),
        _fact(
            "aggregate:margin:month:operating_margin:2026-11:actual_vs_budget:difference",
            "0.02",
            unit="ratio",
            direction="favourable",
        ),
    )
    statements = build_financial_commentary(facts)
    assert any(
        "improved by 2.00 percentage points" in statement
        and "remained negative at -31.00%" in statement
        for statement in statements
    )


def test_contribution_commentary_names_only_a_unique_largest_signed_impact() -> None:
    facts = (
        _fact(
            "contribution:2026-11:contribution:operating_result:REV-SUB:impact",
            "4100",
            direction="favourable",
            account="REV-SUB",
            account_name="Subscription revenue",
        ),
        _fact(
            "contribution:2026-11:contribution:operating_result:OPX-PEOPLE:impact",
            "-2000",
            direction="unfavourable",
            account="OPX-PEOPLE",
            account_name="Personnel expenses",
        ),
    )
    statements = build_financial_commentary(facts)
    assert any("Subscription revenue had the largest verified favourable" in s for s in statements)
    assert any("Personnel expenses had the largest verified adverse" in s for s in statements)
    assert any("not proven causes" in s for s in statements)


def test_a_tied_largest_contribution_is_not_described_as_unique() -> None:
    facts = tuple(
        _fact(
            f"contribution:2026-11:contribution:operating_result:{account}:impact",
            "500",
            direction="favourable",
            account=account,
            account_name=name,
        )
        for account, name in (("REV-LIC", "Licence revenue"), ("REV-PARTNER", "Partner revenue"))
    )
    statements = build_financial_commentary(facts)
    assert not any("largest verified favourable" in statement for statement in statements)


def test_decomposition_commentary_keeps_the_causal_limit() -> None:
    facts = (
        _fact(
            "decomposition:REV-SUB:2026-11:rate",
            "1100",
            direction="favourable",
            account="REV-SUB",
            account_name="Subscription revenue",
        ),
    )
    statements = build_financial_commentary(facts)
    assert any("rate effect on Subscription revenue was EUR 1,100.00" in s for s in statements)
    assert any("not a proven cause" in s for s in statements)


def test_two_verified_period_actuals_may_say_unchanged_without_a_new_number() -> None:
    facts = (
        _fact(
            "pnl:leaf:REV-SUB:2026-11:actual",
            "34100",
            account="REV-SUB",
            account_name="Subscription revenue",
            period="2026-11",
        ),
        _fact(
            "pnl:leaf:REV-SUB:2026-10:actual",
            "34100",
            account="REV-SUB",
            account_name="Subscription revenue",
            period="2026-10",
        ),
    )
    statements = build_financial_commentary(facts)
    assert statements == (
        "Subscription revenue was unchanged at EUR 34,100.00 in November 2026 and October 2026.",
    )


def _claim(identity: str, value: str, **overrides: object) -> FinancialClaim:
    payload: dict[str, object] = {
        "claim_id": "c1",
        "claim_type": "fact",
        "text": "verified",
        "value": value,
        "metric_identity": identity,
        "account": None,
        "period": "2026-11",
        "currency": "EUR",
        "unit": {"kind": "ratio", "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": "favourable",
        "evidence": {"cell_ids": ["cell"], "row_ids": []},
    }
    payload.update(overrides)
    return parse_claim(payload)


def test_verified_fact_rendering_distinguishes_a_level_from_a_difference() -> None:
    level = _claim(
        "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:actual",
        "0.7803534303534303534303534304",
        comparison_basis="none",
        direction="n_a",
    )
    difference = _claim(
        "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:difference",
        "0.0303534303534303534303534304",
    )
    level_text = render_verified_fact(level).text
    difference_text = render_verified_fact(difference).text
    assert "78.04%" in level_text
    assert "3.04 percentage points" in difference_text
    assert render_verified_fact(difference).unit == "percentage_points"


def test_commentary_uses_no_number_that_is_not_a_verified_fact() -> None:
    facts = (
        _fact("aggregate:pnl:month:revenue:2026-11:actual_vs_budget:actual", "52750"),
        _fact(
            "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:variance",
            "5250",
            direction="favourable",
        ),
    )
    statements = build_financial_commentary(facts)
    allowed = {Decimal("52750"), Decimal("5250")}
    for statement in statements:
        for token in statement.replace("EUR", "").replace(",", "").split():
            cleaned = token.rstrip(".")
            if cleaned and cleaned.lstrip("-").replace(".", "").isdigit():
                assert Decimal(cleaned) in allowed, statement
