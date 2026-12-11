"""Acceptance: process and OS coupling cannot spread, and the server's import stays lean.

The ratchet counts a module's own uses of child processes, file locks, the home
directory, the temp directory and the runtime lock directory, and holds them to frozen
sets that may only shrink. Its detection is exercised on sample packages written for the
purpose, one form of use (or of non-use) at a time.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.portability import (
    CHILD_PROCESS,
    COUPLINGS,
    FILE_LOCK,
    HEAVY_PACKAGES,
    HOME_DIRECTORY,
    RUNTIME_LOCK_DIRECTORY,
    TEMP_DIRECTORY,
    committed_frozen_sets,
    find_uses,
    knotica_ratchet_failures,
    ratchet_failures,
    top_level_packages_loaded_by_importing_the_server,
    write_package,
)

OS = "import os\n\n"

FORMS_OF_USE = [
    # Child processes: a way to start a program, called or passed on.
    (
        "subprocess-run",
        "import subprocess\n\nsubprocess.run(['git'], check=True)\n",
        CHILD_PROCESS,
        3,
    ),
    (
        "subprocess-check-output",
        "import subprocess\n\nsubprocess.check_output(['git'])\n",
        CHILD_PROCESS,
        3,
    ),
    ("popen-passed-on", "import subprocess\n\nLAUNCH = subprocess.Popen\n", CHILD_PROCESS, 3),
    ("run-imported-by-name", "from subprocess import run\n", CHILD_PROCESS, 1),
    ("multiprocessing", "import multiprocessing\n", CHILD_PROCESS, 1),
    ("os-system", OS + "os.system('ls')\n", CHILD_PROCESS, 3),
    ("os-popen", OS + "os.popen('ls')\n", CHILD_PROCESS, 3),
    ("os-fork", OS + "os.fork()\n", CHILD_PROCESS, 3),
    ("os-posix-spawn", OS + "os.posix_spawn('/bin/true', ['true'], {})\n", CHILD_PROCESS, 3),
    ("os-exec-family", OS + "os.execvp('git', ['git'])\n", CHILD_PROCESS, 3),
    ("os-spawn-family", OS + "os.spawnlp(os.P_WAIT, 'git', 'git')\n", CHILD_PROCESS, 3),
    (
        "asyncio-exec",
        "import asyncio\n\n\nasync def go() -> None:\n    await asyncio.create_subprocess_exec('git')\n",
        CHILD_PROCESS,
        5,
    ),
    (
        "asyncio-shell",
        "import asyncio\n\n\nasync def go() -> None:\n    await asyncio.create_subprocess_shell('ls')\n",
        CHILD_PROCESS,
        5,
    ),
    (
        "asyncio-event-loop",
        "import asyncio\n\n\nasync def go() -> None:\n"
        "    loop = asyncio.get_running_loop()\n"
        "    await loop.subprocess_exec(asyncio.SubprocessProtocol, 'git')\n",
        CHILD_PROCESS,
        6,
    ),
    ("process-pool", "from concurrent.futures import ProcessPoolExecutor\n", CHILD_PROCESS, 1),
    ("pty-spawn", "import pty\n\npty.spawn(['sh'])\n", CHILD_PROCESS, 3),
    # File locks.
    ("import-fcntl", "import fcntl\n", FILE_LOCK, 1),
    ("from-fcntl", "from fcntl import flock\n", FILE_LOCK, 1),
    ("import-msvcrt", "import msvcrt\n", FILE_LOCK, 1),
    ("os-lockf", OS + "os.lockf(3, os.F_LOCK, 0)\n", FILE_LOCK, 3),
    # The home directory, resolved in any way.
    ("path-home", "from pathlib import Path\n\nROOT = Path.home()\n", HOME_DIRECTORY, 3),
    ("expanduser", OS + "ROOT = os.path.expanduser('~')\n", HOME_DIRECTORY, 3),
    (
        "path-expanduser",
        "from pathlib import Path\n\nROOT = Path('~').expanduser()\n",
        HOME_DIRECTORY,
        3,
    ),
    ("tilde-path-text", "CONFIG = '~/.config/knotica/config.toml'\n", HOME_DIRECTORY, 1),
    ("environ-home", OS + "ROOT = os.environ['HOME']\n", HOME_DIRECTORY, 3),
    ("getenv-home", OS + "ROOT = os.getenv('HOME')\n", HOME_DIRECTORY, 3),
    (
        "home-named-for-expansion",
        OS + "ROOT = os.path.expandvars('$HOME/data')\n",
        HOME_DIRECTORY,
        3,
    ),
    (
        "user-database",
        "import os\nimport pwd\n\nROOT = pwd.getpwuid(os.getuid()).pw_dir\n",
        HOME_DIRECTORY,
        4,
    ),
    # The operating system's temp directory.
    ("mkdtemp-no-dir", "import tempfile\n\nSCRATCH = tempfile.mkdtemp()\n", TEMP_DIRECTORY, 3),
    (
        "named-temp-file",
        "import tempfile\n\nHANDLE = tempfile.NamedTemporaryFile()\n",
        TEMP_DIRECTORY,
        3,
    ),
    ("gettempdir", "import tempfile\n\nROOT = tempfile.gettempdir()\n", TEMP_DIRECTORY, 3),
    ("tmp-path-text", "SCRATCH = '/tmp/knotica-scratch'\n", TEMP_DIRECTORY, 1),
    ("environ-tmpdir", OS + "ROOT = os.environ.get('TMPDIR')\n", TEMP_DIRECTORY, 3),
    # The runtime lock directory.
    ("locks-text", "LOCKS = '.knotica/locks/'\n", RUNTIME_LOCK_DIRECTORY, 1),
    ("locks-file-text", "LOCK = '.knotica/locks/loop.lock'\n", RUNTIME_LOCK_DIRECTORY, 1),
    ("locks-text-without-slash", "LOCKS = '.knotica/locks'\n", RUNTIME_LOCK_DIRECTORY, 1),
]

FORMS_THAT_ARE_NOT_A_USE = [
    (
        "subprocess-exception-type-only",
        "import subprocess\n\ntry:\n    pass\nexcept subprocess.CalledProcessError:\n    pass\n",
    ),
    (
        "subprocess-for-type-checking-only",
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import subprocess\n",
    ),
    (
        "module-docstring",
        '"""Runs subprocess.run and os.system on ~/data under /tmp/x.\n\n'
        'Locks .knotica/locks/ with fcntl, reads HOME and TMPDIR, calls Path.home().\n"""\n',
    ),
    (
        "function-docstring",
        'def describe() -> None:\n    """Calls tempfile.mkdtemp(), os.fork() and expanduser(\'~\')."""\n',
    ),
    (
        "tempfile-in-a-directory-of-its-own",
        "import tempfile\nfrom pathlib import Path\n\n"
        "SCRATCH = tempfile.mkdtemp(dir=Path('vault') / 'scratch')\n",
    ),
    ("asyncio-without-a-process", "import asyncio\n\nasyncio.run(asyncio.sleep(0))\n"),
    ("os-path-only", OS + "NAME = os.path.join('a', 'b')\n"),
    (
        "thread-pool",
        "from concurrent.futures import ThreadPoolExecutor\n\nPOOL = ThreadPoolExecutor\n",
    ),
    ("tilde-not-leading", "PATTERN = 'a~/b'\n"),
    ("tmp-not-leading", "OUTPUT = 'build/tmp/output'\n"),
    ("another-knotica-directory", "STATE = '.knotica/prompts/'\n"),
    ("another-environment-variable", OS + "VALUE = os.environ.get('KNOTICA_CONFIG')\n"),
    ("reached-through-another-module", "from pkg.helpers import run_git\n\nrun_git()\n"),
]

FROZEN_SET_SIZES_AT_THE_BASE = {
    CHILD_PROCESS: 5,
    FILE_LOCK: 1,
    HOME_DIRECTORY: 9,
    TEMP_DIRECTORY: 3,
    RUNTIME_LOCK_DIRECTORY: 5,
}


# ---------------------------------------------------------------------------
# What counts as a use
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "coupling", "line"),
    [
        pytest.param(source, coupling, line, id=name)
        for name, source, coupling, line in FORMS_OF_USE
    ],
)
def test_each_form_of_use_is_found_in_its_module_with_its_coupling_and_line(
    source: str, coupling: str, line: int, tmp_path: Path
) -> None:
    package = write_package(tmp_path, "pkg", {"mod.py": source})

    uses = find_uses(package)

    assert {(use.module, use.coupling) for use in uses} == {("pkg.mod", coupling)}, uses
    assert line in {use.line for use in uses}, uses


@pytest.mark.parametrize(
    "source", [pytest.param(source, id=name) for name, source in FORMS_THAT_ARE_NOT_A_USE]
)
def test_a_form_the_rule_says_is_not_a_use_is_not_found(source: str, tmp_path: Path) -> None:
    package = write_package(tmp_path, "pkg", {"mod.py": source, "helpers.py": ""})

    assert find_uses(package) == []


def test_a_use_in_a_package_initializer_counts_for_the_package(tmp_path: Path) -> None:
    package = write_package(tmp_path, "pkg", {"sub/__init__.py": "import fcntl\n"})

    uses = find_uses(package)

    assert [(use.module, use.coupling, use.line) for use in uses] == [("pkg.sub", FILE_LOCK, 1)]


# ---------------------------------------------------------------------------
# The ratchet
# ---------------------------------------------------------------------------


def test_a_new_use_outside_the_frozen_set_fails_naming_the_module_coupling_and_line(
    tmp_path: Path,
) -> None:
    package = write_package(tmp_path, "pkg", {"mod.py": OS + "os.lockf(3, os.F_LOCK, 0)\n"})

    failures = ratchet_failures(package, {FILE_LOCK: frozenset()})

    assert [(f.module, f.coupling, f.line) for f in failures] == [("pkg.mod", FILE_LOCK, 3)]
    assert "pkg.mod" in failures[0].message and "3" in failures[0].message, failures


def test_a_use_inside_the_frozen_set_passes(tmp_path: Path) -> None:
    package = write_package(tmp_path, "pkg", {"mod.py": "import fcntl\n"})

    assert ratchet_failures(package, {FILE_LOCK: frozenset({"pkg.mod"})}) == []


@pytest.mark.parametrize(
    ("modules", "stale"),
    [
        pytest.param({"mod.py": "VALUE = 1\n"}, "pkg.mod", id="module-no-longer-uses-it"),
        pytest.param({}, "pkg.gone", id="module-no-longer-exists"),
    ],
)
def test_a_stale_entry_in_a_frozen_set_fails_naming_it(
    modules: dict[str, str], stale: str, tmp_path: Path
) -> None:
    package = write_package(tmp_path, "pkg", modules)

    failures = ratchet_failures(package, {FILE_LOCK: frozenset({stale})})

    assert [(f.module, f.coupling) for f in failures] == [(stale, FILE_LOCK)]
    assert stale in failures[0].message, failures


def test_knotica_holds_to_its_frozen_sets() -> None:
    assert knotica_ratchet_failures() == []


@pytest.mark.parametrize("coupling", COUPLINGS)
def test_no_frozen_set_is_larger_than_the_modules_using_its_coupling_at_the_base(
    coupling: str,
) -> None:
    frozen = committed_frozen_sets()

    assert coupling in frozen, sorted(frozen)
    assert len(frozen[coupling]) <= FROZEN_SET_SIZES_AT_THE_BASE[coupling], sorted(frozen[coupling])


# ---------------------------------------------------------------------------
# The server's import path
# ---------------------------------------------------------------------------


def test_importing_the_server_loads_no_package_of_the_evals_extra(isolated_home: Path) -> None:
    loaded = top_level_packages_loaded_by_importing_the_server()

    assert loaded & set(HEAVY_PACKAGES) == set(), sorted(loaded & set(HEAVY_PACKAGES))
