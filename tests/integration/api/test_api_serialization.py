"""B11.3: exact-value serialisation — no authoritative amount becomes a float."""

from __future__ import annotations

import re
from typing import Any

from fastapi.testclient import TestClient

_CANONICAL = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]*[1-9])?$")


def _assert_no_float(value: Any, path: str = "$") -> None:
    """Walk a JSON value and refuse any binary float or exponential number."""
    if isinstance(value, float):
        raise AssertionError(f"binary float at {path}: {value!r}")
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_no_float(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _assert_no_float(item, f"{path}[{index}]")
    elif isinstance(value, str) and value and re.fullmatch(r"-?\d+\.\d+e[-+]?\d+", value):
        raise AssertionError(f"exponent-form number at {path}: {value!r}")


def test_financial_payloads_contain_no_binary_floats(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    snapshot = api["snapshot_id"]
    paths = [
        f"/api/v1/workspaces/demo/snapshots/{snapshot}/pnl?period=2026-11",
        f"/api/v1/workspaces/demo/snapshots/{snapshot}/variance?period=2026-11",
        f"/api/v1/workspaces/demo/snapshots/{snapshot}/margins?period=2026-11",
        f"/api/v1/workspaces/demo/snapshots/{snapshot}/drivers?period=2026-11",
        f"/api/v1/workspaces/demo/snapshots/{snapshot}/overview?period=2026-11",
        f"/api/v1/workspaces/demo/snapshots/{snapshot}/data-quality?period=2026-11",
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, response.text
        _assert_no_float(response.json(), path)


def test_negative_and_zero_amounts_are_canonical_strings(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    overview = client.get(
        f"/api/v1/workspaces/demo/snapshots/{api['snapshot_id']}/overview",
        params={"period": "2026-11"},
    ).json()["overview"]
    assert overview["operating_result"]["actual"] == "-22085"
    assert overview["rounding_residual"] == "0"
    variance = client.get(
        f"/api/v1/workspaces/demo/snapshots/{api['snapshot_id']}/variance",
        params={"period": "2026-11"},
    ).json()["variance"]["lines"]
    zero_budget = next(row for row in variance if row["account_code"] == "REV-PARTNER")
    assert zero_budget["zero_budget"] is True
    assert zero_budget["variance_pct"] is None
    assert zero_budget["variance"] == "500"


def test_exact_strings_are_canonical(api: dict[str, Any]) -> None:
    client: TestClient = api["client"]
    margins = client.get(
        f"/api/v1/workspaces/demo/snapshots/{api['snapshot_id']}/margins",
        params={"period": "2026-11"},
    ).json()["margins"]["lines"]
    gross = next(line for line in margins if line["kind"] == "gross_margin")
    assert gross["actual"] == "0.7803534303534303534303534304"
    assert gross["difference_presented"] == "0.0304"
    for field in ("actual", "budget", "difference", "difference_presented"):
        value = gross[field]
        assert value is None or _CANONICAL.match(value), (field, value)
