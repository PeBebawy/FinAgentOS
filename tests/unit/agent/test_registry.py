"""B10.2: registry validation, refusal semantics and bounded output."""

from __future__ import annotations

from typing import cast

import pytest

from finagentos.agent.errors import ToolExecutionError, ToolNotFoundError
from finagentos.agent.registry import ToolRegistry, ToolServices, default_registry
from finagentos.agent.types import ToolCall, ToolResultStatus
from finagentos.verify.fact_pack import FactPack


class StubContext:
    """A minimal read-only context used to exercise the registry alone."""

    workspace_id = "ws"
    snapshot_id = "snap"
    state_digest = "a" * 64
    period = "2026-11"
    currency = "EUR"
    comparison_basis = "actual_vs_budget"
    available_periods = ("2026-11",)
    huge = False

    def assert_trusted(self) -> None:
        return None

    def describe(self) -> dict[str, object]:
        return {"snapshot_id": self.snapshot_id}

    def pnl(self, period: str, *, section: str | None = None) -> dict[str, object]:
        items = [{"cell_key": f"c{index}", "actual": "1"} for index in range(5000)]
        if self.huge:
            items = [{"cell_key": f"c{index}", "actual": "1" * 200} for index in range(5000)]
        return {"period": period, "items": items, "total_count": len(items), "complete": True}

    def budget_variance(self, period: str, *, account=None, min_abs=None):
        return {"period": period, "items": [], "total_count": 0, "complete": True}

    def cost_drivers(self, period: str, *, account=None, threshold=None, top_n=None):
        return {"period": period, "items": [], "total_count": 0, "complete": True}

    def decomposition(self, period: str, *, account: str):
        return {"period": period, "items": [], "total_count": 0, "complete": True}

    def compare_periods(self, *, metric, period, basis, prior_period):
        return {"metric": metric, "items": [], "total_count": 0, "complete": True}

    def data_quality(self, period: str):
        if self.huge:
            return {
                "period": period,
                "message": "x" * 100_000,
                "items": [],
                "total_count": 0,
                "complete": True,
            }
        return {"period": period, "items": [], "total_count": 0, "complete": True}

    def source_evidence(self, *, cell_key=None, contribution_id=None):
        return {"kind": "cell", "items": [], "total_count": 0, "complete": True}

    def fact_pack(self) -> FactPack:
        return cast(FactPack, object())

    def window_summary(self, *, metric, window):
        return {"metric": metric, "window": window}

    def financial_metric(self, *, metric, period):
        return {"metric": metric, "period": period, "cells": {}}


def services(context: StubContext) -> ToolServices:
    return ToolServices(
        context=context, fact_pack=cast(FactPack, object()), verification_version="1.0.0"
    )


def test_registry_exposes_exactly_the_ten_documented_tools() -> None:
    registry = default_registry()
    assert registry.names == (
        "get_financial_metric",
        "get_pnl",
        "get_budget_variance",
        "get_cost_drivers",
        "get_variance_decomposition",
        "compare_periods",
        "get_data_quality",
        "get_source_evidence",
        "get_window_summary",
        "verify_claim",
    )
    manifest = registry.manifest()
    assert manifest["registry_version"] == "1.2.0"
    tools = cast(list[dict[str, object]], manifest["tools"])
    for entry in tools:
        assert entry["read_only"] is True
        assert "handler" not in entry
        limit = entry["max_payload_bytes"]
        assert isinstance(limit, int) and limit >= 1024


def test_window_tool_is_typed_and_bounded() -> None:
    class WindowContext(StubContext):
        def window_summary(self, *, metric, window):
            return {
                "kind": "amount",
                "metric": metric,
                "window": window,
                "metric_identity": "aggregate:pnl:ytd:revenue:2026-01..2026-11:actual_vs_budget",
                "status": "complete",
                "complete": True,
                "actual": "11770",
            }

    registry = default_registry()
    result, _ = registry.execute(
        ToolCall("c1", "get_window_summary", {"metric": "revenue", "window": "ytd"}),
        services(WindowContext()),
    )
    assert result.status is ToolResultStatus.OK
    assert result.payload["actual"] == "11770"

    refused, _ = registry.execute(
        ToolCall("c2", "get_window_summary", {"metric": "revenue", "window": "forever"}),
        services(WindowContext()),
    )
    assert refused.status is ToolResultStatus.REJECTED
    assert refused.error_code == "E_TOOL_INVALID_ARGUMENTS"


def test_unknown_tool_is_refused_without_execution() -> None:
    registry = default_registry()
    result, digest = registry.execute(ToolCall("c1", "drop_tables", {}), services(StubContext()))
    assert result.status is ToolResultStatus.REJECTED
    assert result.error_code == "E_TOOL_UNKNOWN"
    assert len(digest) == 64
    with pytest.raises(ToolNotFoundError):
        registry.spec("drop_tables")


def test_unknown_argument_and_sql_or_path_text_are_refused() -> None:
    registry = default_registry()
    context = StubContext()
    for arguments in (
        cast(dict[str, object], {"sql": "SELECT * FROM import_row"}),
        cast(dict[str, object], {"period": "2026-11; DROP TABLE claim"}),
        cast(dict[str, object], {"period": "../../etc/passwd"}),
        cast(dict[str, object], {"period": "2026-11", "path": "/etc/passwd"}),
    ):
        result, _ = registry.execute(ToolCall("c1", "get_pnl", arguments), services(context))
        assert result.status is ToolResultStatus.REJECTED
        assert result.error_code == "E_TOOL_INVALID_ARGUMENTS"


def test_binary_float_arguments_are_refused_at_the_call_boundary() -> None:
    # Binary floating point cannot even be serialised into a tool call: the
    # canonical-JSON boundary refuses it before the registry is reached.
    from finagentos.agent.errors import AgentRequestError

    with pytest.raises(AgentRequestError):
        ToolCall("c1", "get_budget_variance", {"min_abs": 1.5})


def test_invalid_period_and_enum_are_refused() -> None:
    registry = default_registry()
    context = StubContext()
    for arguments in (
        cast(dict[str, object], {"period": "2026-13"}),
        cast(dict[str, object], {"period": "November"}),
        cast(dict[str, object], {"section": "everything"}),
    ):
        result, _ = registry.execute(ToolCall("c1", "get_pnl", arguments), services(context))
        assert result.status is ToolResultStatus.REJECTED


def test_claim_with_a_forged_verification_status_is_refused() -> None:
    registry = default_registry()
    result, _ = registry.execute(
        ToolCall(
            "c1",
            "verify_claim",
            {"claim": {"claim_id": "c1", "status": "verified"}},
        ),
        services(StubContext()),
    )
    assert result.status is ToolResultStatus.REJECTED
    assert result.error_code == "E_TOOL_INVALID_ARGUMENTS"


def test_tool_scope_is_enforced() -> None:
    registry = default_registry()
    call = ToolCall("c1", "get_pnl", {})
    result, _ = registry.execute(call, services(StubContext()), allowed=("get_budget_variance",))
    assert result.status is ToolResultStatus.REJECTED
    assert result.error_code == "E_TOOL_UNKNOWN"


def test_large_but_trimmable_payload_is_bounded_and_marked_incomplete() -> None:
    registry = default_registry()
    result, _ = registry.execute(ToolCall("c1", "get_pnl", {}), services(StubContext()))
    assert result.status is ToolResultStatus.OK
    assert result.complete is False
    assert result.omitted_records > 0
    assert result.payload_bytes <= 64 * 1024
    assert result.payload["total_count"] == 5000
    items = result.payload["items"]
    assert isinstance(items, list)
    assert len(items) + result.omitted_records == 5000


def test_untrimmable_payload_is_refused_not_truncated() -> None:
    context = StubContext()
    context.huge = True
    registry = default_registry()
    result, _ = registry.execute(ToolCall("c1", "get_data_quality", {}), services(context))
    assert result.status is ToolResultStatus.REJECTED
    assert result.error_code == "E_TOOL_PAYLOAD_TOO_LARGE"


def test_registry_is_not_a_general_dispatch_surface() -> None:
    registry = default_registry()
    assert not hasattr(registry, "__getattr__")
    assert not hasattr(registry, "execute_python")
    with pytest.raises(ToolNotFoundError):
        registry.spec("__import__")
    spec = registry.spec("get_pnl")
    assert callable(spec.handler)
    assert "eval" not in spec.to_manifest()
    # A handler is never reachable through the manifest mapping.
    assert not any(callable(value) for value in registry.manifest().values())


def test_tool_execution_errors_are_contained() -> None:
    registry = ToolRegistry(())

    class Exploding(StubContext):
        def pnl(self, period: str, *, section: str | None = None):
            raise ToolExecutionError("no data", code="E_TOOL_NO_DATA")

    from finagentos.agent.tools import build_specs

    registry = ToolRegistry(build_specs())
    result, _ = registry.execute(ToolCall("c1", "get_pnl", {}), services(Exploding()))
    assert result.status is ToolResultStatus.REJECTED
    assert result.error_code == "E_TOOL_NO_DATA"
