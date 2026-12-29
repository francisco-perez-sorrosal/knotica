"""The trial merge: what the gate's merge of a candidate would leave, tried in a throwaway clone.

Each answer is held to what the gate itself then does with the same candidate, and every trial
leaves the vault and the temp folder as it found them. The digest of the wiki's state moves with
what a floor may read, and with nothing knotica records about itself.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

from knotica.core.candidate_gate import CannotMerge as GateCannotMerge
from knotica.core.candidate_gate import Merged as GateMerged
from knotica.core.candidate_gate import merge_or_abort
from knotica.core.loop import LoopRunner
from knotica.core.trial_merge import (
    AlreadyIn,
    CannotMerge,
    Merged,
    TrialMergeError,
    trial_merge,
    wiki_digest,
)
from knotica.core.vcs import GitError, VaultVcs

TOPIC = "agentic-systems"
PAGE = f"{TOPIC}/agent-memory.md"
NEW_PAGE = f"{TOPIC}/a-new-page.md"
CATALOG = "index.md"
LOOP_STATE = f"{TOPIC}/.knotica/loop-state.json"
CANDIDATE = "work/candidate"
UNKNOWN_COMMIT = "1" * 40

#: Gives a vault its history and answers the candidate's commit.
Prepare = Callable[[Path], str]


@pytest.fixture
def temp_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The system's temp folder of one test, empty."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def _append(vault: Path, path: str, text: str) -> None:
    file = vault / path
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8") as opened:
        opened.write(text)


def _commit(vault: Path, *writes: tuple[str, str]) -> str:
    """Append each text to its file, commit them all where ``HEAD`` stands, and return the id."""
    for path, text in writes:
        _append(vault, path, text)
    run_git(vault, "add", "--all", "--force", "--", *(path for path, _ in writes))
    run_git(vault, "commit", "-q", "-m", "test: a change")
    return git_head_sha(vault)


def _candidate(vault: Path, *writes: tuple[str, str]) -> str:
    """A candidate one commit past the default branch, which stays checked out."""
    default = run_git(vault, "branch", "--show-current").strip()
    run_git(vault, "switch", "-q", "-c", CANDIDATE)
    commit = _commit(vault, *writes)
    run_git(vault, "switch", "-q", default)
    return commit


def _clean(vault: Path) -> str:
    commit = _candidate(vault, (NEW_PAGE, "A page of the candidate.\n"))
    _commit(vault, (PAGE, "\nWhat the wiki gained since.\n"))
    return commit


def _merged_by_union(vault: Path) -> str:
    commit = _candidate(vault, (CATALOG, "- the candidate's line\n"))
    _commit(vault, (CATALOG, "- the wiki's line\n"))
    return commit


def _conflicting(vault: Path) -> str:
    commit = _candidate(vault, (PAGE, "\nThe candidate's words.\n"))
    _commit(vault, (PAGE, "\nThe wiki's words.\n"))
    return commit


def _guarded(vault: Path) -> str:
    return _candidate(vault, (NEW_PAGE, "A page.\n"), (LOOP_STATE, "{}\n"))


def _unrelated(vault: Path) -> str:
    return run_git(vault, "commit-tree", "HEAD^{tree}", "-m", "test: another root").strip()


def _as_the_gate(vault: Path, commit: str) -> GateMerged | GateCannotMerge:
    """What the gate itself does with ``commit`` in the vault, by its own merge."""

    def no_evaluation(*_: object) -> None:
        raise AssertionError("a merge asks for no evaluation")

    runner = LoopRunner(vault, TOPIC, evaluate=no_evaluation, principal=TEST_PRINCIPAL)
    return merge_or_abort(runner, commit, no_ff=True)


def _tree(repo: Path, commit: str) -> str:
    return run_git(repo, "rev-parse", f"{commit}^{{tree}}").strip()


def _parents(trial: Merged) -> list[str]:
    return run_git(trial.vcs.root, "rev-parse", f"{trial.commit}^@").split()


def _files(folder: Path) -> dict[str, bytes]:
    """Every file of the vault, git's own included, with its bytes."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


# --- the answers ----------------------------------------------------------------------------------


@pytest.mark.parametrize("prepare", [_clean, _merged_by_union])
def test_a_trial_leaves_the_tree_the_gates_own_merge_then_leaves(
    template_vault: Path, prepare: Prepare
) -> None:
    commit = prepare(template_vault)
    tip = git_head_sha(template_vault)
    vcs = VaultVcs(template_vault)

    with trial_merge(vcs, commit, run=TEST_PRINCIPAL) as trial:
        assert isinstance(trial, Merged)
        assert trial.base == tip
        assert _parents(trial) == [tip, commit]
        tried = _tree(trial.vcs.root, trial.commit)

    landed = _as_the_gate(template_vault, commit)
    assert isinstance(landed, GateMerged)
    assert tried == _tree(template_vault, landed.commit)


@pytest.mark.parametrize(
    ("prepare", "reason", "paths"),
    [
        pytest.param(_conflicting, "merge_conflicted", (PAGE,), id="conflict"),
        pytest.param(_guarded, "merge_guarded", (LOOP_STATE,), id="guard"),
        pytest.param(_unrelated, "merge_conflicted", (), id="no-shared-history"),
    ],
)
def test_a_candidate_that_cannot_be_merged_is_answered_as_the_gate_then_refuses_it(
    template_vault: Path, prepare: Prepare, reason: str, paths: tuple[str, ...]
) -> None:
    commit = prepare(template_vault)
    vcs = VaultVcs(template_vault)

    with trial_merge(vcs, commit, run=TEST_PRINCIPAL) as trial:
        assert trial == CannotMerge(reason, paths, git_head_sha(template_vault))

    refused = _as_the_gate(template_vault, commit)
    assert isinstance(refused, GateCannotMerge)
    assert (refused.reason, refused.paths) == (reason, paths)


def test_a_candidate_the_default_branch_holds_has_nothing_to_merge(template_vault: Path) -> None:
    held = git_head_sha(template_vault)
    tip = _commit(template_vault, (PAGE, "\nMore.\n"))
    vcs = VaultVcs(template_vault)

    for commit in (held, tip):
        with trial_merge(vcs, commit, run=TEST_PRINCIPAL) as trial:
            assert trial == AlreadyIn(tip)


def test_the_base_is_the_default_branchs_tip_whatever_is_checked_out(template_vault: Path) -> None:
    commit = _clean(template_vault)
    tip = git_head_sha(template_vault)
    run_git(template_vault, "switch", "-q", CANDIDATE)

    with trial_merge(VaultVcs(template_vault), commit, run=TEST_PRINCIPAL) as trial:
        assert isinstance(trial, Merged)
        assert trial.base == tip
        assert _parents(trial) == [tip, commit]


# --- what a trial leaves behind -------------------------------------------------------------------


@pytest.mark.parametrize(
    "prepare", [_clean, _merged_by_union, _conflicting, _guarded, _unrelated, git_head_sha]
)
def test_a_trial_changes_no_file_of_the_vault_and_leaves_no_folder(
    template_vault: Path, temp_folder: Path, prepare: Prepare
) -> None:
    commit = prepare(template_vault)
    _append(template_vault, PAGE, "\nWords a person has not committed.\n")
    before = _files(template_vault)

    with trial_merge(VaultVcs(template_vault), commit, run=TEST_PRINCIPAL) as trial:
        if isinstance(trial, Merged):
            assert trial.vcs.root.is_relative_to(temp_folder.resolve())

    assert _files(template_vault) == before
    assert list(temp_folder.iterdir()) == []


def test_a_fault_while_the_result_is_read_passes_as_it_is_and_leaves_no_folder(
    template_vault: Path, temp_folder: Path
) -> None:
    commit = _clean(template_vault)
    before = _files(template_vault)

    with (
        pytest.raises(GitError, match="the reader's own"),
        trial_merge(VaultVcs(template_vault), commit, run=TEST_PRINCIPAL),
    ):
        raise GitError("the reader's own")

    assert _files(template_vault) == before
    assert list(temp_folder.iterdir()) == []


@pytest.mark.parametrize(
    "fault",
    [
        GitError("git merge failed in /a/clone/of/the/vault"),
        subprocess.TimeoutExpired(["git", "clone", "/a/vault"], 60.0),
        OSError(28, "No space left on device", "/a/clone/of/the/vault"),
    ],
    ids=lambda fault: type(fault).__name__,
)
def test_a_merge_git_could_not_make_says_nothing_about_the_candidate(
    template_vault: Path,
    temp_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: Exception,
) -> None:
    commit = _clean(template_vault)
    before = _files(template_vault)

    def failing(*_: object, **__: object) -> str:
        raise fault

    monkeypatch.setattr(VaultVcs, "merge_branch", failing)
    with (
        pytest.raises(TrialMergeError) as raised,
        trial_merge(VaultVcs(template_vault), commit, run=TEST_PRINCIPAL),
    ):
        pytest.fail("there is no trial to read")

    assert str(raised.value) == "the trial merge could not be made"
    assert raised.value.__cause__ is fault
    assert _files(template_vault) == before
    assert list(temp_folder.iterdir()) == []


def test_a_commit_git_cannot_read_is_a_fault_and_no_unshared_history(template_vault: Path) -> None:
    with (
        pytest.raises(TrialMergeError),
        trial_merge(VaultVcs(template_vault), UNKNOWN_COMMIT, run=TEST_PRINCIPAL),
    ):
        pytest.fail("there is no trial to read")


def test_a_vault_with_no_default_tip_is_a_fault(tmp_path: Path) -> None:
    run_git(tmp_path, "init", "-q")

    with (
        pytest.raises(TrialMergeError),
        trial_merge(VaultVcs(tmp_path), UNKNOWN_COMMIT, run=TEST_PRINCIPAL),
    ):
        pytest.fail("there is no trial to read")


# --- the wiki's state -----------------------------------------------------------------------------


def _digest(vault: Path) -> str:
    return wiki_digest(VaultVcs(vault), git_head_sha(vault))


@pytest.mark.parametrize(
    "path",
    [
        "log.md",
        LOOP_STATE,
        f"{TOPIC}/.knotica/verdicts/one.json",
        ".knotica/format.json",
        ".gitattributes",
    ],
)
def test_the_log_and_whatever_a_dot_name_holds_leave_the_state_as_it_was(
    template_vault: Path, path: str
) -> None:
    before = _digest(template_vault)

    _commit(template_vault, (path, "\n"))

    assert _digest(template_vault) == before


@pytest.mark.parametrize(
    "path",
    [
        PAGE,
        CATALOG,
        "SCHEMA.md",
        "sources/a-source.md",
        "another-topic/a-page.md",
        f"{TOPIC}/log.md",
        f"{TOPIC}/reports/guillotine/a-trial.json",
    ],
)
def test_any_other_file_of_the_wiki_moves_the_state(template_vault: Path, path: str) -> None:
    before = _digest(template_vault)

    _commit(template_vault, (path, "one more line\n"))

    assert _digest(template_vault) != before


def test_a_file_renamed_or_given_another_mode_moves_the_state(template_vault: Path) -> None:
    seen = [_digest(template_vault)]
    run_git(template_vault, "mv", PAGE, NEW_PAGE)
    run_git(template_vault, "commit", "-q", "-m", "test: rename")
    seen.append(_digest(template_vault))
    run_git(template_vault, "update-index", "--chmod=+x", NEW_PAGE)
    run_git(template_vault, "commit", "-q", "-m", "test: mode")
    seen.append(_digest(template_vault))

    assert len(set(seen)) == len(seen)


def test_the_state_is_the_commits_and_not_the_work_trees(template_vault: Path) -> None:
    first = git_head_sha(template_vault)
    before = _digest(template_vault)
    _commit(template_vault, (PAGE, "\nMore.\n"))
    _append(template_vault, PAGE, "\nNot committed.\n")

    assert wiki_digest(VaultVcs(template_vault), first) == before


def test_the_state_of_a_commit_git_cannot_read_is_an_error(template_vault: Path) -> None:
    with pytest.raises(GitError):
        wiki_digest(VaultVcs(template_vault), UNKNOWN_COMMIT)
