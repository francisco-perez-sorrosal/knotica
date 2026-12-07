"""Reach the portability ratchet and the server's import path from outside.

The ratchet's readers delegate to ``support.portability``, the check that finds a
module's own uses of process and operating-system coupling and holds them to frozen
sets. They import it inside each function, so collecting the acceptance suite stays
clean while that module does not exist yet. The server's import path is a fresh
interpreter that imports the server module and reports which top-level packages it
loaded.

Couplings are named in one fixed spelling, the five constants below. A module is named
by its dotted path inside the scanned package, the package's own name first: a scan of
``<root>/pkg`` names ``pkg/sub/mod.py`` as ``pkg.sub.mod`` and ``pkg/__init__.py`` as
``pkg``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


CHILD_PROCESS = "child process"
FILE_LOCK = "file lock"
HOME_DIRECTORY = "home directory"
TEMP_DIRECTORY = "temp directory"
RUNTIME_LOCK_DIRECTORY = "runtime lock directory"
COUPLINGS = (CHILD_PROCESS, FILE_LOCK, HOME_DIRECTORY, TEMP_DIRECTORY, RUNTIME_LOCK_DIRECTORY)

FrozenSets = dict[str, frozenset[str]]

KNOTICA_PACKAGE = Path(__file__).resolve().parents[3] / "src" / "knotica"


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
    from support import portability

    return [Use(use.module, use.coupling, use.line) for use in portability.find_uses(package)]


def ratchet_failures(package: Path, frozen: FrozenSets) -> list[RatchetFailure]:
    """Hold the package's uses to ``frozen`` (a coupling missing from it has an empty set)."""
    from support import portability

    return [
        RatchetFailure(failure.module, failure.coupling, failure.line, failure.message)
        for failure in portability.ratchet_failures(package, frozen)
    ]


def committed_frozen_sets() -> FrozenSets:
    """The frozen sets the repository holds knotica's own package to."""
    from support import portability

    return dict(portability.FROZEN_SETS)


def knotica_ratchet_failures() -> list[RatchetFailure]:
    """The ratchet's verdict on knotica's own package, as the verification chain runs it."""
    return ratchet_failures(KNOTICA_PACKAGE, committed_frozen_sets())


def write_package(root: Path, name: str, modules: dict[str, str]) -> Path:
    """A package directory ``root/name`` holding ``modules`` (relative path -> source)."""
    package = root / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for relative, source in modules.items():
        path = package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return package


HEAVY_PACKAGES = ("anthropic", "dspy", "litellm")

_IMPORT_PROBE = (
    "import json, sys\n"
    "import knotica.mcp_server.server\n"
    "print(json.dumps(sorted({name.split('.')[0] for name in sys.modules})))\n"
)


def top_level_packages_loaded_by_importing_the_server() -> set[str]:
    """Import the server module in a fresh interpreter; the top-level packages it loaded."""
    completed = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return set(json.loads(completed.stdout.strip().splitlines()[-1]))
