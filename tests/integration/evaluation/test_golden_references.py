# ruff: noqa: E501
"""The independent golden book and the financial kernel agree.

The golden values are derived in ``finagentos.evaluation.golden`` from the
published synthetic constants with plain ``Decimal`` arithmetic.  This test
opens the real demo workspace, reads the authenticated fact pack and compares
every documented value.  A disagreement is a real defect, not a tolerance.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from finagentos.app.agent_service import open_agent_context
from finagentos.demo import run_demo
from finagentos.evaluation.dataset import default_v2_dataset_path, load_dataset
from finagentos.evaluation.golden import GOLDEN

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]

_IDENTITY_KEYS = {
    "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:actual": "revenue.actual",
    "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:comparison": "revenue.budget",
    "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:variance": "revenue.variance",
    "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:variance_pct": "revenue.pct",
    "aggregate:pnl:month:cogs:2026-11:actual_vs_budget:actual": "cogs.actual",
    "aggregate:pnl:month:cogs:2026-11:actual_vs_budget:comparison": "cogs.budget",
    "aggregate:pnl:month:cogs:2026-11:actual_vs_budget:variance": "cogs.variance",
    "aggregate:pnl:month:cogs:2026-11:actual_vs_budget:variance_pct": "cogs.pct",
    "aggregate:pnl:month:gross_profit:2026-11:actual_vs_budget:actual": "gross_profit.actual",
    "aggregate:pnl:month:gross_profit:2026-11:actual_vs_budget:comparison": "gross_profit.budget",
    "aggregate:pnl:month:gross_profit:2026-11:actual_vs_budget:variance": "gross_profit.variance",
    "aggregate:pnl:month:gross_profit:2026-11:actual_vs_budget:variance_pct": "gross_profit.pct",
    "aggregate:pnl:month:opex:2026-11:actual_vs_budget:actual": "opex.actual",
    "aggregate:pnl:month:opex:2026-11:actual_vs_budget:comparison": "opex.budget",
    "aggregate:pnl:month:opex:2026-11:actual_vs_budget:variance": "opex.variance",
    "aggregate:pnl:month:opex:2026-11:actual_vs_budget:variance_pct": "opex.pct",
    "aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:actual": "operating_result.actual",
    "aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:comparison": "operating_result.budget",
    "aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:variance": "operating_result.variance",
    "aggregate:pnl:month:operating_result:2026-11:actual_vs_budget:variance_pct": "operating_result.pct",
    "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:actual": "gross_margin.actual",
    "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:comparison": "gross_margin.budget",
    "aggregate:margin:month:gross_margin:2026-11:actual_vs_budget:difference": "gross_margin.difference",
    "aggregate:margin:month:operating_margin:2026-11:actual_vs_budget:actual": "operating_margin.actual",
    "aggregate:margin:month:operating_margin:2026-11:actual_vs_budget:comparison": "operating_margin.budget",
    "aggregate:margin:month:operating_margin:2026-11:actual_vs_budget:difference": "operating_margin.difference",
    "pnl:leaf:REV-SUB:2026-11": "REV-SUB.variance",
    "pnl:leaf:REV-SUB:2026-11:pct": "REV-SUB.pct",
    "pnl:leaf:REV-SUB:2026-11:actual": "REV-SUB.actual",
    "pnl:leaf:REV-PARTNER:2026-11": "REV-PARTNER.variance",
    "pnl:leaf:REV-PARTNER:2026-11:pct": None,
    "contribution:2026-11:contribution:operating_result:REV-SUB:impact": "contribution.REV-SUB",
    "contribution:2026-11:contribution:operating_result:OPX-PEOPLE:impact": "contribution.OPX-PEOPLE",
    "decomposition:REV-SUB:2026-11:rate": "decomposition.REV-SUB.rate",
    "decomposition:REV-SUB:2026-11:volume": "decomposition.REV-SUB.volume",
    "decomposition:REV-SUB:2026-11:unexplained": "decomposition.REV-SUB.unexplained",
    "aggregate:pnl:ytd:cogs:2026-01..2026-11:actual_vs_budget:actual": "window.ytd.cogs.actual",
    "aggregate:pnl:qtd:cogs:2026-10..2026-11:actual_vs_budget:actual": "window.qtd.cogs.actual",
}


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    root = tmp_path_factory.mktemp("golden-demo") / "ws"
    result = run_demo(root)
    return root, result.snapshot_id


def test_every_golden_value_matches_the_authenticated_kernel_cell(
    workspace: tuple[Path, str],
) -> None:
    root, snapshot_id = workspace
    with open_agent_context(root, snapshot_id, period="2026-11") as context:
        cells = {cell.metric_identity: cell for cell in context.fact_pack().cells}
        for identity, key in _IDENTITY_KEYS.items():
            cell = cells.get(identity)
            if key is None:
                assert cell is None or cell.value is None, identity
                continue
            assert cell is not None, identity
            assert cell.value is not None, identity
            assert Decimal(cell.value) == Decimal(GOLDEN[key]), identity


def test_data_quality_counts_match_the_stored_import_ledger(
    workspace: tuple[Path, str],
) -> None:
    root, snapshot_id = workspace
    with open_agent_context(root, snapshot_id, period="2026-11") as context:
        payload = context.data_quality("2026-11")
        counts = payload["counts"]
        assert isinstance(counts, dict)
        assert counts["rows_read"] == int(GOLDEN["data_quality.rows_read"])
        assert counts["accepted"] == int(GOLDEN["data_quality.accepted"])
        assert counts["warning"] == int(GOLDEN["data_quality.warning"])
        assert counts["blocked"] == int(GOLDEN["data_quality.blocked"])
        assert payload["unavailable_count"] == int(GOLDEN["data_quality.unavailable_count"])


def test_dataset_fact_identities_exist_in_the_pack(workspace: tuple[Path, str]) -> None:
    root, snapshot_id = workspace
    dataset = load_dataset(default_v2_dataset_path(REPOSITORY_ROOT))
    with open_agent_context(root, snapshot_id, period="2026-11") as context:
        identities = {cell.metric_identity for cell in context.fact_pack().cells}
        for scenario in dataset.scenarios:
            for fact in scenario.expected_facts:
                assert fact.metric_identity in identities, (
                    scenario.scenario_id,
                    fact.metric_identity,
                )
