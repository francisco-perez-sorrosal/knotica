"""A topic's loop state, its measurement records and its frozen golden set each have one writer.

The loop state is written only by ``core/loop_state.py`` (``write_loop_state``), a
measurement record only by ``core/operations/record_noise.py`` and the golden set's two
files (``golden.jsonl`` and its ``MANIFEST.json``) only by a person's freeze,
``evals/golden/freeze.py``. This scan of
``src/knotica`` fails the build when a module other than the record's owner both opens a
``VaultTransaction`` and names the record's path (the path helper, the folder constant,
the record's ``record_path`` or a literal path outside a docstring).

Stated limits: a path built under some other name, or reached through another module's
helper, is out of the scan's reach, so it is a structural tripwire, not a proof. And
``VaultTransaction`` itself does not refuse a record written under another operation:
``write_loop_state`` commits under whatever operation its caller names, and
``tests/test_band_adopt_writer.py`` pins that it does so for every operation while keeping
the band.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "knotica"
TRANSACTION_CLASS = "VaultTransaction"
#: Each record's owner, and the names and literal fragments that spell its path. The
#: golden set's fragments carry their folder: ``MANIFEST.json`` alone is also a compiled
#: program's manifest, and an error message may name ``golden.jsonl`` without writing it.
OWNERS = {
    "loop state": (
        "core/loop_state.py",
        frozenset({"loop_state_path", "LOOP_STATE_FILENAME"}),
        ("loop-state.json",),
    ),
    "measurement record": (
        "core/operations/record_noise.py",
        frozenset({"NOISE_RECORDS_FOLDER", "record_path"}),
        (".knotica/noise",),
    ),
    "golden set": (
        "evals/golden/freeze.py",
        frozenset({"golden_dataset_path", "golden_manifest_path"}),
        ("datasets/golden.jsonl", "datasets/MANIFEST.json"),
    ),
}


# --- no module but the owner opens a transaction and names the record's path ------------


def _docstring_nodes(tree: ast.Module) -> set[int]:
    owners = [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef | ast.FunctionDef))]
    return {id(doc) for node in owners if (doc := _docstring(node)) is not None}


def _docstring(node: ast.Module | ast.ClassDef | ast.FunctionDef) -> ast.Constant | None:
    first = node.body[0] if node.body else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        return first.value
    return None


def _opens_a_transaction(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == TRANSACTION_CLASS)
            or (isinstance(node.func, ast.Attribute) and node.func.attr == TRANSACTION_CLASS)
        )
        for node in ast.walk(tree)
    )


def _spelled_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
    return names


def _literals(tree: ast.Module) -> list[str]:
    docstrings = _docstring_nodes(tree)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def records_written_outside_their_owner(module: str, source: str) -> list[str]:
    """Each record ``module`` could write though it is not the record's owner."""
    tree = ast.parse(source)
    if not _opens_a_transaction(tree):
        return []
    names, literals = _spelled_names(tree), _literals(tree)
    return [
        record
        for record, (owner, spellings, fragments) in OWNERS.items()
        if module != owner
        and (
            names & spellings
            or any(fragment in literal for fragment in fragments for literal in literals)
        )
    ]


def scan_tree(root: Path) -> dict[str, list[str]]:
    """Every module under ``root`` that could write a record it does not own."""
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        module = path.relative_to(root).as_posix()
        records = records_written_outside_their_owner(module, path.read_text(encoding="utf-8"))
        if records:
            found[module] = records
    return found


def test_only_each_records_owner_opens_a_transaction_and_names_its_path() -> None:
    assert scan_tree(SRC_ROOT) == {}


ROGUE_STATE = """
from knotica.core.loop_state import loop_state_path
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(loop_state_path("t"), "{}")
"""

ROGUE_RECORD_LITERAL = """
from knotica.core import transaction


def forge(store, root, principal):
    with transaction.VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/noise/r.json", "{}")
"""

ROGUE_GOLDEN_SET = """
from knotica.evals.golden.contract import golden_manifest_path
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write(golden_manifest_path("t"), "{}")
"""

ROGUE_GOLDEN_LITERAL = """
from knotica.core.transaction import VaultTransaction


def forge(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/datasets/golden.jsonl", "")
"""

A_COMPILED_MANIFEST = """
from knotica.core.transaction import VaultTransaction


def write(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/.knotica/compiled/MANIFEST.json", "{}")
"""

DOCUMENTED_ONLY = '''
"""Writes pages; the loop-state.json under .knotica/noise is someone else's."""
from knotica.core.transaction import VaultTransaction


def write(store, root, principal):
    with VaultTransaction(store, root, OP, "t", "x", principal=principal) as txn:
        txn.write("t/page.md", "# page")
'''


@pytest.mark.parametrize(
    ("source", "expected"),
    (
        pytest.param(ROGUE_STATE, ["loop state"], id="the-path-helper"),
        pytest.param(ROGUE_RECORD_LITERAL, ["measurement record"], id="a-literal-path"),
        pytest.param(ROGUE_GOLDEN_SET, ["golden set"], id="the-golden-set-helper"),
        pytest.param(ROGUE_GOLDEN_LITERAL, ["golden set"], id="a-literal-golden-set"),
        pytest.param(A_COMPILED_MANIFEST, [], id="a-compiled-programs-manifest"),
        pytest.param(DOCUMENTED_ONLY, [], id="a-docstring-names-it-only"),
    ),
)
def test_the_scan_reports_a_module_that_could_write_a_record_it_does_not_own(
    source: str, expected: list[str]
) -> None:
    assert records_written_outside_their_owner("core/rogue.py", source) == expected


def test_the_scan_leaves_each_owner_alone() -> None:
    assert records_written_outside_their_owner("core/loop_state.py", ROGUE_STATE) == []
