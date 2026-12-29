"""Static import boundaries of ``core.floors``: a floor computes, and can do nothing else.

A floor receives a change as a value, so the replay and the gate cannot disagree and judging
twice gives one answer. That holds only while no module of the package can tell the time, ask a
model, write, or reach the network, and while only the reader, the replay and the readers
of the stored verdicts and of the switch read git.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

from knotica.core import floors

_PACKAGE = floors.__name__
_MODULES = sorted(Path(floors.__file__).parent.glob("*.py"))

#: The prefix of every module that reads git: ``vcs`` itself and its mixins.
_GIT_READS = "knotica.core.vcs"
_MAY_READ_GIT = frozenset({"read", "replay", "recorded", "switch"})
#: The modules that read what is stored of the floors' work. No module that judges may import one:
#: a verdict follows from the change alone, never from an earlier verdict or from the switch.
_READS_WHAT_IS_STORED = frozenset({"recorded", "switch"})

_STORED = frozenset(f"{_PACKAGE}.{module}" for module in _READS_WHAT_IS_STORED)

_BARRED = {
    "a clock": ("time",),
    "a model client": (
        "anthropic",
        "dspy",
        "litellm",
        "openai",
        "knotica.evals",
        "knotica.programs",
    ),
    "a writer": (
        "os",
        "shutil",
        "subprocess",
        "tempfile",
        "knotica.core.config_write",
        "knotica.core.lock",
        "knotica.core.operations",
        "knotica.core.transaction",
        "knotica.store.LocalFSStore",
        "knotica.store.local",
    ),
    "the network": (
        "http",
        "httpx",
        "requests",
        "socket",
        "urllib.request",
        "knotica.discovery",
    ),
}
#: ``datetime`` may format a commit's date; asking it what time it is now may not be done.
_CLOCK_CALLS = frozenset({"now", "today", "utcnow"})


def _imported(node: ast.AST) -> Iterator[str]:
    """Every dotted name one import statement brings in, relative ones written out."""
    if isinstance(node, ast.Import):
        yield from (alias.name for alias in node.names)
    elif isinstance(node, ast.ImportFrom):
        parts = _PACKAGE.split(".")
        above = parts[: len(parts) - node.level + 1] if node.level else []
        source = ".".join([*above, *([node.module] if node.module else [])])
        yield source
        yield from (f"{source}.{alias.name}" for alias in node.names)


def violations(module: str, source: str) -> list[str]:
    """What ``source``, as the package's module ``module``, reaches for and may not."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        for name in _imported(node):
            if name.startswith(_GIT_READS) and module not in _MAY_READ_GIT:
                found.append(f"git reads: {name}")
            if module not in _READS_WHAT_IS_STORED and name in _STORED:
                found.append(f"what is stored: {name}")
            found += [
                f"{what}: {name}"
                for what, barred in _BARRED.items()
                if any(name == one or name.startswith(f"{one}.") for one in barred)
            ]
        if isinstance(node, ast.Attribute) and node.attr in _CLOCK_CALLS:
            found.append(f"a clock: .{node.attr}")
    return found


def test_the_fitness_check_reads_the_whole_package() -> None:
    assert {"judge", "sizes", "traceability", "passages"} <= {path.stem for path in _MODULES}


@pytest.mark.parametrize("path", _MODULES, ids=lambda path: path.stem)
def test_no_module_of_the_floors_reaches_past_its_boundary(path: Path) -> None:
    assert violations(path.stem, path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "planted",
    [
        "from knotica.core.vcs import VaultVcs",
        "from knotica.core import vcs_trees",
        "from ..vcs import VaultVcs",
        "import time",
        "from datetime import datetime\nasked = datetime.now()",
        "from knotica.evals.llm import AnthropicClient",
        "def check(change):\n    import anthropic",
        "from knotica.core.transaction import VaultTransaction",
        "from knotica.store import LocalFSStore",
        "import subprocess",
        "from urllib.request import urlopen",
        "from knotica.core.floors import recorded",
        "from .recorded import verdict_for_commit",
        "from knotica.core.floors.switch import read_switches",
    ],
)
def test_the_fitness_check_fails_on_a_planted_bad_import(planted: str) -> None:
    assert violations("traceability", planted)


@pytest.mark.parametrize(
    ("module", "allowed"),
    [
        ("read", "from knotica.core.vcs import VaultVcs"),
        ("replay", "from knotica.core.vcs_trees import TreeEntry"),
        ("recorded", "from knotica.core.vcs import VaultVcs"),
        ("switch", "from knotica.core.vcs import VaultVcs"),
        ("structure", "from knotica.store import VaultStore\nfrom knotica.store.tree import x"),
        ("passages", "from urllib.parse import unquote\nfrom datetime import datetime"),
    ],
)
def test_the_fitness_check_lets_through_what_the_boundary_allows(module: str, allowed: str) -> None:
    assert violations(module, allowed) == []
