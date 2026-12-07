"""Use-case services shared by the CLI (and a future API).

This package connects the deterministic kernel to durable storage.  It never
computes a financial value of its own: every number is produced by
``finagentos.kernel`` and copied into a stored cell.
"""

from __future__ import annotations
