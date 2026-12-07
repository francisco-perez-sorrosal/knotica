"""Find where a package depends on process and operating-system facilities.

A coupling is a facility some platforms lack (a child process, a file lock, a home
directory, a temp directory, the runtime lock directory). ``find_uses`` reads every
Python file of a package, ``__init__`` included, and reports each module's *own* uses of
each coupling, so a check can hold them to a frozen set.

Blind spots, stated so nobody mistakes the scan for more than it is: a use reached
through another module of the package is a use of that module, not of this one; a name
built at run time (``getattr(os, "sys" + "tem")``) is invisible; ``from x import *``
binds names the scan does not follow; a local name that shadows an import is read as
the import.

A module is named by its dotted path inside the scanned package, the package's own
directory name first: a scan of ``<root>/pkg`` names ``pkg/sub/mod.py`` as
``pkg.sub.mod`` and ``pkg/sub/__init__.py`` as ``pkg.sub``.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

CHILD_PROCESS = "child process"
FILE_LOCK = "file lock"
HOME_DIRECTORY = "home directory"
TEMP_DIRECTORY = "temp directory"
RUNTIME_LOCK_DIRECTORY = "runtime lock directory"
COUPLINGS = (CHILD_PROCESS, FILE_LOCK, HOME_DIRECTORY, TEMP_DIRECTORY, RUNTIME_LOCK_DIRECTORY)

PACKAGE_INITIALIZER = "__init__"
TYPE_CHECKING_FLAG = "TYPE_CHECKING"

# Naming one of these is a use whether it is called or only passed on. The exception
# types, constants and result types of ``subprocess`` are deliberately absent.
_STARTS_A_CHILD = frozenset(
    {
        "subprocess.run",
        "subprocess.call",
        "subprocess.check_call",
        "subprocess.check_output",
        "subprocess.Popen",
        "subprocess.getoutput",
        "subprocess.getstatusoutput",
        "os.system",
        "os.popen",
        "os.fork",
        "os.forkpty",
        "os.posix_spawn",
        "os.posix_spawnp",
        "asyncio.create_subprocess_exec",
        "asyncio.create_subprocess_shell",
    }
)
_OS_EXEC_OR_SPAWN = re.compile(r"os\.(exec|spawn)[lv]p?e?")

# Importing any of these is the use: every later reference needs the import.
_LIBRARIES_THAT_ARE_THE_COUPLING = {
    CHILD_PROCESS: frozenset({"multiprocessing"}),
    FILE_LOCK: frozenset({"fcntl", "msvcrt"}),
}
_OS_LOCKF = "os.lockf"


@dataclass(frozen=True)
class Use:
    module: str
    coupling: str
    line: int


@dataclass(frozen=True)
class RatchetFailure:
    """One reason the ratchet fails: a new use outside a set, or a stale entry in one."""

    module: str
    coupling: str
    line: int | None
    message: str


def find_uses(package: Path) -> list[Use]:
    """Every use of a coupling in the package's own source, docstrings excluded."""
    uses: list[Use] = []
    for path in sorted(package.rglob("*.py")):
        module = _module_name(package, path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        uses.extend(Use(module, coupling, line) for coupling, line in _uses_in(tree))
    return uses


def _module_name(package: Path, path: Path) -> str:
    parts = list(path.relative_to(package.parent).with_suffix("").parts)
    if parts[-1] == PACKAGE_INITIALIZER:
        parts.pop()
    return ".".join(parts)


def _uses_in(tree: ast.Module) -> list[tuple[str, int]]:
    """The (coupling, line) pairs of one module, in line order, each pair once."""
    nodes = list(_own_nodes(tree))
    aliases = _import_aliases(nodes)
    found = {
        (coupling, node.lineno)
        for node in nodes
        for coupling in _couplings_of(node, aliases)
        if hasattr(node, "lineno")
    }
    return sorted(found, key=lambda use: (use[1], use[0]))


def _couplings_of(node: ast.AST, aliases: dict[str, str]) -> set[str]:
    imported = _imported_names(node)
    reached = [*imported, *_attribute_names(node, aliases)]
    found = {
        coupling
        for coupling, libraries in _LIBRARIES_THAT_ARE_THE_COUPLING.items()
        if any(_top(name) in libraries for name in imported)
    }
    if any(_starts_a_child(name) for name in reached):
        found.add(CHILD_PROCESS)
    if _OS_LOCKF in reached:
        found.add(FILE_LOCK)
    return found


def _starts_a_child(dotted: str) -> bool:
    return dotted in _STARTS_A_CHILD or _OS_EXEC_OR_SPAWN.fullmatch(dotted) is not None


def _top(dotted: str) -> str:
    return dotted.split(".", 1)[0]


# ---------------------------------------------------------------------------
# Reading a module's own code
# ---------------------------------------------------------------------------


def _own_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Every node that runs: docstrings and ``if TYPE_CHECKING`` bodies are not walked."""
    yield node
    skipped = _not_run(node)
    for child in ast.iter_child_nodes(node):
        if child not in skipped:
            yield from _own_nodes(child)


def _not_run(node: ast.AST) -> list[ast.stmt]:
    if isinstance(node, ast.If) and _is_type_checking_flag(node.test):
        return node.body
    if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        return node.body[:1] if node.body and _is_docstring(node.body[0]) else []
    return []


def _is_type_checking_flag(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == TYPE_CHECKING_FLAG
    return isinstance(test, ast.Attribute) and test.attr == TYPE_CHECKING_FLAG


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def _import_aliases(nodes: list[ast.AST]) -> dict[str, str]:
    """Local name -> the dotted name it stands for, from every import that runs."""
    aliases: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for name in node.names:
                # `import a.b` binds only `a`; `import a.b as c` binds `c` to `a.b`.
                if name.asname:
                    aliases[name.asname] = name.name
                else:
                    aliases[_top(name.name)] = _top(name.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for name in node.names:
                aliases[name.asname or name.name] = f"{node.module}.{name.name}"
    return aliases


def _imported_names(node: ast.AST) -> list[str]:
    """The dotted names an import statement brings in; a relative import brings none."""
    if isinstance(node, ast.Import):
        return [name.name for name in node.names]
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
        return [f"{node.module}.{name.name}" for name in node.names]
    return []


def _attribute_names(node: ast.AST, aliases: dict[str, str]) -> list[str]:
    """``alias.attr`` spelled out through the import that binds ``alias``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not parts or not isinstance(node, ast.Name) or node.id not in aliases:
        return []
    return [".".join([aliases[node.id], *reversed(parts)])]
