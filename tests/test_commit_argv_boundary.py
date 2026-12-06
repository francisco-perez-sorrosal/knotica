"""Fitness test: only the commit writer and the scaffold build a ``git commit`` or ``git merge`` argv.

A commit made anywhere else would carry no trailer block, so it would read as
"unknown" in history forever. The test parses every module under ``src/knotica``
and names each offender, and a self-check proves the detector sees the shapes
it is meant to refuse.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "knotica"
ALLOWED = frozenset({"core/vcs.py", "core/vault_scaffold.py"})
COMMIT_SUBCOMMANDS = frozenset({"commit", "merge"})
# Callables that hand their positional arguments to git.
GIT_RUNNERS = frozenset(
    {"_run", "_git", "run", "call", "check_call", "check_output", "Popen", "run_git"}
)
# How far into an argv a subcommand can sit after ``git`` (``git -C <dir> -c k=v commit``).
MAX_GIT_PREAMBLE = 6


def _constant(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _callee_name(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _is_commit_argv(elements: list[ast.expr]) -> bool:
    """A literal argv whose git subcommand is ``commit`` or ``merge``."""
    values = [_constant(element) for element in elements]
    if values[:1] == ["git"]:
        return any(value in COMMIT_SUBCOMMANDS for value in values[1:MAX_GIT_PREAMBLE])
    return values[0] in COMMIT_SUBCOMMANDS if values else False


def _is_commit_call(call: ast.Call) -> bool:
    """A git-running call that passes ``commit`` or ``merge`` as a positional argument."""
    if _callee_name(call) not in GIT_RUNNERS:
        return False
    return any(_constant(argument) in COMMIT_SUBCOMMANDS for argument in call.args)


def commit_argv_sites(source: str) -> list[int]:
    """Line numbers where ``source`` builds a ``git commit`` or ``git merge`` argv."""
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.List | ast.Tuple) and _is_commit_argv(node.elts):
            lines.append(node.lineno)
        elif isinstance(node, ast.Call) and _is_commit_call(node):
            lines.append(node.lineno)
    return sorted(set(lines))


def test_only_the_commit_writer_and_the_scaffold_build_a_commit_or_merge_argv() -> None:
    offenders = [
        f"{path.relative_to(SRC_ROOT).as_posix()}:{line}"
        for path in sorted(SRC_ROOT.rglob("*.py"))
        if path.relative_to(SRC_ROOT).as_posix() not in ALLOWED
        for line in commit_argv_sites(path.read_text(encoding="utf-8"))
    ]

    assert not offenders, (
        "git commit/merge argv built outside core/vcs.py and core/vault_scaffold.py "
        f"(its commits would carry no trailer block): {offenders}"
    )


def test_the_allowed_modules_exist_and_do_build_commit_argvs() -> None:
    for relative in sorted(ALLOWED):
        source = (SRC_ROOT / relative).read_text(encoding="utf-8")
        assert commit_argv_sites(source), f"{relative} no longer builds a commit argv"


@pytest.mark.parametrize(
    "source",
    [
        'subprocess.run(["git", "commit", "-m", "x"])',
        'subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "b"])',
        'args = ["merge", "--no-edit", branch]',
        'args = ("commit", "-q")',
        'run_git(root, "commit", "-m", "x")',
        '_git(root, "merge", branch)',
    ],
)
def test_the_detector_sees_each_shape_of_a_commit_argv(source: str) -> None:
    assert commit_argv_sites(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        'subprocess.run(["git", "status", "--porcelain"])',
        'payload = {"commit": sha}',
        'value = record.get("commit")',
        'names = ["add", "commit_message"]',
    ],
)
def test_the_detector_leaves_other_git_and_dict_use_alone(source: str) -> None:
    assert commit_argv_sites(source) == []
