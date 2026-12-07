"""Shared fixtures: one deterministic demo workspace, opened read-only."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from finagentos.app.agent_service import (
    WorkspaceAgentContext,
    build_agent_session,
    open_agent_context,
)
from finagentos.demo import run_demo


@pytest.fixture(scope="session")
def demo_workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    root = tmp_path_factory.mktemp("agent-demo") / "ws"
    result = run_demo(root)
    return root, result.snapshot_id


@pytest.fixture
def context(demo_workspace: tuple[Path, str]) -> Iterator[WorkspaceAgentContext]:
    root, snapshot_id = demo_workspace
    opened = open_agent_context(root, snapshot_id)
    try:
        yield opened
    finally:
        opened.close()


@pytest.fixture
def session(context: WorkspaceAgentContext):
    return build_agent_session(
        context,
        session_id="session-1",
        provider_name="scripted-fake",
        model_id="fake-model",
    )


def variance_claim(
    *,
    value: str = "4100",
    claim_id: str = "c1",
    currency: str = "EUR",
    period: str = "2026-11",
    account: str = "REV-SUB",
    unit_kind: str = "currency",
    unit_scale: int = 0,
    basis: str = "budget_vs_actual",
    direction: str = "favourable",
    cell: str = "2026-11:leaf:REV-SUB:variance",
    text: str = "Subscription revenue was EUR 4100 above budget.",
    claim_type: str = "fact",
    row_ids: tuple[str, ...] = (),
) -> dict[str, object]:
    return {
        "claim_id": claim_id,
        "claim_type": claim_type,
        "text": text,
        "value": value,
        "metric_identity": "pnl:leaf:REV-SUB:2026-11",
        "account": account,
        "period": period,
        "currency": currency,
        "unit": {"kind": unit_kind, "scale": unit_scale},
        "comparison_basis": basis,
        "direction": direction,
        "evidence": {"cell_ids": [cell], "row_ids": list(row_ids)},
    }
