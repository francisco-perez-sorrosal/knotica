"""A claim that git cannot make leaves nothing behind, and one over a merge in flight is refused.

These meet git's own behaviour, not a stub of it: ``git worktree add -b`` leaves the new branch
behind when it fails on the path, so a claim must take that branch back or no later claim of the
item could ever start; and the span every apply runs in heals a merge in progress, so an apply
over a person's merge must refuse before the span rather than lose the merge.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from support.vault import git_status_porcelain, run_git

from knotica.core import branch_namespaces as names
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.session import claim as claim_module
from knotica.core.session.claim import claim
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
ITEM = "g-001"
BRANCH = names.claim_branch(TOPIC, ITEM)
CONFLICTED_PAGE = f"{TOPIC}/contested.md"


def _claim(vault: Path, mode: str = "apply") -> dict[str, object]:
    return claim(LocalFSStore(vault), vault, TOPIC, ITEM, mode=mode)


def _refusal(vault: Path, mode: str = "apply") -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        _claim(vault, mode)
    return refused.value


def _copy_path(vault: Path) -> Path:
    return claim_module._copy_path(vault, TOPIC, ITEM)


def _refs(vault: Path) -> str:
    return run_git(vault, "for-each-ref")


def _stray_folder(vault: Path) -> None:
    folder = _copy_path(vault)
    folder.mkdir(parents=True)
    (folder / "left-over.txt").write_text("a person's file\n", encoding="utf-8")


def _file_where_the_topics_folder_goes(vault: Path) -> None:
    folder = _copy_path(vault).parent
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.write_text("not a folder\n", encoding="utf-8")


def _registered_but_missing_copy(vault: Path) -> None:
    other = VaultVcs(vault).add_worktree(_copy_path(vault), branch="scratch/old-copy")
    shutil.rmtree(other.root)


def _undo(vault: Path) -> None:
    """Put the path right again, as the fix text asks."""
    folder = _copy_path(vault)
    if folder.parent.is_file():
        folder.parent.unlink()
    elif folder.exists():
        shutil.rmtree(folder)
    run_git(vault, "worktree", "prune")


@pytest.mark.parametrize(
    "spoil",
    [_stray_folder, _file_where_the_topics_folder_goes, _registered_but_missing_copy],
    ids=["stray_folder", "file_for_the_topic_folder", "registered_but_missing_copy"],
)
class TestAPathGitCannotMakeTheCopyAt:
    def test_the_claim_is_a_git_error_not_a_claim_held_by_its_own_leftover(
        self, template_vault: Path, spoil: Callable[[Path], None]
    ) -> None:
        spoil(template_vault)

        refused = _refusal(template_vault)

        assert refused.code is ErrorCode.GIT_ERROR
        assert refused.fix.strip()
        assert BRANCH in refused.message or ITEM in refused.message

    def test_no_branch_is_left_behind_by_the_failed_claim(
        self, template_vault: Path, spoil: Callable[[Path], None]
    ) -> None:
        spoil(template_vault)
        before = _refs(template_vault)

        _refusal(template_vault)

        assert _refs(template_vault) == before

    def test_once_the_path_is_right_the_item_can_be_claimed(
        self, template_vault: Path, spoil: Callable[[Path], None]
    ) -> None:
        spoil(template_vault)
        _refusal(template_vault)
        _undo(template_vault)

        answer = _claim(template_vault)

        assert answer["candidate"] == BRANCH
        assert Path(str(answer["copy"])).is_dir()


def _a_merge_in_progress(vault: Path) -> None:
    """A person's merge of another branch, stopped on a conflict in one page."""
    default = VaultVcs(vault).default_branch()
    page = vault / CONFLICTED_PAGE
    page.write_text("base\n", encoding="utf-8")
    run_git(vault, "add", CONFLICTED_PAGE)
    run_git(vault, "commit", "-q", "-m", "add the contested page")
    run_git(vault, "switch", "-q", "-c", "scratch/theirs")
    page.write_text("theirs\n", encoding="utf-8")
    run_git(vault, "commit", "-q", "-am", "theirs")
    run_git(vault, "switch", "-q", default)
    page.write_text("ours\n", encoding="utf-8")
    run_git(vault, "commit", "-q", "-am", "ours")
    with pytest.raises(RuntimeError):
        run_git(vault, "merge", "scratch/theirs")


class TestAMergeInProgressInTheVaultsOwnCheckout:
    def _what_a_person_sees(self, vault: Path) -> tuple[str, str, bool]:
        return (
            git_status_porcelain(vault),
            (vault / CONFLICTED_PAGE).read_text(encoding="utf-8"),
            VaultVcs(vault).is_merge_in_progress(),
        )

    @pytest.mark.parametrize("mode", ["apply", "dry-run"])
    def test_the_claim_is_refused_with_cause_and_fix_in_both_modes(
        self, template_vault: Path, mode: str
    ) -> None:
        _a_merge_in_progress(template_vault)

        refused = _refusal(template_vault, mode)

        assert refused.code is ErrorCode.GIT_ERROR
        assert "merge" in refused.message
        assert "merge" in refused.fix

    @pytest.mark.parametrize("mode", ["apply", "dry-run"])
    def test_the_merge_the_page_and_the_refs_are_as_the_person_left_them(
        self, template_vault: Path, mode: str
    ) -> None:
        _a_merge_in_progress(template_vault)
        before = self._what_a_person_sees(template_vault), _refs(template_vault)
        assert before[0][2] and before[0][0].startswith("UU")

        _refusal(template_vault, mode)

        assert (self._what_a_person_sees(template_vault), _refs(template_vault)) == before
