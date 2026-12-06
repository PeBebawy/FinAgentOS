"""Chart-of-accounts types, account classification and sign conventions.

PRD §7.3 defines the account model:

* ``account.type`` is one of ``REVENUE``, ``COGS``, ``GROSS_PROFIT`` (derived),
  ``OPEX`` or ``OTHER`` (with a required reason).  ``TAX`` and ``DA`` are
  excluded from the MVP P&L.
* ``account.sign_rule`` is ``profit_type`` or ``cost_type`` and is the
  **single source of favourability** (ARCHITECTURE.md §6).  Revenue, gross
  profit and operating result are profit-type; COGS and operating expenses are
  cost-type.
* Amounts are stored **signed by their economic direction**: revenue is
  positive and costs are positive in the account's own type, so the P&L
  derives revenue - COGS - Opex explicitly instead of summing a mixed-sign
  column.

This module owns those declarations.  It contains no arithmetic on amounts
and no favourability logic: :mod:`finagentos.domain.variance` owns that, and
derives it from the sign rule declared here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from finagentos.domain.errors import InvalidAccountError

__all__ = [
    "Account",
    "AccountCategory",
    "AccountType",
    "SignRule",
]


class AccountType(StrEnum):
    """The type of an account in the chart of accounts (PRD §7.3)."""

    REVENUE = "revenue"
    COGS = "cogs"
    GROSS_PROFIT = "gross_profit"
    OPEX = "opex"
    OTHER = "other"

    def __str__(self) -> str:
        """Return the wire value of the type."""
        return self.value


class AccountCategory(StrEnum):
    """The reporting category of an operating-expense account (PRD §7.3)."""

    PEOPLE = "people"
    INFRASTRUCTURE = "infrastructure"
    SALES_AND_MARKETING = "sales_and_marketing"
    GENERAL_AND_ADMINISTRATION = "general_and_administration"

    def __str__(self) -> str:
        """Return the wire value of the category."""
        return self.value


class SignRule(StrEnum):
    """The rule that decides how a variance is read (PRD §7.3, ARCHITECTURE.md §7).

    ``profit_type`` means a positive variance is an improvement;
    ``cost_type`` means a positive variance is a deterioration.  This
    enumeration is the single source of favourability in the codebase.
    """

    PROFIT_TYPE = "profit_type"
    COST_TYPE = "cost_type"

    def __str__(self) -> str:
        """Return the wire value of the rule."""
        return self.value


#: The sign rule implied by each account type.  ``OTHER`` is absent on
#: purpose: an "other" account carries no implied economics and must declare
#: its sign rule explicitly.
SIGN_RULE_BY_TYPE: Final[dict[AccountType, SignRule]] = {
    AccountType.REVENUE: SignRule.PROFIT_TYPE,
    AccountType.GROSS_PROFIT: SignRule.PROFIT_TYPE,
    AccountType.COGS: SignRule.COST_TYPE,
    AccountType.OPEX: SignRule.COST_TYPE,
}

#: Account types whose amounts are stored positive in their own type.
POSITIVE_AMOUNT_TYPES: Final[frozenset[AccountType]] = frozenset(
    {
        AccountType.REVENUE,
        AccountType.COGS,
        AccountType.GROSS_PROFIT,
        AccountType.OPEX,
    }
)


@dataclass(frozen=True, slots=True)
class Account:
    """An immutable account definition.

    Args:
        code: the unique account code, e.g. ``"REV-001"``.
        name: the human-readable account name.
        account_type: the account type.
        sign_rule: the favourability rule.  Optional for the typed accounts,
            which imply one; mandatory for ``OTHER``.
        category: the reporting category; mandatory for ``OPEX``.
        reason: the required reason; mandatory for ``OTHER``.
        ordinal: the position of the account in the statement order.
        derived: whether the account is computed rather than entered.
        parent_account_id: the parent account, for hierarchical charts.

    Raises:
        InvalidAccountError: a required field is missing or inconsistent with
            the account type.
    """

    code: str
    name: str
    account_type: AccountType
    sign_rule: SignRule | None = None
    category: AccountCategory | None = None
    reason: str | None = None
    ordinal: int = 0
    derived: bool = False
    parent_account_id: str | None = None

    def __post_init__(self) -> None:
        """Validate the account definition against the PRD §7.3 rules."""
        if not isinstance(self.code, str) or not self.code.strip():
            raise InvalidAccountError("account code must be a non-empty string")
        if not isinstance(self.name, str) or not self.name.strip():
            raise InvalidAccountError(f"account {self.code} must have a non-empty name")
        if not isinstance(self.account_type, AccountType):
            raise InvalidAccountError(
                f"account {self.code} must have an AccountType, got {self.account_type!r}"
            )
        if isinstance(self.ordinal, bool) or not isinstance(self.ordinal, int):
            raise InvalidAccountError(f"account {self.code} ordinal must be an integer")

        implied = SIGN_RULE_BY_TYPE.get(self.account_type)
        if implied is None:
            if self.sign_rule is None:
                raise InvalidAccountError(
                    f"account {self.code} of type OTHER must declare an explicit sign_rule"
                )
            if not self.reason or not self.reason.strip():
                raise InvalidAccountError(
                    f"account {self.code} of type OTHER must carry a required reason"
                )
        else:
            if self.sign_rule is None:
                object.__setattr__(self, "sign_rule", implied)
            elif self.sign_rule != implied:
                raise InvalidAccountError(
                    f"account {self.code} of type {self.account_type} must use the "
                    f"{implied} sign rule, not {self.sign_rule}"
                )

        if self.account_type is AccountType.OPEX:
            if self.category is None:
                raise InvalidAccountError(f"opex account {self.code} must declare a category")
            if not isinstance(self.category, AccountCategory):
                raise InvalidAccountError(
                    f"account {self.code} category must be an AccountCategory"
                )
        elif self.category is not None:
            raise InvalidAccountError(
                f"account {self.code} of type {self.account_type} must not declare a category"
            )

        if self.account_type is AccountType.GROSS_PROFIT and not self.derived:
            raise InvalidAccountError(
                f"gross profit account {self.code} is derived and must be marked derived"
            )

    @property
    def effective_sign_rule(self) -> SignRule:
        """Return the sign rule of the account; always present after validation."""
        if self.sign_rule is None:  # pragma: no cover - __post_init__ guarantees a rule
            raise InvalidAccountError(f"account {self.code} has no sign rule")
        return self.sign_rule

    @property
    def is_profit_type(self) -> bool:
        """Return whether the account is profit-type."""
        return self.effective_sign_rule is SignRule.PROFIT_TYPE

    @property
    def is_cost_type(self) -> bool:
        """Return whether the account is cost-type."""
        return self.effective_sign_rule is SignRule.COST_TYPE

    @property
    def stores_positive_amounts(self) -> bool:
        """Return whether amounts of this account are stored positive.

        Amounts are stored signed by their economic direction: revenue and
        cost-type accounts both hold positive amounts, and the P&L derives
        revenue - COGS - Opex explicitly (PRD §7.3).
        """
        return self.account_type in POSITIVE_AMOUNT_TYPES
