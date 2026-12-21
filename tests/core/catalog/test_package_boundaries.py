"""The catalog package's layering and lean-path guard, inherited by every module added to it.

``core/catalog`` decides from a vault's own state and reaches git only through ``VaultVcs``. It
sits below every adapter, so it may import none of them, and it stays on the lean path: building
or checking a catalog loads no package of the ``evals`` extra and no ``knotica.programs``. It
uses the standard library and ``knotica`` alone, so a package outside both is refused wherever it
appears; the MCP boundary is the one place a third-party package belongs. This test checks the
direct imports of every module and pins the package's file set to the fourteen the design counts.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

import knotica.core.catalog

PACKAGE_DIR = Path(knotica.core.catalog.__file__).resolve().parent

#: The package's fourteen files, built once so the count a design document publishes stays true.
MODULES = (
    "__init__",
    "listing",
    "index_sections",
    "address",
    "gather",
    "stamp",
    "render",
    "build",
    "create",
    "offer",
    "state",
    "coverage",
    "thresholds",
    "guard",
)

#: What the package must never import, by top-level or dotted prefix.
FORBIDDEN = (
    "knotica.mcp_server",
    "knotica.cli",
    "knotica.evals",
    "knotica.programs",
    "anthropic",
    "dspy",
    "litellm",
)

#: The only top-level names a module here may import besides the standard library.
OWN_PACKAGE = "knotica"


def _imported_modules(source: str) -> set[str]:
    """Every absolute module a source text imports, as the dotted name it writes."""
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module)
            # ``from knotica import cli`` names a package through its parent.
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)
    return imported


def _forbidden_among(imported: set[str]) -> list[str]:
    return sorted(
        name
        for name in imported
        if any(name == banned or name.startswith(f"{banned}.") for banned in FORBIDDEN)
    )


def _third_party_among(imported: set[str]) -> list[str]:
    return sorted(
        name
        for name in imported
        if name.split(".")[0] not in sys.stdlib_module_names and name.split(".")[0] != OWN_PACKAGE
    )


def _is_docstring(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


@pytest.mark.parametrize("module", MODULES)
def test_a_catalog_module_imports_no_adapter_and_no_billed_client(module: str) -> None:
    source = (PACKAGE_DIR / f"{module}.py").read_text(encoding="utf-8")

    assert _forbidden_among(_imported_modules(source)) == []


@pytest.mark.parametrize("module", MODULES)
def test_a_catalog_module_imports_nothing_but_the_standard_library_and_knotica(
    module: str,
) -> None:
    source = (PACKAGE_DIR / f"{module}.py").read_text(encoding="utf-8")

    assert _third_party_among(_imported_modules(source)) == []


def test_the_package_holds_exactly_the_fourteen_files_the_design_counts() -> None:
    on_disk = sorted(path.stem for path in PACKAGE_DIR.glob("*.py"))

    assert on_disk == sorted(MODULES)


def test_the_package_init_re_exports_nothing() -> None:
    tree = ast.parse((PACKAGE_DIR / "__init__.py").read_text(encoding="utf-8"))

    statements = [node for node in tree.body if not _is_docstring(node)]

    assert statements == []


@pytest.mark.parametrize(
    "line",
    [
        "from knotica.mcp_server import tool_params",
        "import knotica.cli.vault",
        "from knotica import evals",
        "from knotica.programs.query import Query",
        "import anthropic",
        "from dspy import Module",
        "import litellm",
    ],
)
def test_the_scan_catches_each_forbidden_import_it_names(line: str) -> None:
    assert _forbidden_among(_imported_modules(line)) != []


@pytest.mark.parametrize(
    "line",
    ["import pydantic", "from mcp.server.fastmcp import FastMCP", "import yaml.nodes"],
)
def test_the_scan_catches_a_third_party_package_it_names(line: str) -> None:
    assert _third_party_among(_imported_modules(line)) != []


def test_the_scan_lets_the_package_import_the_standard_library_and_its_core_siblings() -> None:
    imported = _imported_modules(
        "from __future__ import annotations\n"
        "import json\n"
        "from dataclasses import dataclass\n"
        "from knotica.core.vcs import VaultVcs\n"
    )

    assert _forbidden_among(imported) == []
    assert _third_party_among(imported) == []
