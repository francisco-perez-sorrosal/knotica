"""The session package's layering and lean-path guard, inherited by every module added to it.

``core/session`` decides from a vault's own state and reaches git only through ``VaultVcs``. It
sits below every adapter, so it may import none of them. It stays on the lean path: beginning
a session loads no package of the ``evals`` extra (``anthropic``, ``dspy``, ``litellm``) and no
``knotica.programs``. No module here imports ``knotica.evals`` itself; ``health`` reaches the
attention view through its own seam, which loads that package's data modules exactly as the
overview does. This test checks the direct imports; what loads is pinned by the health
checks' tests and by the scenario of the lean installation.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import knotica.core.session

PACKAGE_DIR = Path(knotica.core.session.__file__).resolve().parent

#: The package's eleven files, built once so the count a design document publishes stays true.
MODULES = (
    "__init__",
    "work_item",
    "layer_answers",
    "checkout",
    "flight",
    "health",
    "recommend",
    "bearings",
    "bearings_parts",
    "claim",
    "end",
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


@pytest.mark.parametrize("module", MODULES)
def test_a_session_module_imports_no_adapter_and_no_billed_client(module: str) -> None:
    source = (PACKAGE_DIR / f"{module}.py").read_text(encoding="utf-8")

    assert _forbidden_among(_imported_modules(source)) == []


def test_the_package_holds_exactly_the_eleven_files_the_design_counts() -> None:
    on_disk = sorted(path.stem for path in PACKAGE_DIR.glob("*.py"))

    assert on_disk == sorted(MODULES)


def test_the_package_init_re_exports_nothing() -> None:
    tree = ast.parse((PACKAGE_DIR / "__init__.py").read_text(encoding="utf-8"))

    statements = [node for node in tree.body if not _is_docstring(node)]

    assert statements == []


def _is_docstring(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


@pytest.mark.parametrize(
    "line",
    [
        "from knotica.mcp_server import tool_params",
        "import knotica.cli.session_layer",
        "from knotica import evals",
        "from knotica.programs.query import Query",
        "import anthropic",
        "from dspy import Module",
        "import litellm",
    ],
)
def test_the_scan_catches_each_forbidden_import_it_names(line: str) -> None:
    assert _forbidden_among(_imported_modules(line)) != []


def test_the_scan_lets_the_package_import_its_own_core_siblings() -> None:
    imported = _imported_modules("from knotica.core.vcs import VaultVcs\nimport json\n")

    assert _forbidden_among(imported) == []
