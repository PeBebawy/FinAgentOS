"""The synthetic demo company (B8, AC-11.2).

Everything here is fictional and generated deterministically from constants
in this module.  No real organisation, person, account or transaction is
used.  Amounts are integer minor units (EUR cents); driver quantities and
rates are exact, so every generated amount reconciles exactly with its
driver assumption.

The company sells analytics software and services.  Its November 2026
period is the demonstration period; the full calendar year 2026 is loaded.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.app.chart import ChartAccount, ChartDefinition
from finagentos.domain.accounts import Account, AccountCategory, AccountType
from finagentos.domain.currency import Currency
from finagentos.domain.periods import Period

__all__ = [
    "COMPANY_NAME",
    "DEMO_CURRENCY",
    "DEMO_MODEL_VERSION",
    "DEMO_PERIOD",
    "DEMO_PERIODS",
    "DemoLine",
    "chart_definition",
    "rows_for",
]

COMPANY_NAME: Final[str] = "Northwind Analytics Ltd (fictional)"
DEMO_CURRENCY: Final[Currency] = Currency.of("EUR")
DEMO_MODEL_VERSION: Final[str] = "0.6.0"
DEMO_PERIOD: Final[str] = "2026-11"
DEMO_PERIODS: Final[tuple[str, ...]] = tuple(f"2026-{month:02d}" for month in range(1, 13))


@dataclass(frozen=True, slots=True)
class Dims:
    """The optional dimensions of one synthetic row (empty means missing)."""

    cost_centre: str | None = None
    vendor: str | None = None
    department: str | None = None
    project: str | None = None

    def as_columns(self) -> dict[str, str]:
        """Return the non-missing dimensions as CSV column values."""
        values = {
            "Cost centre": self.cost_centre,
            "Vendor": self.vendor,
            "Department": self.department,
            "Project": self.project,
        }
        return {key: value for key, value in values.items() if value is not None}


@dataclass(frozen=True, slots=True)
class DemoLine:
    """One monthly account line with fixed amounts or driver assumptions."""

    code: str
    description: str
    budget_minor: int | None
    actual_minor: int | None
    dims: Dims
    actual_split: tuple[int, int] = (60, 40)
    budget_qty: Decimal | None = None
    budget_rate_minor: int | None = None
    actual_qty: Decimal | None = None
    actual_rate_minor: int | None = None
    adjustment_minor: int = 0
    month_specific: bool = False

    def budget_amount(self) -> int | None:
        """Return the exact budget amount in minor units."""
        if self.budget_qty is not None and self.budget_rate_minor is not None:
            return int(self.budget_qty * self.budget_rate_minor)
        return self.budget_minor

    def actual_amount(self) -> int | None:
        """Return the exact actual amount in minor units."""
        if self.actual_qty is not None and self.actual_rate_minor is not None:
            return int(self.actual_qty * self.actual_rate_minor) + self.adjustment_minor
        if self.actual_minor is None:
            return None
        return self.actual_minor + self.adjustment_minor


LINES: Final[tuple[DemoLine, ...]] = (
    DemoLine(
        code="REV-SUB",
        description="Subscription billing",
        budget_minor=None,
        actual_minor=None,
        dims=Dims(cost_centre="CC-100", vendor="A&B Cloud", department="Sales"),
        budget_qty=Decimal("1000"),
        budget_rate_minor=3000,
        actual_qty=Decimal("1100"),
        actual_rate_minor=3100,
    ),
    DemoLine(
        code="REV-SVC",
        description="Professional services",
        budget_minor=1_200_000,
        actual_minor=1_100_000,
        dims=Dims(cost_centre="CC-200", department="Services", project="PRJ-ATLAS"),
    ),
    DemoLine(
        code="REV-LIC",
        description="Perpetual licence revenue",
        budget_minor=200_000,
        actual_minor=250_000,
        dims=Dims(cost_centre="CC-200", vendor="Direct", department="Sales"),
    ),
    DemoLine(
        code="COGS-HOST",
        description="Cloud hosting capacity",
        budget_minor=None,
        actual_minor=None,
        dims=Dims(cost_centre="CC-300", vendor="A&B Cloud", department="Engineering"),
        actual_split=(100, 0),
        budget_qty=Decimal("2000"),
        budget_rate_minor=50,
        actual_qty=Decimal("2300"),
        actual_rate_minor=55,
    ),
    DemoLine(
        code="COGS-SUPP",
        description="Customer support",
        budget_minor=None,
        actual_minor=None,
        dims=Dims(cost_centre="CC-300", vendor="Helpdesk Co", department="Support"),
        actual_split=(100, 0),
        budget_qty=Decimal("500"),
        budget_rate_minor=2000,
        actual_qty=Decimal("480"),
        actual_rate_minor=2000,
        adjustment_minor=-30_000,
    ),
    DemoLine(
        code="OPX-PEOPLE",
        description="Personnel expenses",
        budget_minor=4_000_000,
        actual_minor=4_200_000,
        dims=Dims(cost_centre="CC-400", department="All"),
    ),
    DemoLine(
        code="OPX-MKT",
        description="Marketing campaigns",
        budget_minor=800_000,
        actual_minor=950_000,
        dims=Dims(cost_centre="CC-500", vendor="Bright Media", department="Marketing"),
    ),
    DemoLine(
        code="OPX-IT",
        description="IT and software licences",
        budget_minor=300_000,
        actual_minor=302_000,
        dims=Dims(cost_centre="CC-600", vendor="Toolworks", department="Engineering"),
    ),
    DemoLine(
        code="OPX-GA",
        description="General and administrative",
        budget_minor=500_000,
        actual_minor=510_000,
        dims=Dims(cost_centre="CC-700", department="Finance"),
    ),
    DemoLine(
        code="REV-PARTNER",
        description="Partner marketplace revenue",
        budget_minor=0,
        actual_minor=50_000,
        dims=Dims(cost_centre="CC-800", department="Sales"),
        month_specific=True,
    ),
)


def chart_definition() -> ChartDefinition:
    """Return the demo workspace definition."""
    accounts = (
        ChartAccount(
            "acc_rev_sub",
            Account("REV-SUB", "Subscription revenue", AccountType.REVENUE, ordinal=10),
        ),
        ChartAccount(
            "acc_rev_svc",
            Account("REV-SVC", "Professional services", AccountType.REVENUE, ordinal=20),
        ),
        ChartAccount(
            "acc_rev_lic", Account("REV-LIC", "Licence revenue", AccountType.REVENUE, ordinal=30)
        ),
        ChartAccount(
            "acc_rev_partner",
            Account("REV-PARTNER", "Partner revenue", AccountType.REVENUE, ordinal=40),
        ),
        ChartAccount(
            "acc_cogs_host", Account("COGS-HOST", "Cloud hosting", AccountType.COGS, ordinal=50)
        ),
        ChartAccount(
            "acc_cogs_supp", Account("COGS-SUPP", "Customer support", AccountType.COGS, ordinal=60)
        ),
        ChartAccount(
            "acc_opx_people",
            Account(
                "OPX-PEOPLE",
                "Personnel expenses",
                AccountType.OPEX,
                category=AccountCategory.PEOPLE,
                ordinal=70,
            ),
        ),
        ChartAccount(
            "acc_opx_mkt",
            Account(
                "OPX-MKT",
                "Marketing",
                AccountType.OPEX,
                category=AccountCategory.SALES_AND_MARKETING,
                ordinal=80,
            ),
        ),
        ChartAccount(
            "acc_opx_it",
            Account(
                "OPX-IT",
                "IT and software",
                AccountType.OPEX,
                category=AccountCategory.INFRASTRUCTURE,
                ordinal=90,
            ),
        ),
        ChartAccount(
            "acc_opx_ga",
            Account(
                "OPX-GA",
                "General and administrative",
                AccountType.OPEX,
                category=AccountCategory.GENERAL_AND_ADMINISTRATION,
                ordinal=100,
            ),
        ),
        ChartAccount(
            "acc_gross_profit",
            Account(
                "GP-GROSS",
                "Gross profit",
                AccountType.GROSS_PROFIT,
                derived=True,
                ordinal=110,
            ),
        ),
    )
    return ChartDefinition(
        name=COMPANY_NAME,
        currency=DEMO_CURRENCY,
        fiscal_year_start_month=1,
        model_version=DEMO_MODEL_VERSION,
        periods=tuple(Period.from_key(key) for key in DEMO_PERIODS),
        accounts=accounts,
    )


def _decimal_amount(minor: int) -> str:
    """Render integer minor units as a canonical two-decimal amount."""
    sign = "-" if minor < 0 else ""
    value = abs(minor)
    return f"{sign}{value // 100}.{value % 100:02d}"


def _split(minor: int, weights: tuple[int, int]) -> tuple[int, int]:
    """Split minor units deterministically; the first share takes the remainder."""
    total = sum(weights)
    if total == 0:
        return minor, 0
    first = minor * weights[0] // total
    return first, minor - first


def rows_for(*, kind: str) -> list[dict[str, str]]:
    """Return the synthetic CSV rows of one dataset.

    Args:
        kind: ``actual`` or ``budget``.

    Returns:
        A list of column dictionaries, deterministic in period/account order.
    """
    rows: list[dict[str, str]] = []
    for period in DEMO_PERIODS:
        for line in LINES:
            if kind == "budget":
                amount = line.budget_amount()
                if amount is None:
                    continue
                if line.month_specific and period != DEMO_PERIOD:
                    continue
                rows.append(
                    _row(line.code, period, amount, line.dims, f"{line.description} (budget)")
                )
                continue
            amount = line.actual_amount()
            if amount is None:
                continue
            if line.month_specific and period != DEMO_PERIOD:
                continue
            if line.actual_split == (100, 0):
                rows.append(
                    _row(line.code, period, amount, line.dims, f"{line.description} (actual)")
                )
                continue
            first, second = _split(amount, line.actual_split)
            rows.append(_row(line.code, period, first, line.dims, f"{line.description} (actual)"))
            secondary = Dims(
                cost_centre=line.dims.cost_centre,
                vendor=line.dims.vendor,
                department=line.dims.department,
                project=(line.dims.project or "PRJ-ATLAS") + "-B",
            )
            rows.append(
                _row(
                    line.code, period, second, secondary, f"{line.description} (actual, secondary)"
                )
            )
    return rows


def _row(code: str, period: str, amount_minor: int, dims: Dims, description: str) -> dict[str, str]:
    """Build one synthetic source row."""
    row = {
        "Account code": code,
        "Month": period,
        "Amount (EUR)": _decimal_amount(amount_minor),
        "Currency": DEMO_CURRENCY.code,
        "Description": description,
    }
    row.update(dims.as_columns())
    return row


def driver_assumptions() -> list[dict[str, object]]:
    """Return the documented driver assumptions of the demo company.

    Each entry is ``dataset``, ``account``, ``quantity``, ``rate_minor`` and
    ``unit``.  The rate is the exact price per unit in EUR minor units.
    """
    result: list[dict[str, object]] = []
    for line in LINES:
        if line.budget_qty is None or line.actual_qty is None:
            continue
        if line.budget_rate_minor is None or line.actual_rate_minor is None:
            continue
        for dataset, quantity, rate in (
            ("actual", line.actual_qty, line.actual_rate_minor),
            ("budget", line.budget_qty, line.budget_rate_minor),
        ):
            result.append(
                {
                    "dataset": dataset,
                    "account_id": _account_id(line.code),
                    "quantity": quantity,
                    "rate_minor": rate,
                    "unit": "units",
                }
            )
    return result


_ACCOUNT_IDS: Final[dict[str, str]] = {
    "REV-SUB": "acc_rev_sub",
    "REV-SVC": "acc_rev_svc",
    "REV-LIC": "acc_rev_lic",
    "REV-PARTNER": "acc_rev_partner",
    "COGS-HOST": "acc_cogs_host",
    "COGS-SUPP": "acc_cogs_supp",
    "OPX-PEOPLE": "acc_opx_people",
    "OPX-MKT": "acc_opx_mkt",
    "OPX-IT": "acc_opx_it",
    "OPX-GA": "acc_opx_ga",
    "GP-GROSS": "acc_gross_profit",
}


def _account_id(code: str) -> str:
    """Return the stored account id of a demo account code."""
    return _ACCOUNT_IDS[code]
