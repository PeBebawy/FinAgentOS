"""Errors raised at the reporting boundary."""

from __future__ import annotations

__all__ = ["ReportError"]


class ReportError(ValueError):
    """A report input is inconsistent with the trust boundary."""
