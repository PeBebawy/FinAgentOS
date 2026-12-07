"""Shared reporting fixtures."""

from __future__ import annotations

import pytest
from support import make_snapshot  # type: ignore[import-not-found]


@pytest.fixture
def snapshot():
    return make_snapshot()
