"""Deterministic, offline demonstration kit (B8).

``finagentos demo`` runs this package: a fictional company is generated from
committed constants, imported through the normal pipeline, computed by the
kernel, verified, reported and independently recomputed.
"""

from __future__ import annotations

from finagentos.demo.workflow import DEMO_NOW, DemoResult, run_demo

__all__ = ["DEMO_NOW", "DemoResult", "run_demo"]
