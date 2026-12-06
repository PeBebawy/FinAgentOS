"""Smoke test: the installed package must be importable and well-formed.

This is the B0 acceptance check that ``finagentos`` can be imported from an
editable install and from a source checkout.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import finagentos


def test_package_imports() -> None:
    """The top-level package imports without error."""
    assert finagentos.__name__ == "finagentos"


def test_package_exposes_version() -> None:
    """The package exposes a non-empty version string."""
    assert isinstance(finagentos.__version__, str)
    assert finagentos.__version__


def test_package_is_typed() -> None:
    """The package ships a PEP 561 ``py.typed`` marker."""
    marker = Path(finagentos.__file__).parent / "py.typed"
    assert marker.is_file()


def test_package_is_importable_by_qualified_name() -> None:
    """``importlib.import_module`` resolves the package (editable install works)."""
    module = importlib.import_module("finagentos")
    assert module is finagentos
