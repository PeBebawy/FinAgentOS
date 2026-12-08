"""B11 financial-presentation golden regression: every overview KPI is coherent.

The owner's dashboard showed total revenue EUR 48,100 and variance EUR
+4,100 beside 13.67 %, which is the *subscription account's* percentage
(4,100 / 30,000), not the aggregate (4,100 / 44,000 = 9.32 %).  This test
pins the corrected payload over the real HTTP API and an independently
computed identity, plus the cross-checks against the P&L and variance
tables.

All expected ratios are derived here with ``Decimal`` arithmetic written in
the test — not by calling the code under test to supply its own oracle.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient


def _json_object(payload: Any, *, where: str) -> dict[str, Any]:
    """Narrow a parsed JSON value to an object, failing the test if it is not one."""
    if not isinstance(payload, dict):
        raise AssertionError(f"{where}: expected a JSON object, got {type(payload).__name__}")
    return payload


def _get(client: TestClient, path: str, **params: Any) -> dict[str, Any]:
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return _json_object(response.json(), where=f"GET {path}")


def _periods(api: dict[str, Any]) -> list[str]:
    """Return the snapshot's reported periods as validated strings."""
    snapshot = _json_object(
        _get(
            api["client"],
            f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}",
        )["snapshot"],
        where="snapshot",
    )
    entries = snapshot["periods"]
    if not isinstance(entries, list):
        raise AssertionError(f"snapshot periods: expected a list, got {type(entries).__name__}")
    periods: list[str] = []
    for entry in entries:
        if not isinstance(entry, str):
            raise AssertionError(f"snapshot period: expected a string, got {type(entry).__name__}")
        periods.append(entry)
    return periods


def _period(api: dict[str, Any]) -> str:
    """Return a period that actually carries financial data in this snapshot."""
    periods = _periods(api)
    assert periods
    for period in periods:
        overview = _get(
            api["client"],
            f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/overview",
            period=period,
        )["overview"]
        if overview["revenue"]["actual"] is not None:
            return period
    raise AssertionError("no period in this snapshot carries revenue data")


def _overview(api: dict[str, Any], period: str) -> dict[str, Any]:
    payload = _get(
        api["client"],
        f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}/overview",
        period=period,
    )
    return _json_object(payload["overview"], where=f"overview {period}")


def test_revenue_kpi_is_the_aggregate_not_the_subscription_line(api: dict[str, Any]) -> None:
    period = _period(api)
    kpi = _overview(api, period)["revenue"]
    # Synthetic Northwind November: total revenue 48,100 vs 44,000.
    assert Decimal(kpi["actual"]) == Decimal("48100")
    assert Decimal(kpi["budget"]) == Decimal("44000")
    assert Decimal(kpi["variance"]) == Decimal("4100")
    expected = Decimal("4100") / Decimal("44000")  # 0.09318...
    assert abs(Decimal(kpi["variance_pct"]) - expected) < Decimal("1e-25")
    assert Decimal(kpi["variance_pct_presented"]) == Decimal("0.0932")
    # The subscription line's percentage must never appear on the aggregate.
    account_ratio = (Decimal("34100") - Decimal("30000")) / Decimal("30000")
    assert Decimal(kpi["variance_pct"]) != account_ratio


def test_every_kpi_card_satisfies_the_variance_identity(api: dict[str, Any]) -> None:
    period = _period(api)
    overview = _overview(api, period)
    for name in ("revenue", "gross_profit", "operating_result"):
        kpi = overview[name]
        actual = Decimal(kpi["actual"])
        budget = Decimal(kpi["budget"])
        variance = Decimal(kpi["variance"])
        pct = Decimal(kpi["variance_pct"])
        assert variance == actual - budget, name
        assert abs(pct - variance / abs(budget)) < Decimal("1e-25"), name
        assert Decimal(kpi["variance_pct_presented"]) == pct.quantize(Decimal("0.0001")), name
        assert kpi["missing_reason"] is None, name
        assert kpi["zero_budget"] is False, name


def test_revenue_aggregate_reconciles_with_the_pnl_and_variance_tables(
    api: dict[str, Any],
) -> None:
    period = _period(api)
    base = f"/api/v1/workspaces/{api['workspace_id']}/snapshots/{api['snapshot_id']}"
    pnl = _get(api["client"], f"{base}/pnl", period=period)["pnl"]
    variance = _get(api["client"], f"{base}/variance", period=period)["variance"]
    overview = _overview(api, period)

    revenue_actual = sum(
        (
            Decimal(line["actual"])
            for line in pnl["lines"]
            if line["kind"] == "leaf" and line["account_type"] == "revenue"
        ),
        Decimal(0),
    )
    revenue_budget = sum(
        (
            Decimal(line["budget"])
            for line in pnl["lines"]
            if line["kind"] == "leaf" and line["account_type"] == "revenue"
        ),
        Decimal(0),
    )
    assert revenue_actual == Decimal(overview["revenue"]["actual"])
    assert revenue_budget == Decimal(overview["revenue"]["budget"])

    gross_line = next(line for line in variance["lines"] if line["kind"] == "gross_profit")
    operating_line = next(line for line in variance["lines"] if line["kind"] == "operating_result")
    for name, line in (("gross_profit", gross_line), ("operating_result", operating_line)):
        card = overview[name]
        assert Decimal(card["actual"]) == Decimal(line["actual"])
        assert Decimal(card["budget"]) == Decimal(line["budget"])
        assert Decimal(card["variance"]) == Decimal(line["variance"])
        assert card["favourability"] == line["favourability"]


def test_operating_result_card_separates_performance_from_favourability(
    api: dict[str, Any],
) -> None:
    period = _period(api)
    card = _overview(api, period)["operating_result"]
    # A negative result is a loss; the variance is still favourable.
    assert Decimal(card["actual"]) < 0
    assert Decimal(card["variance"]) > 0
    assert card["favourability"] == "favourable"


def test_margins_are_reported_in_ratio_units_for_percentage_points(api: dict[str, Any]) -> None:
    period = _period(api)
    margins = _overview(api, period)["margins"]
    gross = margins["gross_margin"]
    # Hand-derived: 37,535 / 48,100 and 33,000 / 44,000.
    assert abs(Decimal(gross["actual"]) - Decimal("37535") / Decimal("48100")) < Decimal("1e-25")
    assert Decimal(gross["budget"]) == Decimal("0.75")
    assert abs(
        Decimal(gross["difference"]) - (Decimal(gross["actual"]) - Decimal(gross["budget"]))
    ) < Decimal("1e-25")
    assert Decimal(gross["difference_presented"]) == Decimal(gross["difference"]).quantize(
        Decimal("0.0001")
    )
    operating = margins["operating_margin"]
    assert Decimal(operating["actual"]) < 0
    assert Decimal(operating["difference"]) > 0
