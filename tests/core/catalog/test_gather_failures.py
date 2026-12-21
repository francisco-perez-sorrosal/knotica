"""Every way a vault cannot be read, each mapped to one closed reason by ``gather_vault``.

A vault whose configured path has a problem is listed with that problem and nothing else; a vault
whose default branch git cannot name, or names with no local branch, cannot be read; a charter, an
index or a topic's charter that is a link or does not decode says nothing, and the rest of the
vault is still read; a git or file-system failure part way through one vault makes that vault
unreadable and leaves the next one untouched. No raw git or decoding error leaves the function.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core.catalog.gather import gather_vault
from knotica.core.catalog.listing import (
    CharterCoverage,
    ListedVault,
    ReadVault,
    Uncharted,
    UnreadableVault,
    folder_of,
)
from knotica.core.config import ConfiguredVault, ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.goals.record import Charter, UtcSecond, charter_path, render_charter
from knotica.core.index_catalog import INDEX_PATH
from knotica.core.vault_charter import CHARTER_PATH, VaultCharter, VaultKind
from knotica.core.vault_charter import render as render_vault_charter
from knotica.core.vcs import GitError, VaultVcs

from .worlds import OWNER, Topic, commit_all, configure, knowledge_vault

APPROVED_AT = UtcSecond("2026-12-02T09:00:00Z")
NAME = "alpha"
NOT_UTF8 = b'{"summary": "\xff\xfe"}'
#: Longer than any field of a charter may be, so a charter holding it breaks a rule.
OVER_ANY_LIMIT = "x" * 10_000


def a_vault_charter() -> VaultCharter:
    return VaultCharter(
        schema_version=1,
        kind=VaultKind.SUBJECT,
        summary="Rocks.",
        covers=("basalt",),
        leaves_out=(),
        owner_words="Mine.",
        approved_at=APPROVED_AT,
        approved_by=OWNER,
    )


def a_topic_charter(summary: str) -> Charter:
    return Charter(
        schema_version=1,
        summary=summary,
        covers=("whales",),
        leaves_out=(),
        owner_words="Mine.",
        approved_at=APPROVED_AT,
        approved_by=OWNER,
    )


def chartered_vault(seed: Path, root: Path, name: str = NAME) -> Path:
    """A vault with a charter and two chartered topics, ``good`` and ``bad``, each indexed."""
    topics = {
        "bad": Topic(description="Damaged.", charter=a_topic_charter("The bad one.")),
        "good": Topic(description="Fine.", charter=a_topic_charter("The good one.")),
    }
    return knowledge_vault(seed, root, name, topics, charter=a_vault_charter())


def entry_of(vault: Path, name: str = NAME) -> ConfiguredVault:
    return ConfiguredVault(name, vault, None)


def read_of(vault: Path, name: str = NAME) -> ReadVault:
    listed = gather_vault(entry_of(vault, name))
    assert isinstance(listed, ReadVault), listed
    return listed


def unreadable(name: str = NAME, reason: VaultProblem = VaultProblem.UNREADABLE) -> UnreadableVault:
    return UnreadableVault(name, folder_of(name), reason)


def configured_entry(config: Path, path: Path | None, name: str = NAME) -> ConfiguredVault:
    """``name``'s entry as the configuration reads it, its problem given by the real checks."""
    configure(config, {name: path}, default=name)
    vaults = configured_vaults(config)
    assert isinstance(vaults, ConfiguredVaults), vaults
    (entry,) = vaults.knowledge
    return entry


@contextmanager
def held_unreadable(path: Path) -> Iterator[None]:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("permissions do not bind for the superuser")
    before = path.stat().st_mode & 0o777
    path.chmod(0o000)
    try:
        yield
    finally:
        path.chmod(before)


def commit_bytes(vault: Path, relative: str, content: bytes) -> None:
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    commit_all(vault, f"bytes at {relative}")


def commit_link(vault: Path, relative: str, target: Path) -> None:
    path = vault / relative
    path.unlink(missing_ok=True)
    os.symlink(target, path)
    commit_all(vault, f"a link at {relative}")


def put(vault: Path, relative: str, made: bytes | Path) -> None:
    if isinstance(made, Path):
        commit_link(vault, relative, made)
    else:
        commit_bytes(vault, relative, made)


def branch_of(vault: Path) -> str:
    return run_git(vault, "rev-parse", "--abbrev-ref", "HEAD").strip()


# --- the configured path's problems -----------------------------------------------------------


def _no_path(_seed: Path, _root: Path) -> Path | None:
    return None


def _missing(_seed: Path, root: Path) -> Path | None:
    return root / "no-such-folder"


def _not_git(_seed: Path, root: Path) -> Path | None:
    folder = root / "plain"
    folder.mkdir()
    return folder


def _not_vault(_seed: Path, root: Path) -> Path | None:
    folder = root / "a-repository"
    folder.mkdir()
    run_git(folder, "init")
    return folder


PATH_PROBLEMS: list[tuple[VaultProblem, Callable[[Path, Path], Path | None]]] = [
    (VaultProblem.NO_PATH, _no_path),
    (VaultProblem.MISSING, _missing),
    (VaultProblem.NOT_GIT, _not_git),
    (VaultProblem.NOT_VAULT, _not_vault),
]


@pytest.mark.parametrize(
    ("problem", "made"), PATH_PROBLEMS, ids=[p.value for p, _ in PATH_PROBLEMS]
)
def test_a_configured_path_with_a_problem_is_listed_with_that_reason_alone(
    vault_seed: Path,
    tmp_path: Path,
    problem: VaultProblem,
    made: Callable[[Path, Path], Path | None],
) -> None:
    entry = configured_entry(tmp_path / "config.toml", made(vault_seed, tmp_path))
    assert entry.problem is problem

    assert gather_vault(entry) == unreadable(reason=problem)


def test_a_configured_folder_that_cannot_be_listed_is_listed_as_unreadable(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = knowledge_vault(vault_seed, tmp_path, NAME)

    with held_unreadable(vault):
        entry = configured_entry(tmp_path / "config.toml", vault)
        listed = gather_vault(entry)

    assert entry.problem is VaultProblem.UNREADABLE
    assert listed == unreadable()


# --- a default branch git cannot name, or names with no local branch ----------------------------


def test_a_detached_vault_whose_only_branch_is_trunk_cannot_be_read(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = knowledge_vault(vault_seed, tmp_path, NAME)
    run_git(vault, "branch", "-m", "trunk")
    run_git(vault, "checkout", "--quiet", "--detach")

    assert gather_vault(entry_of(vault)) == unreadable()


def test_a_vault_with_no_commit_cannot_be_read(tmp_path: Path) -> None:
    vault = tmp_path / NAME
    vault.mkdir()
    run_git(vault, "init")
    (vault / "SCHEMA.md").write_text("# Schema\n", encoding="utf-8")
    entry = configured_entry(tmp_path / "config.toml", vault)
    assert entry.problem is None

    assert gather_vault(entry) == unreadable()


def test_a_clone_whose_local_default_branch_was_deleted_cannot_be_read(
    vault_seed: Path, tmp_path: Path
) -> None:
    source = knowledge_vault(vault_seed, tmp_path / "source", NAME)
    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", str(source), str(clone))
    default = branch_of(clone)
    run_git(clone, "checkout", "--quiet", "--detach")
    run_git(clone, "branch", "-D", default)

    assert gather_vault(entry_of(clone)) == unreadable()


# --- an index, a charter or a topic's charter that says nothing --------------------------------


def _index_as_link(root: Path) -> bytes | Path:
    target = root / "elsewhere.md"
    target.write_text("### good\n\nzzmarker\n", encoding="utf-8")
    return target


def _index_not_utf8(_root: Path) -> bytes | Path:
    return b"### good\n\n\xff\xfe\n"


@pytest.mark.parametrize(
    "state", [_index_as_link, _index_not_utf8], ids=lambda made: made.__name__.lstrip("_")
)
def test_an_index_that_cannot_be_read_lists_the_topics_by_name_alone(
    vault_seed: Path, tmp_path: Path, state: Callable[[Path], bytes | Path]
) -> None:
    vault = chartered_vault(vault_seed, tmp_path)
    put(vault, INDEX_PATH, state(tmp_path))

    read = read_of(vault)

    assert [t.name for t in read.topics] == ["bad", "good"]
    assert {(t.index_line, t.page_entries) for t in read.topics} == {(None, ())}


def _charter_as_link(root: Path) -> bytes | Path:
    target = root / "charter.json"
    target.write_text(render_vault_charter(a_vault_charter()), encoding="utf-8")
    return target


def _charter_not_utf8(_root: Path) -> bytes | Path:
    return NOT_UTF8


def _charter_not_json(_root: Path) -> bytes | Path:
    return b"{ this is not json\n"


def _charter_over_a_limit(_root: Path) -> bytes | Path:
    record = json.loads(render_vault_charter(a_vault_charter()))
    record["summary"] = OVER_ANY_LIMIT
    return json.dumps(record).encode("utf-8")


CHARTER_STATES: list[Callable[[Path], bytes | Path]] = [
    _charter_as_link,
    _charter_not_utf8,
    _charter_not_json,
    _charter_over_a_limit,
]


@pytest.mark.parametrize("state", CHARTER_STATES, ids=lambda made: made.__name__.lstrip("_"))
def test_a_vault_charter_that_cannot_be_used_is_unreadable_and_the_vault_is_still_read(
    vault_seed: Path, tmp_path: Path, state: Callable[[Path], bytes | Path]
) -> None:
    vault = chartered_vault(vault_seed, tmp_path)
    put(vault, CHARTER_PATH, state(tmp_path))

    read = read_of(vault)

    assert read.charter == Uncharted("unreadable")
    assert [t.name for t in read.topics] == ["bad", "good"]


def _topic_charter_as_link(root: Path) -> bytes | Path:
    target = root / "topic-charter.json"
    target.write_text(render_charter(a_topic_charter("zzmarker")), encoding="utf-8")
    return target


def _topic_charter_not_valid(_root: Path) -> bytes | Path:
    return b'{"schema_version": 1, "summary": 7}\n'


TOPIC_CHARTER_STATES: list[Callable[[Path], bytes | Path]] = [
    _topic_charter_as_link,
    _charter_not_utf8,
    _topic_charter_not_valid,
]


@pytest.mark.parametrize("state", TOPIC_CHARTER_STATES, ids=lambda made: made.__name__.lstrip("_"))
def test_a_topic_charter_that_cannot_be_used_leaves_that_topic_to_the_index_alone(
    vault_seed: Path, tmp_path: Path, state: Callable[[Path], bytes | Path]
) -> None:
    vault = chartered_vault(vault_seed, tmp_path)
    put(vault, charter_path("bad"), state(tmp_path))

    bad, good = read_of(vault).topics

    assert (bad.charter_coverage, bad.index_line) == (None, "Damaged.")
    assert good.charter_coverage == CharterCoverage("The good one.", ("whales",))


# --- a failure part way through one vault -----------------------------------------------------


def failing_runner(
    error: BaseException, when: Callable[[list[str]], bool], root: Path | None = None
) -> Callable[..., Any]:
    """``VaultVcs._run`` raising ``error`` for the git commands ``when`` picks (in ``root`` only)."""
    original = VaultVcs._run

    def run(self: VaultVcs, arguments: Any, **kwargs: Any) -> Any:
        if when(list(arguments)) and (root is None or self.root == root.resolve()):
            raise error
        return original(self, arguments, **kwargs)

    return run


def lists_the_tree(arguments: list[str]) -> bool:
    return "ls-tree" in arguments and "-r" in arguments


ERRORS: list[BaseException] = [
    GitError("git ls-tree failed"),
    OSError("the disk went away"),
    subprocess.TimeoutExpired(["git", "ls-tree"], 60.0),
]


@pytest.mark.parametrize("error", ERRORS, ids=lambda error: type(error).__name__)
def test_a_failure_while_the_tree_is_listed_makes_the_vault_unreadable(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    vault = chartered_vault(vault_seed, tmp_path)
    monkeypatch.setattr(VaultVcs, "_run", failing_runner(error, lists_the_tree))

    assert gather_vault(entry_of(vault)) == unreadable()


POINTS: dict[str, Callable[[list[str]], bool]] = {
    "the_first_command": lambda _arguments: True,
    "the_origin": lambda arguments: "config" in arguments,
    "the_batched_read": lambda arguments: "cat-file" in arguments,
}


@pytest.mark.parametrize("point", list(POINTS))
def test_a_file_system_failure_at_any_point_of_the_read_makes_the_vault_unreadable(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    vault = chartered_vault(vault_seed, tmp_path)
    monkeypatch.setattr(VaultVcs, "_run", failing_runner(OSError("gone"), POINTS[point]))

    assert gather_vault(entry_of(vault)) == unreadable()


def test_a_vault_that_fails_part_way_leaves_the_next_vault_read_in_full(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = chartered_vault(vault_seed, tmp_path, "broken")
    healthy = chartered_vault(vault_seed, tmp_path, "healthy")
    expected = read_of(healthy, "healthy")
    failing = failing_runner(GitError("boom"), lists_the_tree, root=broken)
    monkeypatch.setattr(VaultVcs, "_run", failing)

    listed: list[ListedVault] = [
        gather_vault(entry_of(broken, "broken")),
        gather_vault(entry_of(healthy, "healthy")),
    ]

    assert listed == [unreadable("broken"), expected]


def commit_a_name_that_is_not_utf8(vault: Path) -> None:
    """Commit, through git's plumbing, a file whose name is bytes that do not decode."""

    def git(*arguments: str, given: bytes = b"") -> bytes:
        return subprocess.run(
            ["git", "-C", str(vault), *arguments], input=given, capture_output=True, check=True
        ).stdout

    blob = git("hash-object", "-w", "--stdin", given=b"# odd\n").strip()
    tree = git("ls-tree", "HEAD") + b"100644 blob " + blob + b"\t\xff\xfe.md\n"
    made = git("mktree", given=tree).decode().strip()
    identity = ("-c", "user.name=Someone", "-c", "user.email=someone@example.invalid")
    commit = git(*identity, "commit-tree", made, "-p", "HEAD", "-m", "an odd name").decode()
    git("update-ref", "HEAD", commit.strip())


def test_a_file_name_that_is_not_utf8_makes_the_vault_unreadable_and_raises_nothing(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = chartered_vault(vault_seed, tmp_path)
    commit_a_name_that_is_not_utf8(vault)

    assert gather_vault(entry_of(vault)) == unreadable()
