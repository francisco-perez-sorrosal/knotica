"""No raw write under a canary folder but the two of ``evals.canary.staging``.

A canary's two local files are written and removed outside the vault's single writer, so the
build lists those two functions by name and fails on any other raw write that names a canary
folder, in any package of the source. The scan reads each raw write's own function for a name or
a path of the canary's folder; it cannot follow a path handed in as an argument, which is why it
is a rule about what a function names and the boundary scan beside it stays the first guard.
"""

import ast
import re
import textwrap
from pathlib import Path

import pytest

from test_architecture_boundaries import (
    RAW_WRITE_FUNCTION_ALLOWLIST,
    SRC_ROOT,
    _parse,
    _raw_write_calls,
)

THE_TWO_WRITES = frozenset(
    {
        "evals/canary/staging.py::write_files",
        "evals/canary/staging.py::remove_files",
    }
)
#: What names a canary folder: the layout's helpers and constants (the two record folders among
#: them), or a path spelled out.
CANARY_NAMES = frozenset(
    {
        "CANARY_DIR",
        "CANARY_FILENAME",
        "STAGING_FILENAME",
        "SHEET_FILENAME",
        "STATE_FILENAME",
        "READINGS_FOLDER",
        "MEASUREMENTS_FOLDER",
        "canary_folder",
        "canary_set_path",
        "canary_manifest_path",
        "canary_state_path",
        "staging_path",
        "sheet_path",
    }
)
CANARY_PATH_TEXT = re.compile(r"\.knotica/canary|canary\.(?:jsonl|staging\.jsonl|review\.md)")
MODULE_SCOPE = "<module>"


def raw_writes_under_a_canary_folder(root: Path) -> set[str]:
    """``<module>::<function>`` of each raw write whose function names a canary folder."""
    found: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        tree = _parse(path)
        label = path.relative_to(root).as_posix()
        for _description, line in _raw_write_calls(tree):
            scope = _innermost_function(tree, line)
            if _names_a_canary_folder(scope or tree):
                found.add(f"{label}::{scope.name if scope else MODULE_SCOPE}")
    return found


def _innermost_function(
    tree: ast.Module, line: int
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    best: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if node.lineno <= line <= (node.end_lineno or node.lineno):
            if best is None or node.lineno > best.lineno:
                best = node
    return best


def _names_a_canary_folder(scope: ast.AST) -> bool:
    docstring = _docstring_of(scope)
    for node in ast.walk(scope):
        if isinstance(node, ast.Name) and node.id in CANARY_NAMES:
            return True
        if isinstance(node, ast.Attribute) and node.attr in CANARY_NAMES:
            return True
        if isinstance(node, ast.alias) and node.name in CANARY_NAMES:
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node is not docstring and CANARY_PATH_TEXT.search(node.value):
                return True
    return False


def _docstring_of(scope: ast.AST) -> ast.Constant | None:
    body = getattr(scope, "body", [])
    first = body[0] if body else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        return first.value
    return None


def test_the_two_raw_writes_of_the_canary_are_the_only_raw_writes_under_a_canary_folder() -> None:
    assert raw_writes_under_a_canary_folder(SRC_ROOT) == THE_TWO_WRITES


def test_the_build_lists_both_of_them_by_name_as_allowed_raw_writes() -> None:
    assert THE_TWO_WRITES <= RAW_WRITE_FUNCTION_ALLOWLIST


PROBES = {
    "a write through the layout's helper": """
        from pathlib import Path
        from knotica.evals.canary.seal import staging_path

        def leak(root: Path, topic: str) -> None:
            (root / staging_path(topic)).write_text("x")
    """,
    "a write to a path spelled out": """
        def leak(root):
            with open(f"{root}/memory/.knotica/canary/canary.jsonl", "w") as handle:
                handle.write("x")
    """,
    "a removal through the folder's constant": """
        import os
        from knotica.core.vault_layout import CANARY_DIR

        def leak(folder):
            os.remove(folder / CANARY_DIR / "state.json")
    """,
    "a write into the readings' folder by its constant": """
        from pathlib import Path
        from knotica.core.records.canary import READINGS_FOLDER

        def leak(root: Path, topic: str) -> None:
            (root / topic / READINGS_FOLDER / "r.json").write_text("x")
    """,
    "a removal in the measurements' folder by its constant through the module": """
        import os
        from knotica.core.records import canary_measurement

        def leak(root, topic):
            os.remove(root / topic / canary_measurement.MEASUREMENTS_FOLDER / "m.json")
    """,
    "a write at module scope": """
        from knotica.evals.canary.seal import sheet_path
        from pathlib import Path

        Path(sheet_path("t")).write_text("x")
    """,
}


@pytest.mark.parametrize("source", PROBES.values(), ids=PROBES.keys())
def test_the_scan_fails_on_a_probe_module_that_writes_under_a_canary_folder(
    tmp_path: Path, source: str
) -> None:
    probe = tmp_path / "evals" / "canary" / "probe.py"
    probe.parent.mkdir(parents=True)
    probe.write_text(textwrap.dedent(source), encoding="utf-8")

    found = raw_writes_under_a_canary_folder(tmp_path)

    assert [name for name in found if name.startswith("evals/canary/probe.py::")], found


def test_the_scan_passes_a_raw_write_that_names_no_canary_folder(tmp_path: Path) -> None:
    (tmp_path / "elsewhere.py").write_text(
        textwrap.dedent(
            '''
            from pathlib import Path

            def keep(folder: Path) -> None:
                """Never mentions the canary's files, which this docstring names."""
                (folder / "notes.txt").write_text("x")
            '''
        ),
        encoding="utf-8",
    )

    assert raw_writes_under_a_canary_folder(tmp_path) == set()
