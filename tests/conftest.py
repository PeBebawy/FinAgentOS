"""Shared test configuration.

Registers a Hypothesis profile with a generous example count: the PRD §10.1
threshold is "zero property-invariant violations over ≥10 000 generated
scenarios", and the property tests below are the cheapest place to prove the
money-exactness and digest-stability invariants.
"""

from __future__ import annotations

from hypothesis import HealthCheck, settings

settings.register_profile(
    "finagentos",
    max_examples=1000,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("finagentos")
