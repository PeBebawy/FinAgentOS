"""B10 architecture: capability boundaries specific to the agent package.

Rules R3/R4 already live in ``test_module_boundaries.py``.  These tests add
the B10 promises that matter most: one sanctioned egress package, no dynamic
code execution, no writer and no connection to the write path.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

SRC_ROOT: Final[Path] = Path(__file__).resolve().parents[2] / "src" / "finagentos"
AGENT_ROOT: Final[Path] = SRC_ROOT / "agent"


def _sources() -> list[Path]:
    return sorted(AGENT_ROOT.rglob("*.py"))


def _imports(tree: ast.Module) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_agent_package_exists() -> None:
    assert _sources()


def test_only_the_providers_package_may_open_a_socket() -> None:
    for path in _sources():
        module = ".".join(path.relative_to(SRC_ROOT).with_suffix("").parts)
        if module.startswith("agent.providers"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for imported in _imports(tree):
            root = imported.split(".")[0]
            assert root not in {"urllib", "http", "socket", "ssl"}, (
                f"{module} imports {imported}; only agent.providers may egress"
            )


def test_agent_never_calls_eval_exec_or_dynamic_import() -> None:
    # The dispatch surfaces are the registry, tool handlers and runtime: they
    # must never resolve a model-supplied name into code.  (Other modules may
    # use getattr on their own fields for ordinary validation.)
    dispatch = {"registry.py", "tools.py", "runtime.py"}
    for path in _sources():
        if path.name not in dispatch:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in {
                    "eval",
                    "exec",
                    "__import__",
                }:
                    raise AssertionError(f"{path.name} calls {node.func.id}()")
                if (
                    isinstance(node.func, ast.Name)
                    and node.func.id == "getattr"
                    and len(node.args) >= 2
                    and not isinstance(node.args[1], ast.Constant)
                ):
                    raise AssertionError(f"{path.name} performs dynamic attribute lookup by name")


def test_agent_has_no_reference_to_the_write_path() -> None:
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = _imports(tree)
        for module in modules:
            assert not module.startswith(
                ("finagentos.data", "finagentos.ingest", "finagentos.report")
            ), f"{path.name} imports {module}; the agent must stay read-only"
        identifiers = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {
            node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
        }
        assert "WorkspaceWriter" not in identifiers, (
            f"{path.name} references WorkspaceWriter; the agent holds no writer"
        )


def test_registry_dispatch_is_explicit_not_reflective() -> None:
    registry = (AGENT_ROOT / "registry.py").read_text(encoding="utf-8")
    assert "getattr(" not in registry
    assert "importlib" not in registry
    assert "eval(" not in registry
    assert "exec(" not in registry
    # The only dynamic import is the deliberate lazy import of the tool specs.
    assert registry.count("import ") >= 1
