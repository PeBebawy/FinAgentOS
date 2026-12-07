"""B10.3: the budget governor enforces every documented limit."""

from __future__ import annotations

import pytest

from finagentos.agent.budget import BudgetGovernor, BudgetLimits, TokenUsage
from finagentos.agent.errors import BudgetDimension, BudgetExhausted


class FixedClock:
    """A deterministic monotonic clock for budget tests."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_default_limits_match_the_documented_architecture() -> None:
    limits = BudgetLimits()
    assert limits.max_tool_calls == 20
    assert limits.max_model_calls == 8
    assert limits.max_wall_seconds == 120.0
    assert limits.max_tokens == 32_000
    assert limits.max_tool_payload_bytes == 256 * 1024
    assert limits.max_cumulative_payload_bytes == 2 * 1024 * 1024


def test_invalid_limits_are_refused() -> None:
    with pytest.raises(ValueError):
        BudgetLimits(max_tool_calls=0)
    with pytest.raises(ValueError):
        BudgetLimits(max_wall_seconds=0)
    with pytest.raises(ValueError):
        BudgetLimits(max_retries=-1)


def test_model_call_count_is_enforced() -> None:
    governor = BudgetGovernor(BudgetLimits(max_model_calls=2, max_tokens=1_000_000))
    governor.consume_model_call(estimated_tokens=10)
    governor.consume_model_call(estimated_tokens=10)
    with pytest.raises(BudgetExhausted) as info:
        governor.consume_model_call(estimated_tokens=10)
    assert info.value.dimension is BudgetDimension.MODEL_CALLS


def test_token_budget_is_enforced_before_dispatch() -> None:
    governor = BudgetGovernor(BudgetLimits(max_model_calls=10, max_tokens=100))
    governor.consume_model_call(estimated_tokens=60)
    with pytest.raises(BudgetExhausted) as info:
        governor.consume_model_call(estimated_tokens=60)
    assert info.value.dimension is BudgetDimension.TOKENS


def test_wall_clock_uses_the_injected_monotonic_clock() -> None:
    clock = FixedClock()
    governor = BudgetGovernor(BudgetLimits(max_wall_seconds=10), clock=clock)
    clock.now = 9.5
    governor.check_active()
    clock.now = 10.1
    with pytest.raises(BudgetExhausted) as info:
        governor.check_active()
    assert info.value.dimension is BudgetDimension.WALL_CLOCK


def test_cancellation_stops_new_work() -> None:
    governor = BudgetGovernor(cancellation=lambda: True)
    with pytest.raises(BudgetExhausted):
        governor.consume_model_call(estimated_tokens=1)


def test_tool_calls_and_payloads_are_charged() -> None:
    governor = BudgetGovernor(
        BudgetLimits(
            max_tool_calls=1,
            max_tool_payload_bytes=100,
            max_cumulative_payload_bytes=150,
        )
    )
    governor.consume_tool_call()
    with pytest.raises(BudgetExhausted) as info:
        governor.consume_tool_call()
    assert info.value.dimension is BudgetDimension.TOOL_CALLS

    governor.charge_tool_payload(100)
    with pytest.raises(BudgetExhausted) as info:
        governor.charge_tool_payload(100)
    assert info.value.dimension is BudgetDimension.CUMULATIVE_PAYLOAD

    with pytest.raises(BudgetExhausted) as info:
        governor.charge_tool_payload(101)
    assert info.value.dimension is BudgetDimension.TOOL_PAYLOAD


def test_retries_are_bounded() -> None:
    governor = BudgetGovernor(BudgetLimits(max_retries=1))
    governor.consume_retry()
    with pytest.raises(BudgetExhausted) as info:
        governor.consume_retry()
    assert info.value.dimension is BudgetDimension.RETRIES


def test_reported_usage_is_separate_from_the_estimate() -> None:
    governor = BudgetGovernor(BudgetLimits(max_tokens=10_000))
    governor.consume_model_call(estimated_tokens=500)
    governor.record_model_usage(TokenUsage(input_tokens=10, output_tokens=5), estimated_tokens=500)
    assert governor.usage.reported_input_tokens == 10
    assert governor.usage.reported_output_tokens == 5
    assert governor.usage.unknown_usage_calls == 0
    # The conservative estimate is never erased by a lower report.
    assert governor.usage.charged_tokens == 500


def test_missing_usage_is_recorded_as_unknown_and_still_charged() -> None:
    governor = BudgetGovernor(BudgetLimits(max_tokens=10_000))
    governor.consume_model_call(estimated_tokens=400)
    governor.record_model_usage(None, estimated_tokens=400)
    governor.consume_model_call(estimated_tokens=400)
    governor.record_model_usage(TokenUsage(input_tokens=5), estimated_tokens=400)
    assert governor.usage.unknown_usage_calls == 2
    assert governor.usage.charged_tokens == 800
    assert governor.usage.remaining_tokens == 10_000 - 800


def test_higher_reported_usage_raises_the_charge() -> None:
    governor = BudgetGovernor(BudgetLimits(max_tokens=10_000))
    governor.consume_model_call(estimated_tokens=100)
    governor.record_model_usage(TokenUsage(input_tokens=90, output_tokens=80), estimated_tokens=100)
    assert governor.usage.charged_tokens == 170
