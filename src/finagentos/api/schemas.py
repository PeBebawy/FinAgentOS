"""Request schemas for the versioned API.

Only request shapes live here.  Responses are canonical JSON objects built
from kernel output so that authoritative money is always a decimal *string*
and never a binary float.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = [
    "AgentRunRequest",
    "ClaimVerifyRequest",
    "ComputeRequest",
    "DemoRequest",
    "ReviewRequest",
    "WorkspaceCreateRequest",
]


class WorkspaceCreateRequest(BaseModel):
    """Create a workspace from an explicit, validated chart document."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=120)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    fiscal_year_start_month: int = Field(ge=1, le=12)
    model_version: str = Field(min_length=1, max_length=32)
    periods: list[str] = Field(min_length=1, max_length=120)
    accounts: list[dict[str, Any]] = Field(min_length=1, max_length=500)

    @field_validator("periods")
    @classmethod
    def _periods_are_keys(cls, value: list[str]) -> list[str]:
        """Refuse anything that is not a YYYY-MM key."""
        for period in value:
            if (
                len(period) != 7
                or period[4] != "-"
                or not (period[:4].isdigit() and period[5:].isdigit())
            ):
                raise ValueError(f"period {period!r} is not a YYYY-MM key")
        return value


class DemoRequest(BaseModel):
    """Initialise the deterministic synthetic Northwind workspace."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: str = Field(default="northwind-demo", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")


class ComputeRequest(BaseModel):
    """Compute and persist one period from an explicit dataset selection."""

    model_config = ConfigDict(extra="forbid")

    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    actual_batch: str = Field(min_length=1, max_length=128)
    budget_batch: str = Field(min_length=1, max_length=128)
    comparison_basis: str | None = Field(default=None, max_length=32)
    snapshot_id: str | None = Field(default=None, max_length=128)


class ReviewRequest(BaseModel):
    """Append a human annotation or rejection to the claim ledger."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["annotate", "reject"]
    reason: str = Field(min_length=3, max_length=1000)
    reviewer: str = Field(default="controller", min_length=1, max_length=80)


class AgentRunRequest(BaseModel):
    """Run one bounded financial question in an authorised snapshot."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=4000)
    snapshot_id: str = Field(min_length=1, max_length=128)
    period: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    provider: Literal["scripted", "ollama", "openai_compatible", "nebius"] = "scripted"

    @field_validator("question")
    @classmethod
    def _no_nul(cls, value: str) -> str:
        """Refuse NUL bytes and blank questions."""
        if not value.strip():
            raise ValueError("the question must not be blank")
        if "\x00" in value:
            raise ValueError("the question must not contain NUL")
        return value


class ClaimVerifyRequest(BaseModel):
    """Verify structured typed claims against one persisted snapshot."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=128)
    claims: list[dict[str, Any]] = Field(min_length=1, max_length=200)
