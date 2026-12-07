"""Deterministic, offline demonstration kit (B8).

``finagentos demo`` runs this package: a fictional company is generated from
committed constants, imported through the normal pipeline, computed by the
kernel, verified, reported and independently recomputed.
"""

from __future__ import annotations

from finagentos.demo.agent_demo import AgentDemoResult, AgentDemoScenario, run_agent_demo
from finagentos.demo.workflow import DEMO_NOW, DemoResult, run_demo

__all__ = [
    "DEMO_NOW",
    "AgentDemoResult",
    "AgentDemoScenario",
    "DemoResult",
    "run_agent_demo",
    "run_demo",
]
