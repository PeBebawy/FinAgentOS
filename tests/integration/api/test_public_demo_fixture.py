"""B13 public-demo fixtures are authoritative, reproducible and leak-free.

The generator is run twice in two isolated build workspaces. The two bundles
must be byte-identical, and the financial values must agree with an
independent Decimal recomputation from the synthetic source CSV files — not
with a second call to the code that produced them.
"""

from __future__ import annotations

import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finagentos.demo.public_demo import (
    PUBLIC_DEMO_SCHEMA_VERSION,
    build_public_demo,
    sanitise_text,
)

PERIOD = "2026-11"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _independent_november(source: Path) -> dict[str, Decimal]:
    """Recompute the November KPIs from the raw synthetic CSV rows."""
    actuals = [row for row in _rows(source / "actuals.csv") if row["Month"] == PERIOD]
    budgets = [row for row in _rows(source / "budget.csv") if row["Month"] == PERIOD]

    def total(rows: list[dict[str, str]], prefix: str) -> Decimal:
        return sum(
            (
                Decimal(row["Amount (EUR)"])
                for row in rows
                if row["Account code"].startswith(prefix)
            ),
            Decimal(0),
        )

    revenue = total(actuals, "REV-")
    revenue_budget = total(budgets, "REV-")
    cogs = total(actuals, "COGS-")
    cogs_budget = total(budgets, "COGS-")
    opex = total(actuals, "OPX-")
    opex_budget = total(budgets, "OPX-")
    gross = revenue - cogs
    gross_budget = revenue_budget - cogs_budget
    operating = gross - opex
    operating_budget = gross_budget - opex_budget
    return {
        "revenue": revenue,
        "revenue_budget": revenue_budget,
        "revenue_variance": revenue - revenue_budget,
        "gross_profit": gross,
        "gross_variance": gross - gross_budget,
        "operating_result": operating,
        "operating_variance": operating - operating_budget,
        "gross_margin": gross / revenue,
        "operating_margin": operating / revenue,
    }


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, Path]:
    first = tmp_path_factory.mktemp("demo-a")
    second = tmp_path_factory.mktemp("demo-b")
    build_public_demo(first / "out", workspace_root=first / "build")
    build_public_demo(second / "out", workspace_root=second / "build")
    return first / "out", second / "out", first / "build"


@pytest.fixture(scope="module")
def fixture(bundles: tuple[Path, Path, Path]) -> dict[str, Any]:
    payload = json.loads((bundles[0] / "data" / "demo-fixture.json").read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_the_fixture_is_byte_identical_across_two_isolated_builds(
    bundles: tuple[Path, Path, Path],
) -> None:
    left, right, _build = bundles
    assert _sha(left / "data" / "demo-fixture.json") == _sha(right / "data" / "demo-fixture.json")
    for name in (
        "management-report.html",
        "management-report.md",
        "variance.csv",
        "claim-ledger.csv",
        "data-quality.csv",
    ):
        assert _sha(left / "data" / "reports" / name) == _sha(right / "data" / "reports" / name)


def test_the_fixture_reports_the_authoritative_november_values(
    fixture: dict[str, Any], bundles: tuple[Path, Path, Path]
) -> None:
    expected = _independent_november(bundles[2] / "northwind-demo" / "demo_sources")
    overview = fixture["periods"][PERIOD]["overview"]
    assert Decimal(overview["revenue"]["actual"]) == expected["revenue"] == Decimal("48100")
    assert Decimal(overview["revenue"]["budget"]) == expected["revenue_budget"]
    assert Decimal(overview["revenue"]["variance"]) == expected["revenue_variance"]
    assert Decimal(overview["gross_profit"]["actual"]) == expected["gross_profit"]
    assert Decimal(overview["operating_result"]["actual"]) == expected["operating_result"]
    # A negative result with a favourable variance: both facts survive.
    assert expected["operating_result"] < 0
    assert Decimal(overview["operating_result"]["variance"]) > 0
    assert overview["operating_result"]["favourability"] == "favourable"
    margins = fixture["periods"][PERIOD]["margins"]["lines"]
    by_cell = {line["cell_key"]: line for line in margins}
    gross_margin = by_cell["2026-11:gross_margin"]
    operating_margin = by_cell["2026-11:operating_margin"]
    assert abs(Decimal(gross_margin["actual"]) - expected["gross_margin"]) < Decimal("1e-25")
    assert abs(Decimal(operating_margin["actual"]) - expected["operating_margin"]) < Decimal(
        "1e-25"
    )
    assert abs(
        Decimal(gross_margin["difference"]) - (expected["gross_margin"] - Decimal("0.75"))
    ) < (Decimal("1e-25"))


def test_the_fixture_carries_complete_provenance(fixture: dict[str, Any]) -> None:
    assert fixture["schema_version"] == PUBLIC_DEMO_SCHEMA_VERSION
    assert fixture["fixture_kind"] == "precomputed-static-demo"
    provenance = fixture["provenance"]
    assert provenance["snapshot_id"].startswith("snap-2026-11-")
    assert len(provenance["state_digest"]) == 64
    assert provenance["currency"] == "EUR"
    assert provenance["periods"] == ["2026-10", "2026-11"]
    assert fixture["generated_by"]["network_access"] == "none"
    assert "scripted" in fixture["agent"]["provider"]


def test_every_exposed_period_carries_the_documented_payloads(fixture: dict[str, Any]) -> None:
    for period, payload in fixture["periods"].items():
        for key in (
            "overview",
            "pnl",
            "variance",
            "margins",
            "drivers",
            "quality",
            "decomposition",
            "evidence",
            "contribution_evidence",
        ):
            assert key in payload, (period, key)
        assert payload["pnl"]["lines"], period
        assert payload["variance"]["lines"], period
        assert payload["decomposition"], period


def test_the_verification_example_pairs_a_verified_and_a_refused_claim(
    fixture: dict[str, Any],
) -> None:
    example = fixture["verification_example"]
    correct = example["correct"]["claim"]
    incorrect = example["incorrect"]["claim"]
    assert correct["claim_id"] == "agent-q1-variance"
    assert incorrect["claim_id"] == "agent-q7-wrong"
    assert incorrect["status"] == "unsupported"
    assert "value_mismatch" in incorrect["reasons"]


def test_the_agent_section_is_labelled_scripted_and_carries_no_paths(
    fixture: dict[str, Any],
) -> None:
    agent = fixture["agent"]
    assert len(agent["scenarios"]) == 7
    for scenario in agent["scenarios"]:
        assert scenario["provider"].startswith("scripted")
        assert "audit_paths" not in scenario
        assert scenario["tool_results"], scenario["key"]


def test_the_fixture_contains_no_secret_or_developer_path(fixture: dict[str, Any]) -> None:
    text = json.dumps(fixture)
    lowered = text.lower()
    for marker in ("c:\\\\", "c:/", "users/", "pebeb", "bearer ", "api_key", "finagentos_api_key"):
        assert marker not in lowered, marker
    for scheme in ("http://", "https://"):
        assert scheme not in lowered, scheme
    assert "workspace.db" not in lowered


def test_sanitise_text_removes_windows_paths() -> None:
    assert "C:" not in sanitise_text(r"report written to C:\FinAgentOS\artifacts\run.json")
    assert sanitise_text("plain text") == "plain text"
