"""Architecture tests for the financial domain package.

Rules enforced here, beyond the module-direction rules already covered in
``tests/architecture/test_module_boundaries.py``:

* **D1** ``finagentos.domain`` imports the standard library and ``domain``
  itself — no third-party package, no sibling FinAgentOS package.
* **D2** ``finagentos.domain`` contains no binary floating-point literal and
  no ``float`` conversion (PRD §7.1: binary floating point is prohibited in
  every money path).
* **D3** ``finagentos.domain`` reads no clock and draws no randomness, so
  every value it produces is reproducible (AGENTS.md rule 6).
* **D4** ``finagentos.domain`` opens no socket and starts no process.
* **D5** The domain package is importable as a whole and exposes its public
  API.

The walker is an AST visitor; it adds no third-party dependency.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

import pytest

SRC_ROOT: Final[Path] = Path(__file__).resolve().parents[2] / "src" / "finagentos"
DOMAIN_ROOT: Final[Path] = SRC_ROOT / "domain"

#: Standard-library modules the domain layer is allowed to use.
ALLOWED_DOMAIN_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "__future__",
        "dataclasses",
        "datetime",
        "decimal",
        "enum",
        "hashlib",
        "json",
        "re",
        "typing",
        "collections",
        "collections.abc",
        "functools",
        "itertools",
        "math",
        "calendar",
    }
)

#: Modules that would break determinism or open the host to the outside.
FORBIDDEN_DOMAIN_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "random",
        "secrets",
        "socket",
        "subprocess",
        "threading",
        "multiprocessing",
        "urllib",
        "urllib.request",
        "http",
        "http.client",
        "sqlite3",
        "asyncio",
        "time",
        "os",
    }
)


def _domain_sources() -> list[Path]:
    """Return every source file of the domain package, sorted."""
    return sorted(DOMAIN_ROOT.rglob("*.py"))


def _parse(path: Path) -> ast.Module:
    """Parse a source file into an AST."""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _absolute_imports(tree: ast.Module) -> set[str]:
    """Collect the dotted names of the absolute imports of a module."""
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules.add(node.module)
    return modules


def test_domain_package_has_sources() -> None:
    """Guard: the walker must see the domain sources."""
    assert _domain_sources(), "no Python sources found under src/finagentos/domain"


def test_d1_domain_imports_only_stdlib_and_domain() -> None:
    """The domain layer is a leaf: no third-party and no sibling packages."""
    for path in _domain_sources():
        for imported in _absolute_imports(_parse(path)):
            root = imported.split(".")[0]
            if root == "finagentos":
                assert imported.startswith("finagentos.domain"), (
                    f"{path.name} imports {imported}; domain may only import domain"
                )
                continue
            assert root in ALLOWED_DOMAIN_IMPORTS, (
                f"{path.name} imports {imported}; not permitted in the domain layer"
            )


def test_d2_domain_contains_no_binary_floating_point() -> None:
    """No float literal and no float() conversion in the domain layer."""
    for path in _domain_sources():
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                pytest.fail(f"{path.name} contains the float literal {node.value!r}")
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "float"
            ):
                pytest.fail(f"{path.name} calls float(); money is never binary floating point")


def test_d3_domain_reads_no_clock_and_draws_no_randomness() -> None:
    """The domain layer is reproducible: no clock read, no randomness.

    ``datetime`` and ``calendar`` are permitted for *calendar arithmetic*
    (the first and last day of a month), but the current time is never read:
    ``now()``, ``today()``, ``utcnow()`` and the monotonic clocks are
    forbidden, and no module may draw randomness.
    """
    clock_reads: Final[frozenset[str]] = frozenset(
        {"now", "today", "utcnow", "time", "monotonic", "perf_counter", "random", "randint"}
    )
    for path in _domain_sources():
        for imported in _absolute_imports(_parse(path)):
            root = imported.split(".")[0]
            assert root not in {"random", "secrets", "time"}, (
                f"{path.name} imports {imported}; the domain layer must stay deterministic"
            )
        for node in ast.walk(_parse(path)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in clock_reads
            ):
                pytest.fail(f"{path.name} calls {node.func.attr}(); no clock in the domain layer")


def test_d4_domain_opens_no_socket_and_starts_no_process() -> None:
    """The domain layer never reaches outside the process."""
    for path in _domain_sources():
        for imported in _absolute_imports(_parse(path)):
            root = imported.split(".")[0]
            assert root not in FORBIDDEN_DOMAIN_IMPORTS, (
                f"{path.name} imports {imported}; not permitted in the domain layer"
            )


def test_d5_domain_package_exposes_its_public_api() -> None:
    """The package imports and publishes the documented names."""
    import finagentos.domain as domain

    for name in domain.__all__:
        assert hasattr(domain, name), f"domain.__all__ advertises a missing name: {name}"


def test_d5_domain_values_are_immutable() -> None:
    """The value types are frozen: they cannot be mutated in place."""
    import decimal

    from finagentos.domain.currency import Currency
    from finagentos.domain.money import Money
    from finagentos.domain.periods import FiscalCalendar, Period

    money = Money.of(decimal.Decimal("1.00"), Currency("EUR", 2))
    with pytest.raises((AttributeError, TypeError)):
        money.amount = decimal.Decimal("2.00")  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        Period(2026, 1).month = 2  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        FiscalCalendar(1).start_month = 2  # type: ignore[misc]
