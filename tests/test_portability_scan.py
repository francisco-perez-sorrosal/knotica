"""The portability scan finds each coupling in a package's own source and holds it to a set.

Each form is written to a sample package in ``tmp_path`` and read back as the module, the
coupling and the line it was found at; each non-form must find nothing. The verdict is
read from the failures the scan reports against a frozen set.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from support.portability import (
    CHILD_PROCESS,
    COUPLINGS,
    FILE_LOCK,
    FROZEN_SETS,
    HOME_DIRECTORY,
    RUNTIME_LOCK_DIRECTORY,
    TEMP_DIRECTORY,
    find_uses,
    ratchet_failures,
)

KNOTICA_PACKAGE = Path(__file__).resolve().parents[1] / "src" / "knotica"
OS = "import os\n\n"
ASYNC = "import asyncio\n\n\nasync def go() -> None:\n    await asyncio."


def scan(root: Path, modules: dict[str, str], name: str = "pkg") -> list[tuple[str, str, int]]:
    package = root / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for relative, source in modules.items():
        path = package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return [(use.module, use.coupling, use.line) for use in find_uses(package)]


CHILD_PROCESS_FORMS = [
    *[
        pytest.param(
            f"import subprocess\n\nsubprocess.{start}(['git'])\n", 3, id=f"subprocess-{start}"
        )
        for start in (
            "run",
            "call",
            "check_call",
            "check_output",
            "Popen",
            "getoutput",
            "getstatusoutput",
        )
    ],
    pytest.param("import subprocess\n\nLAUNCH = subprocess.Popen\n", 3, id="passed-on"),
    pytest.param("import subprocess as sp\n\nsp.run(['git'])\n", 3, id="module-alias"),
    pytest.param("from subprocess import run\n", 1, id="imported-by-name"),
    pytest.param("from subprocess import run as launch\n", 1, id="imported-by-name-aliased"),
    pytest.param("import multiprocessing\n", 1, id="multiprocessing"),
    pytest.param("import multiprocessing.pool\n", 1, id="multiprocessing-submodule"),
    pytest.param("from multiprocessing import Pool\n", 1, id="multiprocessing-by-name"),
    pytest.param("import multiprocessing as mp\n", 1, id="multiprocessing-aliased"),
    *[
        pytest.param(OS + f"os.{start}\n", 3, id=f"os-{start}")
        for start in (
            "system('ls')",
            "popen('ls')",
            "fork()",
            "forkpty()",
            "posix_spawn('/bin/true', ['true'], {})",
            "posix_spawnp('true', ['true'], {})",
            "execv('/bin/true', ['true'])",
            "execvp('git', ['git'])",
            "execlpe('git', 'git', {})",
            "spawnl(os.P_WAIT, '/bin/true', 'true')",
            "spawnvpe(os.P_WAIT, 'git', ['git'], {})",
        )
    ],
    pytest.param("import os as operating\n\noperating.system('ls')\n", 3, id="os-alias"),
    pytest.param("from os import system\n", 1, id="os-by-name"),
    pytest.param("from os import execvp as replace\n", 1, id="os-by-name-aliased"),
    pytest.param(ASYNC + "create_subprocess_exec('git')\n", 5, id="asyncio-exec"),
    pytest.param(ASYNC + "create_subprocess_shell('ls')\n", 5, id="asyncio-shell"),
    pytest.param("from asyncio import create_subprocess_exec\n", 1, id="asyncio-by-name"),
    pytest.param(
        "import asyncio\n\n\nasync def go() -> None:\n"
        "    await asyncio.get_running_loop().subprocess_exec(asyncio.SubprocessProtocol, 'git')\n",
        5,
        id="event-loop-exec",
    ),
    pytest.param(
        "def go(loop) -> None:\n    loop.subprocess_shell(None, 'ls')\n", 2, id="event-loop-shell"
    ),
    pytest.param(
        "from concurrent.futures import ProcessPoolExecutor\n", 1, id="process-pool-by-name"
    ),
    pytest.param(
        "import concurrent.futures\n\nPOOL = concurrent.futures.ProcessPoolExecutor()\n",
        3,
        id="process-pool-through-the-package",
    ),
    pytest.param(
        "from concurrent import futures\n\nPOOL = futures.ProcessPoolExecutor(2)\n",
        3,
        id="process-pool-through-the-subpackage-name",
    ),
    pytest.param("import pty\n\npty.spawn(['sh'])\n", 3, id="pty-spawn"),
    pytest.param("import pty\n\nPID, FD = pty.fork()\n", 3, id="pty-fork"),
    pytest.param("from pty import spawn\n", 1, id="pty-spawn-by-name"),
    pytest.param(
        "def start() -> None:\n    import subprocess\n\n    subprocess.run(['git'])\n",
        4,
        id="inside-a-function",
    ),
    pytest.param(
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    pass\nelse:\n"
        "    import subprocess\n\n    subprocess.run(['git'])\n",
        8,
        id="else-branch-of-the-type-checking-test",
    ),
]

FILE_LOCK_FORMS = [
    pytest.param("import fcntl\n", 1, id="import-fcntl"),
    pytest.param("import fcntl as locks\n", 1, id="import-fcntl-aliased"),
    pytest.param("from fcntl import flock\n", 1, id="from-fcntl"),
    pytest.param("import msvcrt\n", 1, id="import-msvcrt"),
    pytest.param(OS + "os.lockf(3, os.F_LOCK, 0)\n", 3, id="os-lockf"),
    pytest.param("import os as operating\n\noperating.lockf(3, 1, 0)\n", 3, id="os-lockf-aliased"),
    pytest.param("from os import lockf\n", 1, id="os-lockf-by-name"),
]

FORMS_THAT_ARE_NOT_A_USE = [
    pytest.param(
        "import subprocess\n\ntry:\n    pass\nexcept subprocess.CalledProcessError:\n    pass\n",
        id="exception-type-only",
    ),
    pytest.param(
        "from subprocess import CalledProcessError, TimeoutExpired\n", id="exception-types-imported"
    ),
    pytest.param("import subprocess\n\nCAPTURE = subprocess.PIPE\n", id="constant-only"),
    pytest.param("import subprocess\n", id="imported-and-never-started"),
    pytest.param(
        "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import subprocess\n"
        "    from fcntl import flock\n",
        id="imported-for-type-checking-only",
    ),
    pytest.param(
        "import typing\n\nif typing.TYPE_CHECKING:\n    import multiprocessing\n",
        id="imported-for-type-checking-only-through-typing",
    ),
    pytest.param(
        '"""Starts subprocess.run, import fcntl, os.system and os.lockf."""\n',
        id="module-docstring",
    ),
    pytest.param(
        'def start() -> None:\n    """Calls os.fork() and imports multiprocessing."""\n',
        id="function-docstring",
    ),
    pytest.param(
        'class Locker:\n    """Holds a lock with fcntl, never msvcrt."""\n', id="class-docstring"
    ),
    pytest.param(OS + "NAME = os.path.join('a', 'b')\n", id="os-path-only"),
    pytest.param(OS + "FLAG = os.P_WAIT\n", id="os-constant-only"),
    pytest.param(OS + "os.spawnx()\n", id="os-name-outside-the-families"),
    pytest.param(
        "import asyncio\n\nasyncio.run(asyncio.sleep(0))\n", id="asyncio-without-a-process"
    ),
    pytest.param("from . import subprocess\n", id="relative-import-of-the-same-name"),
    pytest.param(
        "from concurrent.futures import ThreadPoolExecutor\n\nPOOL = ThreadPoolExecutor()\n",
        id="thread-pool",
    ),
    pytest.param("import pty\n\nSIZE = pty.STDIN_FILENO\n", id="pty-constant-only"),
    pytest.param("import pwd\n\nERROR = pwd.struct_passwd\n", id="user-database-type-only"),
    pytest.param("PATTERN = 'cost: $HOMEWORK'\n", id="dollar-home-only-as-a-prefix-of-a-word"),
    pytest.param("MESSAGE = 'set $HOME first'\n", id="dollar-home-in-a-message"),
    pytest.param("from .helpers import run_git\n\nrun_git()\n", id="reached-through-a-module"),
    pytest.param("def run() -> None:\n    pass\n\n\nrun()\n", id="a-local-name-not-imported"),
    pytest.param("", id="empty-module"),
    pytest.param(
        '"""Reads ~/data under /tmp/x and .knotica/locks/ with HOME."""\n', id="text-in-a-docstring"
    ),
    pytest.param(
        "import tempfile\n\nSCRATCH = tempfile.mkdtemp(dir='vault')\n",
        id="temp-in-a-keyword-directory",
    ),
    pytest.param(
        "import tempfile\n\nSCRATCH = tempfile.mkdtemp('', '', 'vault')\n",
        id="temp-in-a-positional-directory",
    ),
    pytest.param(
        "import tempfile\n\nHANDLE = tempfile.NamedTemporaryFile('w', -1, None, None, '', '', 'vault')\n",
        id="named-temp-file-in-a-positional-directory",
    ),
    pytest.param("import tempfile\n\nCOUNT = tempfile.TMP_MAX\n", id="tempfile-constant-only"),
    pytest.param(OS + "VALUE = os.environ.get('KNOTICA_CONFIG')\n", id="another-variable"),
    pytest.param(OS + "VALUE = os.environ['HOMEDIR']\n", id="a-variable-that-only-starts-like-it"),
    pytest.param(OS + "VALUE = os.environ.get(NAME)\n", id="a-variable-named-at-run-time"),
    pytest.param("PATTERN = 'a~/b'\n", id="tilde-not-leading"),
    pytest.param("PATTERN = '~'\n", id="tilde-alone"),
    pytest.param("OUTPUT = 'build/tmp/output'\n", id="tmp-not-leading"),
    pytest.param("OUTPUT = '/tmpfile/x'\n", id="tmp-prefix-of-a-longer-name"),
    pytest.param("STATE = '.knotica/prompts/'\n", id="another-knotica-directory"),
    pytest.param("STATE = '.knotica/locksmith/'\n", id="a-directory-that-only-starts-like-it"),
    pytest.param(
        "from pathlib import Path\n\nHERE = Path('x').resolve()\n", id="path-without-home"
    ),
]

HOME_DIRECTORY_FORMS = [
    pytest.param("from pathlib import Path\n\nROOT = Path.home()\n", 3, id="path-home"),
    pytest.param("import pathlib\n\nROOT = pathlib.Path.home()\n", 3, id="pathlib-path-home"),
    pytest.param("from pathlib import Path as P\n\nROOT = P.home()\n", 3, id="path-aliased"),
    pytest.param(OS + "ROOT = os.path.expanduser('~')\n", 3, id="os-path-expanduser"),
    pytest.param(
        "from pathlib import Path\n\nROOT = Path('~').expanduser()\n", 3, id="path-expanduser"
    ),
    pytest.param("from os.path import expanduser\n", 1, id="expanduser-by-name"),
    pytest.param("CONFIG = '~/.config/knotica/config.toml'\n", 1, id="tilde-path-text"),
    pytest.param("CONFIG = f'~/{1}/x'\n", 1, id="tilde-path-in-an-f-string"),
    pytest.param(OS + "ROOT = os.environ['HOME']\n", 3, id="environ-subscript"),
    pytest.param(OS + "ROOT = os.environ.get('HOME', '')\n", 3, id="environ-get"),
    pytest.param(OS + "ROOT = os.getenv('HOME')\n", 3, id="getenv"),
    pytest.param("from os import environ\n\nROOT = environ['HOME']\n", 3, id="environ-by-name"),
    pytest.param("from os import getenv\n\nROOT = getenv('HOME')\n", 3, id="getenv-by-name"),
    pytest.param("import os as operating\n\nROOT = operating.getenv('HOME')\n", 3, id="os-alias"),
    pytest.param("ROOT = '$HOME/data'\n", 1, id="dollar-home-path-text"),
    pytest.param("ROOT = '${HOME}/data'\n", 1, id="braced-home-path-text"),
    pytest.param("ROOT = f'$HOME/{1}'\n", 1, id="dollar-home-path-in-an-f-string"),
    pytest.param(OS + "ROOT = os.path.expandvars('$HOME/data')\n", 3, id="expandvars-dollar-home"),
    pytest.param(OS + "ROOT = os.path.expandvars('${HOME}')\n", 3, id="expandvars-braced-home"),
    pytest.param(
        OS + "ROOT = os.path.expandvars('/srv/$HOME/data')\n", 3, id="expandvars-home-mid-path"
    ),
    pytest.param(
        "from os.path import expandvars\n\nROOT = expandvars('x/${HOME}')\n",
        3,
        id="expandvars-by-name",
    ),
    pytest.param(
        "import os\nimport pwd\n\nROOT = pwd.getpwuid(os.getuid()).pw_dir\n", 4, id="getpwuid"
    ),
    pytest.param("import pwd\n\nROOT = pwd.getpwnam('root').pw_dir\n", 3, id="getpwnam"),
    pytest.param(
        "import pwd as users\n\nROOT = users.getpwnam('x')\n", 3, id="user-database-alias"
    ),
    pytest.param("from pwd import getpwuid\n", 1, id="getpwuid-by-name"),
]

TEMP_DIRECTORY_FORMS = [
    *[
        pytest.param(f"import tempfile\n\nSCRATCH = tempfile.{call}\n", 3, id=f"tempfile-{call}")
        for call in (
            "mkdtemp()",
            "mkstemp()",
            "mktemp()",
            "NamedTemporaryFile()",
            "TemporaryFile()",
            "SpooledTemporaryFile()",
            "TemporaryDirectory()",
            "gettempdir()",
            "gettempdirb()",
            "mkdtemp(prefix='x-')",
            "mkdtemp(dir=None)",
            "mkdtemp('', 'x-', None)",
        )
    ],
    pytest.param("import tempfile as tf\n\nSCRATCH = tf.mkdtemp()\n", 3, id="module-alias"),
    pytest.param("from tempfile import mkdtemp\n\nSCRATCH = mkdtemp()\n", 3, id="by-name"),
    pytest.param("SCRATCH = '/tmp/knotica-scratch'\n", 1, id="tmp-path-text"),
    pytest.param(OS + "ROOT = os.environ.get('TMPDIR')\n", 3, id="tmpdir-get"),
    pytest.param(OS + "ROOT = os.environ['TMPDIR']\n", 3, id="tmpdir-subscript"),
    pytest.param(OS + "ROOT = os.getenv('TMPDIR')\n", 3, id="tmpdir-getenv"),
]

RUNTIME_LOCK_DIRECTORY_FORMS = [
    pytest.param("LOCKS = '.knotica/locks/'\n", 1, id="directory-with-slash"),
    pytest.param("LOCKS = '.knotica/locks'\n", 1, id="directory-without-slash"),
    pytest.param("LOCK = '.knotica/locks/loop.lock'\n", 1, id="file-in-it"),
    pytest.param("LOCK = '/vault/.knotica/locks/loop.lock'\n", 1, id="file-in-it-under-a-root"),
    pytest.param("LOCK = f'.knotica/locks/{1}.lock'\n", 1, id="in-an-f-string"),
]


@pytest.mark.parametrize(("source", "line"), CHILD_PROCESS_FORMS)
def test_each_form_of_starting_a_child_process_is_found_with_its_line(
    source: str, line: int, tmp_path: Path
) -> None:
    assert scan(tmp_path, {"mod.py": source}) == [("pkg.mod", CHILD_PROCESS, line)]


@pytest.mark.parametrize(("source", "line"), FILE_LOCK_FORMS)
def test_each_form_of_taking_a_file_lock_is_found_with_its_line(
    source: str, line: int, tmp_path: Path
) -> None:
    assert scan(tmp_path, {"mod.py": source}) == [("pkg.mod", FILE_LOCK, line)]


@pytest.mark.parametrize("source", FORMS_THAT_ARE_NOT_A_USE)
def test_a_form_that_is_not_a_use_finds_nothing(source: str, tmp_path: Path) -> None:
    assert scan(tmp_path, {"mod.py": source}) == []


def test_a_module_using_both_couplings_reports_each_at_its_own_line(tmp_path: Path) -> None:
    source = "import fcntl\nimport subprocess\n\nsubprocess.run(['git'])\n"

    assert scan(tmp_path, {"mod.py": source}) == [
        ("pkg.mod", FILE_LOCK, 1),
        ("pkg.mod", CHILD_PROCESS, 4),
    ]


def test_two_uses_on_one_line_are_reported_once(tmp_path: Path) -> None:
    source = "import subprocess\n\nsubprocess.run(subprocess.check_output(['git']))\n"

    assert scan(tmp_path, {"mod.py": source}) == [("pkg.mod", CHILD_PROCESS, 3)]


def test_every_use_of_a_module_is_reported_not_only_the_first(tmp_path: Path) -> None:
    source = "import subprocess\n\nsubprocess.run(['a'])\nsubprocess.run(['b'])\n"

    assert scan(tmp_path, {"mod.py": source}) == [
        ("pkg.mod", CHILD_PROCESS, 3),
        ("pkg.mod", CHILD_PROCESS, 4),
    ]


def test_a_use_in_a_package_initializer_is_named_for_the_package(tmp_path: Path) -> None:
    uses = scan(tmp_path, {"sub/__init__.py": "import fcntl\n"})

    assert uses == [("pkg.sub", FILE_LOCK, 1)]


def test_a_use_in_the_top_initializer_is_named_for_the_scanned_package(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("import fcntl\n", encoding="utf-8")

    assert [(use.module, use.line) for use in find_uses(package)] == [("pkg", 1)]


def test_a_use_in_a_nested_module_is_named_by_its_dotted_path(tmp_path: Path) -> None:
    uses = scan(tmp_path, {"sub/deep/mod.py": "import msvcrt\n"})

    assert uses == [("pkg.sub.deep.mod", FILE_LOCK, 1)]


def test_modules_are_named_from_the_scanned_directorys_own_name(tmp_path: Path) -> None:
    uses = scan(tmp_path, {"mod.py": "import fcntl\n"}, name="another")

    assert uses == [("another.mod", FILE_LOCK, 1)]


@pytest.mark.parametrize(("source", "line"), HOME_DIRECTORY_FORMS)
def test_each_form_of_resolving_the_home_directory_is_found_with_its_line(
    source: str, line: int, tmp_path: Path
) -> None:
    assert scan(tmp_path, {"mod.py": source}) == [("pkg.mod", HOME_DIRECTORY, line)]


@pytest.mark.parametrize(("source", "line"), TEMP_DIRECTORY_FORMS)
def test_each_form_of_asking_for_the_temp_directory_is_found_with_its_line(
    source: str, line: int, tmp_path: Path
) -> None:
    assert scan(tmp_path, {"mod.py": source}) == [("pkg.mod", TEMP_DIRECTORY, line)]


@pytest.mark.parametrize(("source", "line"), RUNTIME_LOCK_DIRECTORY_FORMS)
def test_each_form_of_naming_the_runtime_lock_directory_is_found_with_its_line(
    source: str, line: int, tmp_path: Path
) -> None:
    assert scan(tmp_path, {"mod.py": source}) == [("pkg.mod", RUNTIME_LOCK_DIRECTORY, line)]


def test_a_module_using_every_coupling_reports_each_once_at_its_own_line(tmp_path: Path) -> None:
    source = (
        "import fcntl\nimport subprocess\nimport tempfile\nfrom pathlib import Path\n\n"
        "subprocess.run(['git'])\nHOME = Path.home()\nSCRATCH = tempfile.mkdtemp()\n"
        "LOCKS = '.knotica/locks/'\n"
    )

    assert scan(tmp_path, {"mod.py": source}) == [
        ("pkg.mod", FILE_LOCK, 1),
        ("pkg.mod", CHILD_PROCESS, 6),
        ("pkg.mod", HOME_DIRECTORY, 7),
        ("pkg.mod", TEMP_DIRECTORY, 8),
        ("pkg.mod", RUNTIME_LOCK_DIRECTORY, 9),
    ]


def test_the_five_couplings_have_five_distinct_names() -> None:
    assert len(set(COUPLINGS)) == 5, COUPLINGS


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------


def package_with(root: Path, modules: dict[str, str]) -> Path:
    scan(root, modules)
    return root / "pkg"


def test_every_use_outside_the_set_is_a_failure_of_its_own(tmp_path: Path) -> None:
    package = package_with(
        tmp_path, {"mod.py": "import subprocess\n\nsubprocess.run(['a'])\nsubprocess.run(['b'])\n"}
    )

    failures = ratchet_failures(package, {})

    assert [(f.module, f.coupling, f.line) for f in failures] == [
        ("pkg.mod", CHILD_PROCESS, 3),
        ("pkg.mod", CHILD_PROCESS, 4),
    ]


def test_a_use_is_held_to_the_set_of_its_own_coupling(tmp_path: Path) -> None:
    package = package_with(tmp_path, {"mod.py": "import fcntl\n"})

    failures = ratchet_failures(package, {CHILD_PROCESS: frozenset({"pkg.mod"})})

    assert [(f.module, f.coupling, f.line) for f in failures] == [
        ("pkg.mod", CHILD_PROCESS, None),
        ("pkg.mod", FILE_LOCK, 1),
    ]


def test_a_stale_entry_has_no_line_and_a_new_use_has_one(tmp_path: Path) -> None:
    package = package_with(tmp_path, {"mod.py": "import fcntl\n"})

    failures = ratchet_failures(package, {HOME_DIRECTORY: frozenset({"pkg.gone"})})

    assert {(f.coupling, f.line) for f in failures} == {(FILE_LOCK, 1), (HOME_DIRECTORY, None)}


def test_a_scan_that_matches_its_sets_exactly_has_no_failures(tmp_path: Path) -> None:
    package = package_with(tmp_path, {"mod.py": "import fcntl\n", "other.py": "ROOT = '~/x'\n"})
    frozen = {FILE_LOCK: frozenset({"pkg.mod"}), HOME_DIRECTORY: frozenset({"pkg.other"})}

    assert ratchet_failures(package, frozen) == []


# ---------------------------------------------------------------------------
# The package under the ratchet
# ---------------------------------------------------------------------------


def test_knotica_uses_each_coupling_in_exactly_the_modules_its_frozen_set_names() -> None:
    failures = ratchet_failures(KNOTICA_PACKAGE, FROZEN_SETS)

    assert [failure.message for failure in failures] == []
