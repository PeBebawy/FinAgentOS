"""FastAPI dependencies resolving application-scoped services."""

from __future__ import annotations

from typing import Any

from fastapi import Request

from finagentos.api.config import ApiConfig
from finagentos.api.security import OperationGuard, WorkspaceRegistry

__all__ = ["get_config", "get_guard", "get_registry"]


def get_config(request: Request) -> ApiConfig:
    """Return the immutable application configuration."""
    config: ApiConfig = request.app.state.config
    return config


def get_registry(request: Request) -> WorkspaceRegistry:
    """Return the workspace registry bound to the configured root."""
    registry: WorkspaceRegistry = request.app.state.registry
    return registry


def get_guard(request: Request) -> OperationGuard:
    """Return the process-wide operation guard."""
    guard: OperationGuard = request.app.state.guard
    return guard


def app_state(request: Request) -> Any:
    """Return the application state (typed as ``Any`` for route convenience)."""
    return request.app.state
