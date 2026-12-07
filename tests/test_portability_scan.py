"""The portability scan finds child processes and file locks in a package's own source.

Each form is written to a sample package in ``tmp_path`` and read back as the module, the
coupling and the line it was found at; each non-form must find nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from support.portability import (
    CHILD_PROCESS,
    COUPLINGS,
    FILE_LOCK,
    HOME_DIRECTORY,
    RUNTIME_LOCK_DIRECTORY,
    TEMP_DIRECTORY,
    find_uses,
)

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
    pytest.param("from .helpers import run_git\n\nrun_git()\n", id="reached-through-a-module"),
    pytest.param("def run() -> None:\n    pass\n\n\nrun()\n", id="a-local-name-not-imported"),
    pytest.param("", id="empty-module"),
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


def test_the_three_couplings_a_later_part_adds_find_nothing_yet(tmp_path: Path) -> None:
    source = "from pathlib import Path\n\nHOME = Path.home()\nSCRATCH = '/tmp/x'\nLOCKS = '.knotica/locks/'\n"

    found = {coupling for _, coupling, _ in scan(tmp_path, {"mod.py": source})}

    assert found.isdisjoint({HOME_DIRECTORY, TEMP_DIRECTORY, RUNTIME_LOCK_DIRECTORY}), found


def test_the_five_couplings_have_five_distinct_names() -> None:
    assert len(set(COUPLINGS)) == 5, COUPLINGS
