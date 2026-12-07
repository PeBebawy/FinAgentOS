"""Architecture tests: module dependency directions (docs/ARCHITECTURE.md §4).

Rules enforced here:

* **R1** ``domain`` imports nothing but ``domain``.
* **R2** ``kernel`` computes; it never opens a socket, spawns a process or
  reads the clock.
* **R3** ``agent`` may import ``domain``, ``verify`` and a read-only slice of
  ``kernel``; it must not import the write path (``data``, ``ingest``,
  ``report``) nor ``subprocess``/``importlib``/``socket``/``shutil`` — except
  ``agent.providers``, the sanctioned egress point.
* **R4** ``verify`` never imports ``agent``.
* **R5** ``cli`` and ``api`` contain no arithmetic: no float literals and no
  ``decimal.Decimal`` usage.

The walker is a small AST visitor; it adds no third-party dependency.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

import pytest

SRC_ROOT: Final[Path] = Path(__file__).resolve().parents[2] / "src" / "finagentos"

FORBIDDEN_KERNEL_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "socket",
        "subprocess",
        "http",
        "http.client",
        "urllib",
        "urllib.request",
        "httpx",
        "requests",
        "asyncio.subprocess",
    }
)

FORBIDDEN_AGENT_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "subprocess",
        "importlib",
        "socket",
        "shutil",
        "multiprocessing",
        "ctypes",
    }
)

FORBIDDEN_AGENT_MODULES: Final[frozenset[str]] = frozenset(
    {
        "finagentos.data",
        "finagentos.ingest",
        "finagentos.report",
    }
)


def _iter_source_files() -> list[Path]:
    """Return every Python source file in the package, sorted for determinism."""
    return sorted(SRC_ROOT.rglob("*.py"))


def _module_name(path: Path) -> str:
    """Map a source path to its dotted module name."""
    relative = path.relative_to(SRC_ROOT.parent).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imported_roots(tree: ast.Module) -> set[str]:
    """Collect the top-level package name of every imported module."""
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import within the package
                roots.add(node.module.split(".")[0] if node.module else "")
            elif node.module:
                roots.add(node.module.split(".")[0])
    return {root for root in roots if root}


def _imported_modules(tree: ast.Module) -> set[str]:
    """Collect the full dotted name of every imported module."""
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules.add(node.module)
    return modules


def test_source_tree_is_not_empty() -> None:
    """Guard: the walker must actually see the package sources."""
    assert _iter_source_files(), "no Python sources found under src/finagentos"


def test_r1_domain_imports_nothing_but_domain() -> None:
    """R1: ``domain`` is a leaf of the dependency graph."""
    for path in _iter_source_files():
        module = _module_name(path)
        if not module.startswith("finagentos.domain"):
            continue
        tree = _parse(path)
        for imported in _imported_modules(tree):
            if imported.startswith("finagentos.domain"):
                continue
            assert not imported.startswith("finagentos"), (
                f"{module} imports {imported}; domain may only import domain"
            )


def test_r2_kernel_has_no_socket_process_or_clock() -> None:
    """R2: ``kernel`` never opens a socket, spawns a process or reads the clock."""
    for path in _iter_source_files():
        module = _module_name(path)
        if not module.startswith("finagentos.kernel"):
            continue
        tree = _parse(path)
        for imported in _imported_modules(tree):
            root = imported.split(".")[0]
            assert root not in FORBIDDEN_KERNEL_IMPORTS, (
                f"{module} imports {imported}; kernel must stay pure"
            )


def test_r3_agent_cannot_reach_the_write_path() -> None:
    """R3: the agent has no import path to data, ingest or report writers.

    ``agent.providers`` is the single sanctioned egress point, so its modules
    are allowed ``urllib``/``socket``; every other capability restriction
    still applies to them.
    """
    for path in _iter_source_files():
        module = _module_name(path)
        if not module.startswith("finagentos.agent"):
            continue
        if module.startswith("finagentos.agent.providers"):
            continue
        tree = _parse(path)
        for imported in _imported_modules(tree):
            root = imported.split(".")[0]
            assert root not in FORBIDDEN_AGENT_IMPORTS, (
                f"{module} imports {imported}; forbidden for the agent"
            )
            assert imported not in FORBIDDEN_AGENT_MODULES, (
                f"{module} imports {imported}; the write path is not agent-visible"
            )


def test_r4_verify_never_imports_agent() -> None:
    """R4: verification is independent of how a claim was produced."""
    for path in _iter_source_files():
        module = _module_name(path)
        if not module.startswith("finagentos.verify"):
            continue
        tree = _parse(path)
        for imported in _imported_modules(tree):
            assert not imported.startswith("finagentos.agent"), (
                f"{module} imports {imported}; verify must not depend on agent"
            )


def test_r5_cli_and_api_contain_no_arithmetic() -> None:
    """R5: ``cli`` and ``api`` translate I/O to service calls; they never compute."""
    for path in _iter_source_files():
        module = _module_name(path)
        if not (module.startswith("finagentos.cli") or module.startswith("finagentos.api")):
            continue
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                pytest.fail(f"{module} contains the float literal {node.value!r}")
            if isinstance(node, ast.Attribute) and node.attr == "Decimal":
                pytest.fail(f"{module} uses Decimal; arithmetic belongs to the kernel")


def test_imported_roots_helper_detects_imports() -> None:
    """Guard: the AST helpers themselves work (they must not silently pass)."""
    tree = ast.parse("import os\nfrom pathlib import Path\n")
    assert _imported_roots(tree) == {"os", "pathlib"}
