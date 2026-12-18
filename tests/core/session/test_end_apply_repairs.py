"""``end`` where a person has been before it: a claim's copy deleted by hand, and a lock held past its wait.

Git still registers a copy whose folder was deleted (it is prunable), and refuses to delete or
usefully rename a branch a registration holds. ``end`` drops that registration with the rest of the
claim's move, so the call that follows a deletion by hand finishes instead of failing each time.
A lock held past its wait is the answer before any condition is judged: no condition is reported.
"""

from __future__ import annotations

import shutil
from functools import partial
from pathlib import Path

import pytest
from support.vault import git_commit_count

from knotica.core.errors import ErrorCode
from knotica.core.session import end as end_module
from knotica.core.session.work_item import Outcome
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import VaultVcs

from .test_end_apply import (
    NOT_WAITING,
    _apply,
    _branches,
    _commits_of,
    _worktrees,
    lock_held_by_another_session,  # noqa: F401 -- a fixture, used by name
)
from .test_end_decision import (
    ITEM,
    TOPIC,
    _claimed,
    _end,
    _merge_in_progress,
    _everything_git_holds,
    _refusal,
    _uncommitted_topic_page,
)


def _deleted_by_hand(copy: Path) -> None:
    shutil.rmtree(copy)


def _registered_for(vault: Path, branch: str) -> list[str]:
    return [
        entry["path"] for entry in VaultVcs(vault).list_worktrees() if entry["branch"] == branch
    ]


class TestAClaimWhoseCopyWasDeletedByHand:
    def test_a_claim_holding_nothing_is_removed_with_its_registration(
        self, template_vault: Path
    ) -> None:
        branch, copy = _claimed(template_vault)
        _deleted_by_hand(copy)

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert answer["claim"]["result"] == "removed"
        assert branch not in _branches(template_vault)
        assert len(_worktrees(template_vault)) == 1
        assert [name for name in _branches(template_vault) if name.startswith("loop/")] == []

    def test_a_claim_with_commits_is_published_free_of_the_registration(
        self, template_vault: Path
    ) -> None:
        branch, copy = _claimed(template_vault, commits=2)
        commits = _commits_of(template_vault, branch)
        _deleted_by_hand(copy)

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        published = answer["claim"]["published_branch"]
        assert _commits_of(template_vault, published) == commits
        assert branch not in _branches(template_vault)
        assert _registered_for(template_vault, published) == []
        assert len(_worktrees(template_vault)) == 1
        VaultVcs(template_vault).delete_branch(published)

    def test_the_dry_run_changes_nothing_git_holds(self, template_vault: Path) -> None:
        _, copy = _claimed(template_vault, commits=1)
        _deleted_by_hand(copy)
        before = _everything_git_holds(template_vault)

        answer = _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert answer["claim"]["result"] == "published" and answer["unclean"] == []
        assert _everything_git_holds(template_vault) == before

    def test_keeping_it_open_moves_no_ref_and_leaves_the_registration(
        self, template_vault: Path
    ) -> None:
        branch, copy = _claimed(template_vault, commits=1)
        _deleted_by_hand(copy)
        tip = _branches(template_vault)[branch]

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)

        assert answer["claim"]["result"] == "kept_open"
        assert _branches(template_vault)[branch] == tip
        assert len(_registered_for(template_vault, branch)) == 1


class TestALockHeldPastItsWaitIsAnsweredBeforeAnyCondition:
    @pytest.fixture(autouse=True)
    def _a_short_wait(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            end_module,
            "vault_mutation_span",
            partial(vault_mutation_span, lock_timeout=NOT_WAITING),
        )

    def test_a_condition_that_holds_is_not_reported(
        self,
        template_vault: Path,
        lock_held_by_another_session: None,  # noqa: F811 -- the fixture, by name
    ) -> None:
        _uncommitted_topic_page(template_vault)
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, mode="apply")

        assert refused.code is ErrorCode.LOCK_BUSY
        assert "uncommitted_changes" not in refused.message
        assert _everything_git_holds(template_vault) == before

    def test_an_unclean_claim_is_not_reported_either(
        self, template_vault: Path, request: pytest.FixtureRequest
    ) -> None:
        _claimed(template_vault, commits=1)
        _uncommitted_topic_page(template_vault)
        request.getfixturevalue("lock_held_by_another_session")
        before = git_commit_count(template_vault)

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.code is ErrorCode.LOCK_BUSY
        assert git_commit_count(template_vault) == before

    def test_a_wrong_pairing_is_still_an_argument_refusal(
        self,
        template_vault: Path,
        lock_held_by_another_session: None,  # noqa: F811 -- the fixture, by name
    ) -> None:
        refused = _refusal(template_vault, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.code is ErrorCode.INVALID_ARGUMENT

    def test_a_merge_in_progress_is_still_the_one_condition_reported_and_is_left_alone(
        self,
        template_vault: Path,
        lock_held_by_another_session: None,  # noqa: F811 -- the fixture, by name
    ) -> None:
        # Entering the span heals (aborts) a merge, so this one look cannot wait for the lock.
        _merge_in_progress(template_vault)

        refused = _refusal(template_vault, mode="apply")

        assert refused.code is ErrorCode.UNCLEAN_EXIT
        assert VaultVcs(template_vault).is_merge_in_progress()

    def test_a_free_lock_still_reports_the_condition(self, template_vault: Path) -> None:
        _uncommitted_topic_page(template_vault)

        refused = _refusal(template_vault, mode="apply")

        assert refused.code is ErrorCode.UNCLEAN_EXIT
        assert TOPIC in refused.message
