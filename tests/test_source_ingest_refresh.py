"""What a person or git left behind must not spoil bringing the wiki into a refused source.

``test_source_ingest_rework.py`` holds the refresh itself: a source refused for a conflict is
re-opened on the wiki as it stands, and the answer names the pages to write again. Here the
user's git settings, a folder or a merge of a person's, an earlier round or a killed opening
stands in the way. A page missing from the answer lands without the source's words, so what is
asserted is what stands in the copy, what is named, and that nobody else's work is touched.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from test_source_ingest_rework import (
    CONTESTED,
    TOPIC,
    _approved_suggestion,
    _commit,
    _copy,
    _gated,
    _Killed,
    _raising,
    _record,
    _refused_for_a_conflict,
    _reopened,
    _stands_as_refused,
    _the_wiki_rewrites,
    _tip,
)

from knotica.core import source_ingest
from knotica.core.branch_namespaces import quarantine_branch_name
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import MergeOperation, read_trailer_block
from knotica.store import LocalFSStore
from support.bound import VaultVcs
from support.vault import run_git

SECOND = f"{TOPIC}/second.md"


def _submitted_and_refused_again(vault: Path, suggestion_id: str) -> None:
    """The submission, which opens the session itself, and the gate's second refusal."""
    store = LocalFSStore(vault)
    source_ingest.publish_ingest(source_ingest.open_ingest(store, vault, TOPIC, suggestion_id))
    _gated(vault, 0.95)
    outcome = _record(store, suggestion_id).gate_outcome
    assert outcome is not None and outcome["refusal_reason"] == "merge_conflicted", outcome


def _where_the_vault_stands(vault: Path) -> tuple[str, str, str]:
    return (
        run_git(vault, "branch", "--show-current"),
        _tip(vault, "HEAD"),
        run_git(vault, "status", "--porcelain"),
    )


# ---------------------------------------------------------------------------
# The user's git settings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cleanup", ["strip", "scissors", "whitespace", "verbatim"])
def test_the_pages_are_named_however_git_cleans_a_message(
    template_vault: Path, cleanup: str
) -> None:
    run_git(template_vault, "config", "commit.cleanup", cleanup)
    suggestion_id = _refused_for_a_conflict(template_vault)

    handle = _reopened(template_vault, suggestion_id)

    assert handle.pages_to_write_again == (CONTESTED,)
    message = run_git(_copy(template_vault, suggestion_id), "log", "-1", "--format=%B")
    recorded = read_trailer_block(message)
    assert recorded is not None and recorded.operation is MergeOperation.SOURCE_REFRESH


@pytest.mark.parametrize("character", ["\u2028", "\u0085", "\x0c"])
def test_a_page_is_named_whole_whatever_its_name_holds(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, character: str
) -> None:
    page = f"{TOPIC}/a{character}b.md"
    monkeypatch.setattr("test_source_ingest_rework.CONTESTED", page)

    suggestion_id = _refused_for_a_conflict(template_vault)

    assert _reopened(template_vault, suggestion_id).pages_to_write_again == (page,)


def test_a_resolution_git_remembers_does_not_stand_in_for_the_wikis_version(
    template_vault: Path,
) -> None:
    run_git(template_vault, "config", "rerere.enabled", "true")
    run_git(template_vault, "config", "rerere.autoupdate", "true")
    suggestion_id = _refused_for_a_conflict(template_vault)
    with pytest.raises(RuntimeError, match="merge"):
        run_git(template_vault, "merge", "-q", quarantine_branch_name(TOPIC, suggestion_id))
    _commit(template_vault, "by hand", {CONTESTED: "hand resolution: the source's words\n"})
    run_git(template_vault, "reset", "-q", "--hard", "HEAD~1")

    handle = _reopened(template_vault, suggestion_id)

    page = (_copy(template_vault, suggestion_id) / CONTESTED).read_text(encoding="utf-8")
    assert "the wiki's words" in page
    assert handle.pages_to_write_again == (CONTESTED,)


# ---------------------------------------------------------------------------
# What stands at the copy's path, or in the copy
# ---------------------------------------------------------------------------


def test_a_folder_that_is_no_copy_refuses_the_opening_before_a_branch_is_made(
    template_vault: Path,
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    copy = _copy(template_vault, suggestion_id)
    copy.mkdir(parents=True)
    (copy / "notes.txt").write_text("a person's\n", encoding="utf-8")
    before = _where_the_vault_stands(template_vault)

    for _ in range(2):
        with pytest.raises(KnoticaError, match="not the session's copy") as raised:
            _reopened(template_vault, suggestion_id)
        assert raised.value.code is ErrorCode.GIT_ERROR

    wip = source_ingest.wip_branch_name(TOPIC, suggestion_id)
    assert not VaultVcs(template_vault).branch_exists(wip)
    assert _where_the_vault_stands(template_vault) == before
    shutil.rmtree(copy)
    assert _reopened(template_vault, suggestion_id).pages_to_write_again == (CONTESTED,)


def test_a_copy_that_lost_its_link_to_git_never_moves_the_persons_checkout(
    template_vault: Path,
) -> None:
    """Git run in such a folder answers for the vault around it."""
    suggestion_id = _refused_for_a_conflict(template_vault)
    source_ingest.open_ingest(LocalFSStore(template_vault), template_vault, TOPIC, suggestion_id)
    (_copy(template_vault, suggestion_id) / ".git").unlink()
    before = _where_the_vault_stands(template_vault)

    with pytest.raises(KnoticaError, match="not the session's copy"):
        _reopened(template_vault, suggestion_id)

    assert _where_the_vault_stands(template_vault) == before


def test_a_vault_named_in_another_letter_case_is_still_the_same_vault(
    template_vault: Path,
) -> None:
    same = template_vault.with_name(template_vault.name.swapcase())
    if not same.exists():
        pytest.skip("this disk tells letter cases apart")
    suggestion_id = _refused_for_a_conflict(template_vault)

    assert _reopened(same, suggestion_id).pages_to_write_again == (CONTESTED,)


def test_a_preview_leaves_a_killed_copy_and_the_vaults_own_merge_alone(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    with monkeypatch.context() as patched:
        patched.setattr("knotica.core.vcs.VaultVcs.continue_merge", _raising(_Killed()))
        with pytest.raises(_Killed):
            _reopened(template_vault, suggestion_id)
    with pytest.raises(RuntimeError, match="merge"):
        run_git(template_vault, "merge", "-q", quarantine_branch_name(TOPIC, suggestion_id))

    source_ingest.open_ingest(LocalFSStore(template_vault), template_vault, TOPIC, suggestion_id)

    assert VaultVcs(template_vault).is_merge_in_progress()


def test_a_hook_that_rewrites_a_file_and_refuses_leaves_the_copy_as_it_was_refused(
    template_vault: Path,
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    hook = template_vault / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(
        "#!/bin/sh\n"
        "git diff --cached --name-only --diff-filter=d | while read -r name; do\n"
        '  echo "tidied" >> "$name"\n'
        "done\n"
        "exit 1\n",
        encoding="utf-8",
    )
    hook.chmod(0o755)
    with pytest.raises(KnoticaError):
        _reopened(template_vault, suggestion_id)
    hook.unlink()

    assert _stands_as_refused(template_vault, suggestion_id)
    assert _reopened(template_vault, suggestion_id).pages_to_write_again == (CONTESTED,)


def test_a_merge_a_person_has_in_progress_in_the_copy_is_left_to_them(
    template_vault: Path,
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    source_ingest.open_ingest(LocalFSStore(template_vault), template_vault, TOPIC, suggestion_id)
    copy = _copy(template_vault, suggestion_id)
    with pytest.raises(RuntimeError, match="merge"):
        run_git(copy, "merge", "-q", _tip(template_vault, "HEAD"))
    (copy / CONTESTED).write_text("both, by hand\n", encoding="utf-8")
    run_git(copy, "add", "--", CONTESTED)

    with pytest.raises(KnoticaError, match="merge is in progress") as raised:
        _reopened(template_vault, suggestion_id)

    assert raised.value.code is ErrorCode.GIT_ERROR
    assert VaultVcs(copy).is_merge_in_progress()
    assert (copy / CONTESTED).read_text(encoding="utf-8") == "both, by hand\n"


def test_an_opening_with_nothing_to_bring_in_leaves_the_vaults_own_merge_alone(
    template_vault: Path,
) -> None:
    """The vault's mutation span aborts a merge in progress, so it is taken only to write."""
    suggestion_id = _refused_for_a_conflict(template_vault)
    _reopened(template_vault, suggestion_id)
    with pytest.raises(RuntimeError, match="merge"):
        run_git(template_vault, "merge", "-q", quarantine_branch_name(TOPIC, suggestion_id))

    handle = _reopened(template_vault, suggestion_id)

    assert handle.pages_to_write_again == (CONTESTED,)
    assert VaultVcs(template_vault).is_merge_in_progress()


def test_a_copy_left_by_a_killed_opening_goes_with_the_submission(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    with monkeypatch.context() as patched:
        patched.setattr("knotica.core.vcs.VaultVcs.continue_merge", _raising(_Killed()))
        with pytest.raises(_Killed):
            _reopened(template_vault, suggestion_id)

    _submitted_and_refused_again(template_vault, suggestion_id)

    assert not _copy(template_vault, suggestion_id).exists()
    assert _reopened(template_vault, suggestion_id).pages_to_write_again == (CONTESTED,)


def test_a_first_opening_does_not_ask_which_branch_is_the_default(template_vault: Path) -> None:
    suggestion_id = _approved_suggestion(template_vault, LocalFSStore(template_vault))
    run_git(template_vault, "branch", "-m", "trunk")
    run_git(template_vault, "checkout", "-q", "--detach")

    handle = _reopened(template_vault, suggestion_id)

    assert (handle.state, handle.pages_to_write_again) == ("created", ())


# ---------------------------------------------------------------------------
# A source refused for a conflict more than once
# ---------------------------------------------------------------------------


def _write_the_contested_page(copy: Path) -> None:
    _commit(copy, "write again", {CONTESTED: "# Contested\n\nboth say\n"})


def _leave_the_contested_page(_copy_root: Path) -> None:
    """The client submits without it."""


@pytest.mark.parametrize(
    ("in_round_one", "owed"),
    [(_leave_the_contested_page, (CONTESTED, SECOND)), (_write_the_contested_page, (SECOND,))],
)
def test_a_page_owed_since_an_earlier_round_is_still_named(
    template_vault: Path, in_round_one: Callable[[Path], None], owed: tuple[str, ...]
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    _reopened(template_vault, suggestion_id)
    copy = _copy(template_vault, suggestion_id)
    in_round_one(copy)
    _commit(copy, "a second page", {SECOND: "# Second\n\nthe source's words\n"})
    _commit(template_vault, "a second page", {SECOND: "# Second\n\nthe wiki's words\n"})
    _submitted_and_refused_again(template_vault, suggestion_id)

    assert _reopened(template_vault, suggestion_id).pages_to_write_again == owed


def test_a_page_the_wiki_changed_between_two_rounds_is_not_taken_for_written(
    template_vault: Path,
) -> None:
    suggestion_id = _refused_for_a_conflict(template_vault)
    _reopened(template_vault, suggestion_id)
    copy = _copy(template_vault, suggestion_id)
    _commit(copy, "a second page", {SECOND: "# Second\n\nthe source's words\n"})
    later = {
        SECOND: "# Second\n\nthe wiki's words\n",
        CONTESTED: "# Contested\n\nthe wiki's words, and more of them\n",
    }
    _commit(template_vault, "the wiki moves on", later)
    _submitted_and_refused_again(template_vault, suggestion_id)

    assert _reopened(template_vault, suggestion_id).pages_to_write_again == (CONTESTED, SECOND)


# ---------------------------------------------------------------------------
# Conflicts of names
# ---------------------------------------------------------------------------


def _candidate(vault: Path) -> str:
    ((name, _sha),) = VaultVcs(vault).list_branch_tips("loop/c/")
    return name


def _on_the_candidate(vault: Path, change: Callable[[], object]) -> None:
    run_git(vault, "checkout", "-q", _candidate(vault))
    change()
    run_git(vault, "checkout", "-q", "-")


def test_a_wiki_file_is_never_moved_aside_for_a_folder_of_the_source(
    template_vault: Path,
) -> None:
    """Git would keep the folder, and the wiki's file under a name of git's making."""
    thing = f"{TOPIC}/thing"

    def _both_take_the_name(vault: Path) -> None:
        folder = {f"{thing}/page.md": "# A page\n"}
        _on_the_candidate(vault, lambda: _commit(vault, "a folder", folder))
        _commit(vault, "a file", {thing: "the wiki's file\n"})
        _the_wiki_rewrites(vault)

    suggestion_id = _refused_for_a_conflict(template_vault, _both_take_the_name)

    with pytest.raises(KnoticaError, match="aside") as raised:
        _reopened(template_vault, suggestion_id)

    assert thing in str(raised.value)
    assert _stands_as_refused(template_vault, suggestion_id)


def test_a_name_neither_side_kept_is_not_named(template_vault: Path) -> None:
    """Both renamed one page: its old name holds nothing to write again."""
    old, wikis, sources = (f"{TOPIC}/{name}.md" for name in ("old", "wikis", "sources"))
    _commit(template_vault, "a page", {old: "# A page\n\none\n\ntwo\n\nthree\n"})

    def _renamed(vault: Path, new: str) -> None:
        run_git(vault, "mv", old, new)
        run_git(vault, "commit", "-q", "-m", "a new name")

    def _both_rename(vault: Path) -> None:
        _on_the_candidate(vault, lambda: _renamed(vault, sources))
        _renamed(vault, wikis)
        _the_wiki_rewrites(vault)

    suggestion_id = _refused_for_a_conflict(template_vault, _both_rename)

    handle = _reopened(template_vault, suggestion_id)

    assert (_copy(template_vault, suggestion_id) / wikis).is_file()
    assert handle.pages_to_write_again == tuple(sorted((CONTESTED, sources, wikis)))
