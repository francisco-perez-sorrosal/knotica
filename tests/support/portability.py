"""Find where a package depends on process and operating-system facilities.

A coupling is a facility some platforms lack (a child process, a file lock, a home
directory, a temp directory, the runtime lock directory). ``find_uses`` reads every
Python file of a package, ``__init__`` included, and reports each module's *own* uses of
each coupling, so a check can hold them to a frozen set.

Blind spots, stated so nobody mistakes the scan for more than it is, each by name:

- a use reached through another knotica module is a use of that module, not of this one;
- a name built at run time (``getattr(os, "sys" + "tem")``, ``Path(".knotica") / "locks"``,
  an environment variable named by a variable) is invisible;
- a program started through a library the scan does not list (``webbrowser.open``, a
  third-party package that spawns one) is invisible, however plainly it starts a process;
- ``from x import *`` binds names the scan does not follow, and a local name that shadows
  an import is read as the import.

A thread pool (``ThreadPoolExecutor``) starts no process and is not a use.

A directory named in text counts wherever the text sits, a message included: the scan
reads string literals, not what the program does with them.

A module is named by its dotted path inside the scanned package, the package's own
directory name first: a scan of ``<root>/pkg`` names ``pkg/sub/mod.py`` as
``pkg.sub.mod`` and ``pkg/sub/__init__.py`` as ``pkg.sub``.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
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
        "concurrent.futures.ProcessPoolExecutor",
        "concurrent.futures.process.ProcessPoolExecutor",
        "pty.spawn",
        "pty.fork",
    }
)
# The event loop's own methods; the loop is a local value, so no import names them.
_EVENT_LOOP_STARTS_A_CHILD = frozenset({"subprocess_exec", "subprocess_shell"})
_OS_EXEC_OR_SPAWN = re.compile(r"os\.(exec|spawn)[lv]p?e?")

# Importing any of these is the use: every later reference needs the import.
_LIBRARIES_THAT_ARE_THE_COUPLING = {
    CHILD_PROCESS: frozenset({"multiprocessing"}),
    FILE_LOCK: frozenset({"fcntl", "msvcrt"}),
}
_OS_LOCKF = "os.lockf"

HOME_TEXT_PREFIX = "~/"
HOME_VARIABLE = "HOME"
EXPANDUSER = "expanduser"
_HOME_LOOKUPS = frozenset({"pathlib.Path.home", "pwd.getpwuid", "pwd.getpwnam"})
_EXPANDVARS = "os.path.expandvars"
_HOME_NAMED_FOR_EXPANSION = re.compile(r"\$(?:HOME\b|\{HOME\})")

TEMP_TEXT_PREFIX = "/tmp/"
TEMP_VARIABLE = "TMPDIR"
_TEMPFILE_PREFIX = "tempfile."
# Where each ``tempfile`` function takes its ``dir`` as a positional argument; None means
# the function has no such parameter, so every call asks for the system's own location.
_TEMPFILE_DIRECTORY_POSITION = {
    "mkdtemp": 2,
    "mkstemp": 2,
    "mktemp": 2,
    "TemporaryDirectory": 2,
    "NamedTemporaryFile": 6,
    "TemporaryFile": 6,
    "SpooledTemporaryFile": 7,
    "gettempdir": None,
    "gettempdirb": None,
}

_RUNTIME_LOCK_DIRECTORY_TEXT = re.compile(r"\.knotica/locks(?:/|$)")

_ENVIRONMENT_READS = frozenset({"os.environ.get", "os.getenv"})
_ENVIRONMENT = "os.environ"

# The modules that used each coupling when the ratchet was set. A set only shrinks: a module
# that stops using its coupling must leave it in the same change (a stale entry fails), and
# a module outside it that starts using one fails. Growing a set is a reviewed edit of this
# literal, never a side effect of anything else.
FROZEN_SETS: Mapping[str, frozenset[str]] = {
    CHILD_PROCESS: frozenset(
        {
            "knotica.cli.init",
            "knotica.core.vault_scaffold",
            "knotica.core.vcs",
            "knotica.search.ripgrep",
            "knotica.service.manager",
        }
    ),
    FILE_LOCK: frozenset({"knotica.core.lock"}),
    HOME_DIRECTORY: frozenset(
        {
            "knotica.cli.gapfill",
            "knotica.cli.init",
            "knotica.cli.loop",
            "knotica.core.config",
            "knotica.discovery.config",
            "knotica.mcp_server.dispatch_telemetry",
            "knotica.mcp_server.tools_dispatch_vault",
            "knotica.service.__main__",
            "knotica.service.manager",
        }
    ),
    TEMP_DIRECTORY: frozenset(
        {
            "knotica.cli.loop",
            "knotica.core.compile_run",
            "knotica.evals.harness.scratch",
        }
    ),
    RUNTIME_LOCK_DIRECTORY: frozenset(
        {
            "knotica.core.lock",
            "knotica.core.loop_attempt",
            "knotica.core.loop_heartbeat",
            "knotica.core.loop_progress",
            "knotica.mcp_server.confirm_nonce",
        }
    ),
}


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


def ratchet_failures(package: Path, frozen: Mapping[str, frozenset[str]]) -> list[RatchetFailure]:
    """Hold the package's uses to ``frozen``; a coupling missing from it has an empty set."""
    uses = find_uses(package)
    failures: list[RatchetFailure] = []
    for coupling in COUPLINGS:
        allowed = frozen.get(coupling, frozenset())
        own = [use for use in uses if use.coupling == coupling]
        failures.extend(_new_use(use) for use in own if use.module not in allowed)
        using = {use.module for use in own}
        failures.extend(_stale_entry(module, coupling) for module in sorted(allowed - using))
    return failures


def _new_use(use: Use) -> RatchetFailure:
    message = f"{use.module} uses the {use.coupling} at line {use.line}, outside its frozen set"
    return RatchetFailure(use.module, use.coupling, use.line, message)


def _stale_entry(module: str, coupling: str) -> RatchetFailure:
    message = f"{module} is in the frozen set for the {coupling} but no longer uses it or exists"
    return RatchetFailure(module, coupling, None, message)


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
    if any(_starts_a_child(name) for name in reached) or _is_event_loop_start(node):
        found.add(CHILD_PROCESS)
    if _OS_LOCKF in reached:
        found.add(FILE_LOCK)
    if _uses_home(node, aliases):
        found.add(HOME_DIRECTORY)
    if _uses_temp(node, aliases):
        found.add(TEMP_DIRECTORY)
    if _names_runtime_lock_directory(node):
        found.add(RUNTIME_LOCK_DIRECTORY)
    return found


def _starts_a_child(dotted: str) -> bool:
    return dotted in _STARTS_A_CHILD or _OS_EXEC_OR_SPAWN.fullmatch(dotted) is not None


def _is_event_loop_start(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr in _EVENT_LOOP_STARTS_A_CHILD


def _uses_home(node: ast.AST, aliases: dict[str, str]) -> bool:
    text = _text_of(node)
    if text is not None:
        return text.startswith(HOME_TEXT_PREFIX) or _names_home_for_expansion(text, at_start=True)
    if isinstance(node, ast.Attribute) and node.attr == EXPANDUSER:
        return True
    imported = _imported_names(node)
    if any(name.rsplit(".", 1)[-1] == EXPANDUSER or name in _HOME_LOOKUPS for name in imported):
        return True
    return (
        _dotted_name(node, aliases) in _HOME_LOOKUPS
        or _reads_variable(node, aliases, HOME_VARIABLE)
        or _expands_text_naming_home(node, aliases)
    )


def _names_home_for_expansion(text: str, *, at_start: bool) -> bool:
    """``$HOME`` or ``${HOME}``: at the start of text standing as a path, or anywhere in it."""
    match = _HOME_NAMED_FOR_EXPANSION.match if at_start else _HOME_NAMED_FOR_EXPANSION.search
    return match(text) is not None


def _expands_text_naming_home(node: ast.AST, aliases: dict[str, str]) -> bool:
    """``os.path.expandvars`` handed text that names ``HOME`` wherever it sits in it."""
    if not isinstance(node, ast.Call) or _dotted_name(node.func, aliases) != _EXPANDVARS:
        return False
    texts = (_text_of(part) for argument in node.args[:1] for part in ast.walk(argument))
    return any(
        text is not None and _names_home_for_expansion(text, at_start=False) for text in texts
    )


def _uses_temp(node: ast.AST, aliases: dict[str, str]) -> bool:
    text = _text_of(node)
    if text is not None:
        return text.startswith(TEMP_TEXT_PREFIX)
    if _reads_variable(node, aliases, TEMP_VARIABLE):
        return True
    return isinstance(node, ast.Call) and _asks_for_default_temp(node, aliases)


def _names_runtime_lock_directory(node: ast.AST) -> bool:
    text = _text_of(node)
    return text is not None and _RUNTIME_LOCK_DIRECTORY_TEXT.search(text) is not None


def _text_of(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _reads_variable(node: ast.AST, aliases: dict[str, str], variable: str) -> bool:
    """``os.environ[v]``, ``os.environ.get(v)`` or ``os.getenv(v)`` for the variable ``v``."""
    if isinstance(node, ast.Subscript):
        return (
            _dotted_name(node.value, aliases) == _ENVIRONMENT and _text_of(node.slice) == variable
        )
    if isinstance(node, ast.Call) and node.args:
        return _dotted_name(node.func, aliases) in _ENVIRONMENT_READS and (
            _text_of(node.args[0]) == variable
        )
    return False


def _asks_for_default_temp(call: ast.Call, aliases: dict[str, str]) -> bool:
    """A ``tempfile`` call that names no directory of its own (``dir=None`` names none)."""
    dotted = _dotted_name(call.func, aliases)
    if dotted is None or not dotted.startswith(_TEMPFILE_PREFIX):
        return False
    function = dotted.removeprefix(_TEMPFILE_PREFIX)
    if function not in _TEMPFILE_DIRECTORY_POSITION:
        return False
    position = _TEMPFILE_DIRECTORY_POSITION[function]
    directory = next((keyword.value for keyword in call.keywords if keyword.arg == "dir"), None)
    if directory is None and position is not None and len(call.args) > position:
        directory = call.args[position]
    return directory is None or (isinstance(directory, ast.Constant) and directory.value is None)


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
    dotted = _dotted_name(node, aliases) if isinstance(node, ast.Attribute) else None
    return [dotted] if dotted else []


def _dotted_name(node: ast.AST, aliases: dict[str, str]) -> str | None:
    """A name or attribute chain spelled out through the import that binds its first name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or node.id not in aliases:
        return None
    return ".".join([aliases[node.id], *reversed(parts)])
