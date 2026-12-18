"""The per-run ceilings live in core, on the lean path, and the harness config still serves them."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

from knotica.core import run_ceilings
from knotica.evals import config

CEILINGS = ("MAX_TOTAL_TOKENS_PER_RUN", "MAX_USD_PER_RUN")
STDLIB = frozenset(sys.stdlib_module_names)


def test_the_token_ceiling_is_five_million() -> None:
    assert run_ceilings.MAX_TOTAL_TOKENS_PER_RUN == 5_000_000


def test_the_dollar_ceiling_is_ten() -> None:
    assert run_ceilings.MAX_USD_PER_RUN == 10.0


def test_the_harness_config_re_exports_each_ceiling_under_the_same_name() -> None:
    for name in CEILINGS:
        assert getattr(config, name) == getattr(run_ceilings, name)
        assert name in config.__all__


def test_the_harness_config_no_longer_defines_the_ceilings() -> None:
    source = Path(config.__file__).read_text(encoding="utf-8")
    assigned = {
        target.id
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }

    assert assigned.isdisjoint(CEILINGS)


def test_the_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(run_ceilings.__file__).read_text(encoding="utf-8"))
    imported = {
        (node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [node])
    }

    assert imported <= STDLIB | {"__future__"}


def test_importing_the_module_loads_no_evaluation_package() -> None:
    probe = (
        "import sys, knotica.core.run_ceilings;"
        "sys.exit(any(m == 'knotica.evals' or m.startswith('knotica.evals.') for m in sys.modules))"
    )

    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)

    assert result.returncode == 0, "importing run_ceilings loaded an evals package"
