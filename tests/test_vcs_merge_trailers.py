"""Merge commits and the initial commit record who acted, without changing git's own message.

Everything runs against real git repositories. A merge with a principal is
compared against ``git merge --no-edit`` run on a byte-identical copy of the
same repository, so "git's message stays unchanged above the block" is checked
against git itself, not against a string the test builds.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from knotica.core.operation_classes import (
    InitOperation,
    MergeOperation,
    RecordedCommit,
    read_trailer_block,
    render_trailer_block,
)
from knotica.core.principal import Principal
from knotica.core.vault_scaffold import scaffold_vault
from knotica.core.vcs import GitError, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, git_head_sha, run_git

# Differs from `TEST_PRINCIPAL` in every field, so a block carrying the wrong
# principal cannot read back as the expected one.
AN_AGENT = Principal("agent", "worker-7", "mcp")
SIDE = "side"
INIT_SUBJECT = "Initialize knotica vault"


def _write(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text, encoding="utf-8")


def _commit(repo: Path, name: str, text: str) -> None:
    _write(repo, name, text)
    run_git(repo, "add", "--", name)
    run_git(repo, "commit", "-q", "-m", f"change {name}")


def _repo(tmp_path: Path, *, conflicting: bool = False, diverged: bool = True) -> Path:
    """A repository on ``main`` with a branch ``side`` to merge into it.

    ``diverged`` puts a commit on ``main`` after the fork (a real merge commit);
    ``conflicting`` makes both sides edit the same file.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    _commit(repo, "shared.md", "base\n")
    run_git(repo, "checkout", "-q", "-b", SIDE)
    _commit(repo, "shared.md" if conflicting else "side.md", "from side\n")
    run_git(repo, "checkout", "-q", "main")
    if diverged:
        _commit(repo, "shared.md" if conflicting else "main.md", "from main\n")
    return repo


def _twin(repo: Path) -> Path:
    twin = repo.parent / "twin"
    shutil.copytree(repo, twin)
    return twin


def _message(repo: Path) -> str:
    return run_git(repo, "log", "-1", "--format=%B").rstrip("\n")


def _block(operation: MergeOperation = MergeOperation.LOOP_PROMOTE) -> str:
    return render_trailer_block(AN_AGENT, operation)


def _assert_git_message_then_block(recorded: Path, plain: Path, block: str) -> None:
    assert _message(recorded) == f"{_message(plain)}\n\n{block}"


# ---------------------------------------------------------------------------
# merge_branch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("no_ff", [False, True])
def test_a_merge_keeps_gits_message_above_the_block(tmp_path: Path, no_ff: bool) -> None:
    repo = _repo(tmp_path)
    twin = _twin(repo)
    run_git(twin, "merge", "--no-edit", *(["--no-ff"] if no_ff else []), SIDE)

    VaultVcs(repo).merge_branch(
        SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE, no_ff=no_ff
    )

    _assert_git_message_then_block(repo, twin, _block())
    assert run_git(repo, "rev-list", "--parents", "-n1", "HEAD").split().__len__() == 3


def test_the_merge_block_reads_back_as_the_recorded_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)

    VaultVcs(repo).merge_branch(
        SIDE, principal=AN_AGENT, operation=MergeOperation.COMPILE_PROMOTE, no_ff=True
    )

    assert read_trailer_block(_message(repo)) == RecordedCommit(
        AN_AGENT, MergeOperation.COMPILE_PROMOTE
    )


def test_a_merge_without_a_principal_is_exactly_gits_default(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    twin = _twin(repo)
    run_git(twin, "merge", "--no-edit", SIDE)

    VaultVcs(repo).merge_branch(SIDE)

    assert _message(repo) == _message(twin)
    assert read_trailer_block(_message(repo)) is None


def test_a_merge_leaves_no_merge_in_progress(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    vcs = VaultVcs(repo)

    tip = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    assert tip == git_head_sha(repo)
    assert not vcs.is_merge_in_progress()
    assert run_git(repo, "status", "--porcelain") == ""


def test_a_fast_forward_makes_no_commit_and_needs_no_block(tmp_path: Path) -> None:
    repo = _repo(tmp_path, diverged=False)
    side_tip = run_git(repo, "rev-parse", SIDE).strip()
    before = git_commit_count(repo)

    tip = VaultVcs(repo).merge_branch(
        SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE, ff_only=True
    )

    assert tip == side_tip
    assert git_commit_count(repo) == before + 1  # only the side branch's own commit arrived
    assert read_trailer_block(_message(repo)) is None


def test_an_up_to_date_merge_makes_no_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    vcs = VaultVcs(repo)
    vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)
    head = git_head_sha(repo)

    again = vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE)

    assert again == head == git_head_sha(repo)


def test_a_refused_fast_forward_still_raises_and_leaves_no_merge(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    vcs = VaultVcs(repo)
    head = git_head_sha(repo)

    with pytest.raises(GitError):
        vcs.merge_branch(
            SIDE, principal=AN_AGENT, operation=MergeOperation.LOOP_PROMOTE, ff_only=True
        )

    assert git_head_sha(repo) == head
    assert not vcs.is_merge_in_progress()


# ---------------------------------------------------------------------------
# continue_merge
# ---------------------------------------------------------------------------


def test_a_resolved_conflict_keeps_gits_message_above_the_block(tmp_path: Path) -> None:
    repo = _repo(tmp_path, conflicting=True)
    twin = _twin(repo)
    with pytest.raises(RuntimeError):
        run_git(twin, "merge", "--no-edit", SIDE)
    run_git(twin, "checkout", "--ours", "--", "shared.md")
    run_git(twin, "add", "--", "shared.md")
    run_git(twin, "commit", "--no-edit")

    vcs = VaultVcs(repo)
    with pytest.raises(GitError):
        vcs.merge_branch(SIDE, principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)
    assert vcs.is_merge_in_progress()
    vcs.checkout_merge_side("shared.md", "ours")
    vcs.continue_merge(principal=AN_AGENT, operation=MergeOperation.GATE_MERGE)

    _assert_git_message_then_block(repo, twin, _block(MergeOperation.GATE_MERGE))
    assert not vcs.is_merge_in_progress()


def test_continuing_without_a_principal_is_exactly_gits_default(tmp_path: Path) -> None:
    repo = _repo(tmp_path, conflicting=True)
    twin = _twin(repo)
    for path, via_knotica in ((twin, False), (repo, True)):
        with pytest.raises((GitError, RuntimeError)):
            if via_knotica:
                VaultVcs(path).merge_branch(SIDE)
            else:
                run_git(path, "merge", "--no-edit", SIDE)
        run_git(path, "checkout", "--ours", "--", "shared.md")
        run_git(path, "add", "--", "shared.md")
    run_git(twin, "commit", "--no-edit")

    VaultVcs(repo).continue_merge()

    assert _message(repo) == _message(twin)


@pytest.mark.parametrize(
    ("principal", "operation"), [(AN_AGENT, None), (None, MergeOperation.LOOP_PROMOTE)]
)
def test_a_merge_names_its_principal_and_operation_together_or_neither(
    tmp_path: Path, principal: Principal | None, operation: MergeOperation | None
) -> None:
    repo = _repo(tmp_path)
    vcs = VaultVcs(repo)
    head = git_head_sha(repo)

    with pytest.raises(ValueError, match="together"):
        vcs.merge_branch(SIDE, principal=principal, operation=operation)

    assert git_head_sha(repo) == head


# ---------------------------------------------------------------------------
# scaffold_vault
# ---------------------------------------------------------------------------


def test_the_initial_commit_carries_the_block(tmp_path: Path) -> None:
    vault = tmp_path / "vault"

    scaffold_vault(vault, principal=AN_AGENT)

    assert git_commit_count(vault) == 1
    assert (
        _message(vault)
        == f"{INIT_SUBJECT}\n\n{render_trailer_block(AN_AGENT, InitOperation.VAULT_INIT)}"
    )
    assert read_trailer_block(_message(vault)) == RecordedCommit(AN_AGENT, InitOperation.VAULT_INIT)


def test_the_initial_commit_without_a_principal_is_the_subject_alone(tmp_path: Path) -> None:
    vault = tmp_path / "vault"

    scaffold_vault(vault)

    assert _message(vault) == INIT_SUBJECT


def test_the_initial_block_names_the_principal_it_was_given(tmp_path: Path) -> None:
    vault = tmp_path / "vault"

    scaffold_vault(vault, principal=TEST_PRINCIPAL)

    recorded = read_trailer_block(_message(vault))
    assert recorded is not None and recorded.principal == TEST_PRINCIPAL
