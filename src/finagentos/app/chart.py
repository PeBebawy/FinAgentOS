"""Workspace chart loading and registration.

A workspace's chart of accounts, currency, fiscal calendar and model horizon
are declared in one versioned JSON document.  Nothing is guessed: an unknown
schema version, a duplicate code, an invalid account combination or an
unknown period shape is refused before any row is written.

Document shape (``schema_version`` ``"1.0.0"``)::

    {
      "schema_version": "1.0.0",
      "name": "...",
      "currency": "EUR",
      "fiscal_year_start_month": 1,
      "model_version": "0.6.0",
      "periods": ["2026-01", "..."],
      "accounts": [
        {"id": "acc_rev", "code": "REV-001", "name": "...", "type": "revenue",
         "ordinal": 10},
        {"id": "acc_opex", "code": "OPX-001", "name": "...", "type": "opex",
         "category": "people", "ordinal": 30},
        {"id": "acc_gp", "code": "GP-001", "name": "Gross profit",
         "type": "gross_profit", "derived": true, "ordinal": 90}
      ]
    }
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from finagentos.app.errors import ValidationFailure
from finagentos.data.workspace import Workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.domain.accounts import Account, AccountCategory, AccountType, SignRule
from finagentos.domain.currency import Currency
from finagentos.domain.errors import DomainError
from finagentos.domain.periods import FiscalCalendar, Period

__all__ = ["CHART_SCHEMA_VERSION", "ChartDefinition", "load_chart", "register_chart"]

CHART_SCHEMA_VERSION: Final[str] = "1.0.0"


@dataclass(frozen=True, slots=True)
class ChartAccount:
    """One declared account with its stable stored id."""

    id: str
    account: Account


@dataclass(frozen=True, slots=True)
class ChartDefinition:
    """A complete, validated workspace definition."""

    name: str
    currency: Currency
    fiscal_year_start_month: int
    model_version: str
    periods: tuple[Period, ...]
    accounts: tuple[ChartAccount, ...]

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ChartDefinition:
        """Parse and validate a chart document.

        Raises:
            ValidationFailure: the document is malformed or contradictory.
        """
        version = payload.get("schema_version")
        if version != CHART_SCHEMA_VERSION:
            raise ValidationFailure(
                f"unsupported chart schema_version {version!r}; this build "
                f"understands {CHART_SCHEMA_VERSION!r} only",
                code="E_UNSUPPORTED_CHART",
            )
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValidationFailure("chart name must be a non-empty string")
        currency_raw = payload.get("currency")
        if not isinstance(currency_raw, str):
            raise ValidationFailure("chart currency must be an ISO 4217 string")
        try:
            currency = Currency.of(currency_raw)
        except DomainError as error:
            raise ValidationFailure(f"invalid chart currency: {error}") from error
        start_month = payload.get("fiscal_year_start_month")
        if isinstance(start_month, bool) or not isinstance(start_month, int):
            raise ValidationFailure("fiscal_year_start_month must be an integer")
        if not 1 <= start_month <= 12:
            raise ValidationFailure("fiscal_year_start_month must be between 1 and 12")
        model_version = payload.get("model_version")
        if not isinstance(model_version, str) or not model_version:
            raise ValidationFailure("chart model_version must be a non-empty string")
        periods_raw = payload.get("periods")
        if not isinstance(periods_raw, list) or not periods_raw:
            raise ValidationFailure("chart periods must be a non-empty list")
        periods: list[Period] = []
        seen: set[str] = set()
        for item in periods_raw:
            if not isinstance(item, str):
                raise ValidationFailure(f"period {item!r} must be a YYYY-MM string")
            try:
                period = Period.from_key(item)
            except DomainError as error:
                raise ValidationFailure(f"invalid period {item!r}: {error}") from error
            if period.key in seen:
                raise ValidationFailure(f"period {item!r} is declared twice")
            seen.add(period.key)
            periods.append(period)
        accounts_raw = payload.get("accounts")
        if not isinstance(accounts_raw, list) or not accounts_raw:
            raise ValidationFailure("chart accounts must be a non-empty list")
        accounts: list[ChartAccount] = []
        codes: set[str] = set()
        ids: set[str] = set()
        for entry in accounts_raw:
            if not isinstance(entry, dict):
                raise ValidationFailure("each chart account must be an object")
            account = _parse_account(entry)
            account_id = entry.get("id")
            if not isinstance(account_id, str) or not account_id:
                raise ValidationFailure(f"account {account.code} must declare an id")
            if account.code in codes:
                raise ValidationFailure(f"account code {account.code!r} is declared twice")
            if account_id in ids:
                raise ValidationFailure(f"account id {account_id!r} is declared twice")
            codes.add(account.code)
            ids.add(account_id)
            accounts.append(ChartAccount(id=account_id, account=account))
        return cls(
            name=name,
            currency=currency,
            fiscal_year_start_month=start_month,
            model_version=model_version,
            periods=tuple(periods),
            accounts=tuple(accounts),
        )


def _parse_account(entry: dict[str, Any]) -> Account:
    """Build one validated account from a chart entry."""
    code = entry.get("code")
    account_name = entry.get("name")
    type_raw = entry.get("type")
    if not isinstance(code, str) or not code:
        raise ValidationFailure("every chart account needs a code")
    if not isinstance(account_name, str) or not account_name:
        raise ValidationFailure(f"account {code} needs a name")
    if not isinstance(type_raw, str):
        raise ValidationFailure(f"account {code} needs a type")
    try:
        account_type = AccountType(type_raw)
    except ValueError as error:
        raise ValidationFailure(f"account {code} has unknown type {type_raw!r}") from error
    category_raw = entry.get("category")
    category = None
    if category_raw is not None:
        try:
            category = AccountCategory(category_raw)
        except ValueError as error:
            raise ValidationFailure(
                f"account {code} has unknown category {category_raw!r}"
            ) from error
    sign_raw = entry.get("sign_rule")
    sign_rule = None
    if sign_raw is not None:
        try:
            sign_rule = SignRule(sign_raw)
        except ValueError as error:
            raise ValidationFailure(f"account {code} has unknown sign_rule {sign_raw!r}") from error
    ordinal = entry.get("ordinal", 0)
    if isinstance(ordinal, bool) or not isinstance(ordinal, int):
        raise ValidationFailure(f"account {code} ordinal must be an integer")
    derived = entry.get("derived", False)
    if not isinstance(derived, bool):
        raise ValidationFailure(f"account {code} derived must be a boolean")
    try:
        return Account(
            code=code,
            name=account_name,
            account_type=account_type,
            sign_rule=sign_rule,
            category=category,
            reason=entry.get("reason"),
            ordinal=ordinal,
            derived=derived,
            parent_account_id=entry.get("parent_account_id"),
        )
    except DomainError as error:
        raise ValidationFailure(f"invalid account {code}: {error}") from error


def load_chart(path: Path) -> ChartDefinition:
    """Load a chart document from disk.

    Raises:
        ValidationFailure: the file is unreadable, not JSON or invalid.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValidationFailure(f"cannot read chart file {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValidationFailure(f"chart file {path} is not valid JSON: {error}") from error
    if not isinstance(payload, dict):
        raise ValidationFailure(f"chart file {path} must contain a JSON object")
    return ChartDefinition.from_dict(payload)


def register_chart(
    workspace: Workspace,
    chart: ChartDefinition,
    *,
    actor: str,
    now: str,
) -> None:
    """Write the chart, calendar and account rows of a fresh workspace."""
    writer = WorkspaceWriter(workspace)
    calendar = FiscalCalendar(start_month=chart.fiscal_year_start_month)
    with writer.transaction():
        for declared in chart.accounts:
            writer.register_account(declared.account, account_id=declared.id, actor=actor, now=now)
        for period in chart.periods:
            writer.register_period(period, calendar, actor=actor, now=now)
