"""Account classification and variance favourability tests.

Covers PRD §7.3 (sign conventions, the single source of favourability) and
AC-3.6 (operating result is profit-type).

Expected labels are derived from the sign-convention table, not from the
implementation: a positive profit-type variance is Favourable, a positive
cost-type variance is Unfavourable, and zero is Neutral in both directions.
"""

from __future__ import annotations

import decimal

import pytest

from finagentos.domain.accounts import Account, AccountCategory, AccountType, SignRule
from finagentos.domain.errors import InvalidAccountError
from finagentos.domain.variance import Favourability, classify_variance, variance_amount

D = decimal.Decimal


# -- account classification ----------------------------------------------


def test_revenue_account_is_profit_type() -> None:
    """Revenue implies the profit-type sign rule."""
    account = Account(code="REV-001", name="Subscription revenue", account_type=AccountType.REVENUE)
    assert account.effective_sign_rule is SignRule.PROFIT_TYPE
    assert account.is_profit_type
    assert not account.is_cost_type


def test_cogs_account_is_cost_type() -> None:
    """COGS implies the cost-type sign rule."""
    account = Account(code="COGS-001", name="Hosting", account_type=AccountType.COGS)
    assert account.effective_sign_rule is SignRule.COST_TYPE
    assert account.is_cost_type


def test_opex_account_is_cost_type_and_needs_a_category() -> None:
    """Operating expenses are cost-type and must declare a category."""
    account = Account(
        code="OPEX-001",
        name="Cloud infrastructure",
        account_type=AccountType.OPEX,
        category=AccountCategory.INFRASTRUCTURE,
    )
    assert account.effective_sign_rule is SignRule.COST_TYPE


def test_opex_account_without_a_category_is_refused() -> None:
    """An opex account without a category is invalid."""
    with pytest.raises(InvalidAccountError):
        Account(code="OPEX-002", name="People", account_type=AccountType.OPEX)


def test_gross_profit_account_is_profit_type_and_derived() -> None:
    """Gross profit is a derived profit-type account."""
    account = Account(
        code="GP-001",
        name="Gross profit",
        account_type=AccountType.GROSS_PROFIT,
        derived=True,
    )
    assert account.effective_sign_rule is SignRule.PROFIT_TYPE
    assert account.derived


def test_gross_profit_account_must_be_derived() -> None:
    """Gross profit is computed, never entered."""
    with pytest.raises(InvalidAccountError):
        Account(
            code="GP-002",
            name="Gross profit",
            account_type=AccountType.GROSS_PROFIT,
            derived=False,
        )


def test_other_account_requires_a_reason_and_an_explicit_sign_rule() -> None:
    """An 'other' account declares both its reason and its sign rule."""
    account = Account(
        code="OTH-001",
        name="One-off adjustment",
        account_type=AccountType.OTHER,
        sign_rule=SignRule.COST_TYPE,
        reason="Non-recurring write-off",
    )
    assert account.effective_sign_rule is SignRule.COST_TYPE


def test_other_account_without_a_reason_is_refused() -> None:
    """An 'other' account without a reason is invalid."""
    with pytest.raises(InvalidAccountError):
        Account(
            code="OTH-002",
            name="One-off adjustment",
            account_type=AccountType.OTHER,
            sign_rule=SignRule.COST_TYPE,
        )


def test_other_account_without_a_sign_rule_is_refused() -> None:
    """An 'other' account declares its economics explicitly."""
    with pytest.raises(InvalidAccountError):
        Account(
            code="OTH-003",
            name="One-off adjustment",
            account_type=AccountType.OTHER,
            reason="Non-recurring write-off",
        )


def test_a_typed_account_may_not_override_its_sign_rule() -> None:
    """Revenue may not be declared cost-type."""
    with pytest.raises(InvalidAccountError):
        Account(
            code="REV-002",
            name="Services revenue",
            account_type=AccountType.REVENUE,
            sign_rule=SignRule.COST_TYPE,
        )


def test_amounts_are_stored_positive_in_their_own_type() -> None:
    """Revenue and cost accounts both store positive amounts (PRD §7.3)."""
    revenue = Account(code="REV-003", name="Revenue", account_type=AccountType.REVENUE)
    cogs = Account(code="COGS-002", name="COGS", account_type=AccountType.COGS)
    assert revenue.stores_positive_amounts
    assert cogs.stores_positive_amounts


# -- favourability --------------------------------------------------------


def test_positive_profit_variance_is_favourable() -> None:
    """Revenue above budget is favourable."""
    assert classify_variance(D("100"), SignRule.PROFIT_TYPE) is Favourability.FAVOURABLE


def test_negative_profit_variance_is_unfavourable() -> None:
    """Revenue below budget is unfavourable."""
    assert classify_variance(D("-100"), SignRule.PROFIT_TYPE) is Favourability.UNFAVOURABLE


def test_positive_cost_variance_is_unfavourable() -> None:
    """Costs above budget are unfavourable."""
    assert classify_variance(D("100"), SignRule.COST_TYPE) is Favourability.UNFAVOURABLE


def test_negative_cost_variance_is_favourable() -> None:
    """Costs below budget are favourable."""
    assert classify_variance(D("-100"), SignRule.COST_TYPE) is Favourability.FAVOURABLE


@pytest.mark.parametrize("sign_rule", [SignRule.PROFIT_TYPE, SignRule.COST_TYPE])
def test_zero_variance_is_neutral_in_both_directions(sign_rule: SignRule) -> None:
    """A variance of exactly zero is neutral whatever the metric type."""
    assert classify_variance(D("0"), sign_rule) is Favourability.NEUTRAL
    assert classify_variance(D("0.00"), sign_rule) is Favourability.NEUTRAL
    assert classify_variance(D("-0.00"), sign_rule) is Favourability.NEUTRAL


def test_operating_result_variance_is_profit_type() -> None:
    """A positive operating-result variance is favourable (AC-3.6)."""
    operating_result = Account(
        code="OP-001",
        name="Operating result",
        account_type=AccountType.GROSS_PROFIT,
        derived=True,
    )
    assert operating_result.is_profit_type
    variance = variance_amount(D("1200"), D("1000"))
    assert classify_variance(variance, operating_result.effective_sign_rule) is (
        Favourability.FAVOURABLE
    )
    negative = variance_amount(D("800"), D("1000"))
    assert classify_variance(negative, operating_result.effective_sign_rule) is (
        Favourability.UNFAVOURABLE
    )


def test_variance_is_actual_minus_budget() -> None:
    """Variance is always actual - budget on the natural sign of the metric."""
    assert variance_amount(D("1200"), D("1000")) == D("200")
    assert variance_amount(D("800"), D("1000")) == D("-200")
    assert variance_amount(D("1000"), D("1000")) == D("0")


def test_classifying_a_non_finite_variance_is_refused() -> None:
    """NaN has no favourability."""
    with pytest.raises(ValueError):
        classify_variance(D("NaN"), SignRule.PROFIT_TYPE)
