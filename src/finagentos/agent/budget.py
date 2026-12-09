"""The execution and budget governor (B10.3).

All limits are enforced in one place, *before* work is dispatched.  The
governor tracks model calls, tool calls, provider-reported token usage,
individual and cumulative tool payload sizes, retries and wall-clock time.
The clock is injectable and monotonic in production, so the limit logic is
deterministic under test and never reaches into financial calculation or
digest code.

Token accounting is deliberately honest:

* provider-reported usage is *reported*;
* when usage is missing the run records an *estimated* charge and marks the
  call as unknown-usage;
* the governor never claims an exact hard token or monetary guarantee the
  provider does not make, and it never invents model pricing.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

from finagentos.agent.errors import BudgetDimension, BudgetExhausted

__all__ = ["BudgetGovernor", "BudgetLimits", "BudgetUsage", "TokenUsage"]

#: Hard ceiling for a single tool response, matching the architecture.
DEFAULT_MAX_TOOL_PAYLOAD_BYTES: Final[int] = 256 * 1024
#: Hard ceiling for all tool output in one run.
DEFAULT_MAX_CUMULATIVE_PAYLOAD_BYTES: Final[int] = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    """The documented per-task limits (docs/ARCHITECTURE.md §9.2)."""

    max_tool_calls: int = 20
    max_model_calls: int = 8
    max_wall_seconds: float = 120.0
    max_tokens: int = 32_000
    max_tool_payload_bytes: int = DEFAULT_MAX_TOOL_PAYLOAD_BYTES
    max_cumulative_payload_bytes: int = DEFAULT_MAX_CUMULATIVE_PAYLOAD_BYTES
    max_retries: int = 2

    def __post_init__(self) -> None:
        """Refuse non-positive or nonsensical limits."""
        for name in (
            "max_tool_calls",
            "max_model_calls",
            "max_tokens",
            "max_tool_payload_bytes",
            "max_cumulative_payload_bytes",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if not isinstance(self.max_wall_seconds, (int, float)) or isinstance(
            self.max_wall_seconds, bool
        ):
            raise ValueError("max_wall_seconds must be a number")
        if self.max_wall_seconds <= 0:
            raise ValueError("max_wall_seconds must be positive")
        if isinstance(self.max_retries, bool) or not isinstance(self.max_retries, int):
            raise ValueError("max_retries must be an integer")
        if self.max_retries < 0:
            raise ValueError("max_retries must not be negative")


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Provider-reported usage for one model call.

    ``None`` means the provider did not report that figure; it is never
    replaced by zero, because zero would silently understate consumption.
    """

    input_tokens: int | None = None
    output_tokens: int | None = None

    def __post_init__(self) -> None:
        """Validate reported counts."""
        for name, value in (
            ("input_tokens", self.input_tokens),
            ("output_tokens", self.output_tokens),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"{name} must be a non-negative integer or None")

    @property
    def total(self) -> int | None:
        """Return the reported total, or ``None`` if either side is missing."""
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens

    @property
    def is_complete(self) -> bool:
        """Return whether both sides were reported."""
        return self.input_tokens is not None and self.output_tokens is not None


@dataclass(slots=True)
class BudgetUsage:
    """Observed consumption of one run."""

    model_calls: int = 0
    failed_model_calls: int = 0
    tool_calls: int = 0
    reported_input_tokens: int = 0
    reported_output_tokens: int = 0
    estimated_tokens: int = 0
    unknown_usage_calls: int = 0
    payload_bytes: int = 0
    largest_tool_payload_bytes: int = 0
    retries: int = 0
    elapsed_seconds: float = 0.0

    @property
    def charged_tokens(self) -> int:
        """Return the token charge used against the budget.

        Reported input/output counts are authoritative when present; the
        remainder is the conservative estimate recorded at dispatch time.
        """
        return max(
            self.reported_input_tokens + self.reported_output_tokens,
            self.estimated_tokens,
        )

    @property
    def remaining_tokens(self) -> int:
        """Return the remaining token allowance (never negative)."""
        return max(0, self.token_limit - self.charged_tokens)

    token_limit: int = field(default=0, repr=False)


class BudgetGovernor:
    """Central, single-use budget governor for one agent run."""

    def __init__(
        self,
        limits: BudgetLimits | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        cancellation: Callable[[], bool] | None = None,
    ) -> None:
        """Create a governor; ``clock`` must be monotonic in production."""
        self.limits = limits or BudgetLimits()
        self._clock = clock
        self._cancellation = cancellation
        self._started = clock()
        self.usage = BudgetUsage()
        self.usage.token_limit = self.limits.max_tokens

    # -- time --------------------------------------------------------------

    def check_active(self) -> None:
        """Raise when the run is cancelled or over its wall-clock budget."""
        if self._cancellation is not None and self._cancellation():
            raise BudgetExhausted(
                BudgetDimension.WALL_CLOCK, "the agent run was cancelled by its owner"
            )
        elapsed = self._clock() - self._started
        self.usage.elapsed_seconds = max(0.0, elapsed)
        if elapsed > self.limits.max_wall_seconds:
            raise BudgetExhausted(
                BudgetDimension.WALL_CLOCK,
                f"wall-clock budget of {self.limits.max_wall_seconds:g}s exhausted",
            )

    def finalize(self) -> None:
        """Record the actual elapsed duration after the last unit of work.

        ``check_active`` samples the clock before work is dispatched, so its
        last sample can be near zero even when a provider call then blocks
        for seconds.  The run calls this once at the end to record real time.
        """
        self.usage.elapsed_seconds = max(0.0, self._clock() - self._started)

    # -- model calls -------------------------------------------------------

    def consume_model_call(self, *, estimated_tokens: int) -> None:
        """Reserve one model call and its conservative token estimate.

        Raises:
            BudgetExhausted: the model-call or token budget is already spent.
        """
        if isinstance(estimated_tokens, bool) or not isinstance(estimated_tokens, int):
            raise ValueError("estimated tokens must be an integer")
        if estimated_tokens < 0:
            raise ValueError("estimated tokens must not be negative")
        self.check_active()
        if self.usage.model_calls >= self.limits.max_model_calls:
            raise BudgetExhausted(
                BudgetDimension.MODEL_CALLS,
                f"model-call budget of {self.limits.max_model_calls} exhausted",
            )
        projected = self.usage.charged_tokens + estimated_tokens
        if projected > self.limits.max_tokens:
            raise BudgetExhausted(
                BudgetDimension.TOKENS,
                f"token budget of {self.limits.max_tokens} would be exceeded",
            )
        self.usage.model_calls += 1
        self.usage.estimated_tokens += estimated_tokens

    def record_model_usage(self, usage: TokenUsage | None, *, estimated_tokens: int) -> None:
        """Record a provider's usage report, or its absence.

        ``estimated_tokens`` is the charge already reserved at dispatch; the
        estimate remains in the running total when usage is missing so that
        an uncooperative provider cannot buy unlimited calls.
        """
        if usage is None or not usage.is_complete:
            self.usage.unknown_usage_calls += 1
            return
        assert usage.input_tokens is not None and usage.output_tokens is not None
        self.usage.reported_input_tokens += usage.input_tokens
        self.usage.reported_output_tokens += usage.output_tokens
        actual = usage.input_tokens + usage.output_tokens
        # Release the reservation when the provider reported less than the
        # conservative estimate; never let a report erase a higher estimate.
        if actual > estimated_tokens:
            self.usage.estimated_tokens += actual - estimated_tokens

    def record_failed_attempt(self) -> None:
        """Account for a failed model attempt without weakening the governor.

        The dispatch-time reservation stays charged because a failed request
        may still have reached — and been billed by — the provider.  No
        provider usage was observed, so the attempt is unknown-usage rather
        than zero-cost.
        """
        self.usage.failed_model_calls += 1
        self.usage.unknown_usage_calls += 1

    # -- tool calls and payloads ------------------------------------------

    def consume_tool_call(self) -> None:
        """Charge one tool call against the tool-call budget."""
        self.check_active()
        if self.usage.tool_calls >= self.limits.max_tool_calls:
            raise BudgetExhausted(
                BudgetDimension.TOOL_CALLS,
                f"tool-call budget of {self.limits.max_tool_calls} exhausted",
            )
        self.usage.tool_calls += 1

    def charge_tool_payload(self, size_bytes: int) -> None:
        """Charge one tool response against the individual and cumulative limits.

        Raises:
            BudgetExhausted: a response is too large or the cumulative budget
                is exhausted.
        """
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes < 0:
            raise ValueError("payload size must be a non-negative integer")
        if size_bytes > self.limits.max_tool_payload_bytes:
            raise BudgetExhausted(
                BudgetDimension.TOOL_PAYLOAD,
                f"tool response of {size_bytes} bytes exceeds the "
                f"{self.limits.max_tool_payload_bytes}-byte limit",
            )
        if self.usage.payload_bytes + size_bytes > self.limits.max_cumulative_payload_bytes:
            raise BudgetExhausted(
                BudgetDimension.CUMULATIVE_PAYLOAD,
                f"cumulative tool payload budget of "
                f"{self.limits.max_cumulative_payload_bytes} bytes exhausted",
            )
        self.usage.payload_bytes += size_bytes
        self.usage.largest_tool_payload_bytes = max(
            self.usage.largest_tool_payload_bytes, size_bytes
        )

    def consume_retry(self) -> None:
        """Charge one retry, refusing unbounded retry loops."""
        if self.usage.retries >= self.limits.max_retries:
            raise BudgetExhausted(
                BudgetDimension.RETRIES,
                f"retry budget of {self.limits.max_retries} exhausted",
            )
        self.usage.retries += 1
