"""The apply path of ``end``: the one commit, then the claim's ref move, and the window between.

A clean end appends one entry in one commit on the default branch, with the caller's principal and
the operation ``progress-append``, and then does what the outcome says to the claim: publishes its
commits under the published name and removes its copy, removes a claim that holds nothing, or
touches nothing. An unclean exit refuses naming every condition and writes nothing. A fault between
the commit and the move leaves the entry committed and the claim open, so ``end`` can be called
again.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, run_git

from knotica.core import branch_namespaces as names
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.operations.candidate_scope import resolve_candidate_scope
from knotica.core.progress_journal import journal_path
from knotica.core.session import end as end_module
from knotica.core.session.flight import read_flight
from knotica.core.session.work_item import Outcome, UncleanCondition
from knotica.core.transaction import vault_mutation_span
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

from .test_end_decision import (
    ITEM,
    OWNER,
    TOPIC,
    _build,
    _changed_copy,
    _checkout_elsewhere,
    _claimed,
    _commit_in,
    _end,
    _everything_git_holds,
    _guarded_claim,
    _refusal,
    _uncommitted_topic_page,
)

EARLIER = "## 2026-12-15T09:00:00Z | agent/coordinator | Earlier session\n\nA first entry.\n"
LISTED_BRANCHES = "refs/heads"
NOT_WAITING = 0.2
HOLD_AT_MOST = 30


def _apply(vault: Path, **arguments: Any) -> dict[str, Any]:
    return _end(vault, mode="apply", **arguments)


def _branches(vault: Path) -> dict[str, str]:
    """Each local branch with its tip."""
    rows = run_git(
        vault, "for-each-ref", "--format=%(refname:short) %(objectname)", LISTED_BRANCHES
    )
    return {name: tip for name, tip in (row.split() for row in rows.splitlines())}


def _commits_of(vault: Path, branch: str) -> list[str]:
    default = VaultVcs(vault).default_branch()
    return run_git(vault, "rev-list", "--reverse", f"{default}..{branch}").split()


def _seed_a_journal(vault: Path) -> None:
    _commit_in(vault, journal_path(TOPIC), EARLIER)


def _worktrees(vault: Path) -> list[str]:
    return [
        line.removeprefix("worktree ")
        for line in run_git(vault, "worktree", "list", "--porcelain").splitlines()
        if line.startswith("worktree ")
    ]


class TestPublishingAClaimWithCommits:
    def test_it_makes_one_commit_on_the_default_branch_with_the_principal_and_the_operation(
        self, template_vault: Path
    ) -> None:
        _seed_a_journal(template_vault)
        _claimed(template_vault, commits=3)
        before = git_commit_count(template_vault)

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert git_commit_count(template_vault) == before + 1
        assert answer["commit"] == git_head_sha(template_vault)
        recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))
        assert recorded is not None
        assert recorded.principal == OWNER
        assert recorded.operation is TransactionOperation.PROGRESS_APPEND

    def test_it_changes_only_the_journal_and_the_operation_log_and_keeps_every_byte_before_the_entry(
        self, template_vault: Path
    ) -> None:
        _seed_a_journal(template_vault)
        _claimed(template_vault, commits=1)

        _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH, title="Closed it")

        changed = run_git(template_vault, "diff", "--name-only", "HEAD~1", "HEAD").split()
        assert sorted(changed) == sorted([journal_path(TOPIC), "log.md"])
        stored = (template_vault / journal_path(TOPIC)).read_text(encoding="utf-8")
        assert stored.startswith(EARLIER) and "Closed it" in stored

    def test_the_claim_becomes_published_work_with_its_commits_unchanged(
        self, template_vault: Path
    ) -> None:
        branch, _ = _claimed(template_vault, commits=3)
        tip = _branches(template_vault)[branch]
        commits = _commits_of(template_vault, branch)

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        published = names.published_branch(TOPIC, ITEM, tip)
        assert answer["claim"] == {
            "result": "published",
            "work_item": ITEM,
            "candidate": branch,
            "commits": 3,
            "published_branch": published,
        }
        assert branch not in _branches(template_vault)
        assert _branches(template_vault)[published] == tip
        assert _commits_of(template_vault, published) == commits

    def test_the_copy_is_removed_and_the_vaults_own_checkout_is_left_clean_on_the_default_branch(
        self, template_vault: Path
    ) -> None:
        _, copy = _claimed(template_vault, commits=1)
        default = VaultVcs(template_vault).default_branch()

        _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert not copy.exists()
        assert str(copy) not in _worktrees(template_vault)
        assert VaultVcs(template_vault).current_branch() == default
        assert run_git(template_vault, "status", "--porcelain") == ""

    def test_no_other_branch_moves(self, template_vault: Path) -> None:
        run_git(template_vault, "branch", "an-unrelated-branch")
        branch, _ = _claimed(template_vault, commits=2)
        default = VaultVcs(template_vault).default_branch()
        before = _branches(template_vault)

        _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        after = _branches(template_vault)
        published = names.published_branch(TOPIC, ITEM, before[branch])
        assert set(after) == (set(before) - {branch}) | {published}
        assert {name for name in set(after) & set(before) if after[name] != before[name]} == {
            default
        }

    def test_the_old_handle_takes_no_more_writes(self, template_vault: Path) -> None:
        branch, _ = _claimed(template_vault, commits=1)

        _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        with pytest.raises(KnoticaError) as refused:
            resolve_candidate_scope(
                LocalFSStore(template_vault), template_vault, branch, topic=TOPIC
            )
        assert refused.value.code is ErrorCode.SUGGESTION_NOT_FOUND

    def test_the_answer_is_the_dry_runs_with_the_commit_made(self, template_vault: Path) -> None:
        _claimed(template_vault, commits=1)
        asked = _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        done = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        for key in ("topic", "unclean", "entry", "claim", "notes"):
            assert done[key] == asked[key]
        assert (done["mode"], done["committed"]) == ("apply", True)
        assert done["commit"] == git_head_sha(template_vault)


class TestPublishingAClaimThatHoldsNothing:
    def test_the_claim_and_its_copy_are_removed_and_nothing_is_published(
        self, template_vault: Path
    ) -> None:
        branch, copy = _claimed(template_vault)
        before = git_commit_count(template_vault)

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert answer["claim"] == {
            "result": "removed",
            "work_item": ITEM,
            "candidate": branch,
            "commits": 0,
        }
        assert git_commit_count(template_vault) == before + 1
        assert not copy.exists() and branch not in _branches(template_vault)
        assert [name for name in _branches(template_vault) if name.startswith("loop/")] == []


class TestKeepingAClaimOpen:
    def test_the_branch_the_commits_and_the_copy_are_exactly_as_they_were(
        self, template_vault: Path
    ) -> None:
        branch, copy = _claimed(template_vault, commits=2)
        default = VaultVcs(template_vault).default_branch()
        before = _branches(template_vault)
        worktrees = _worktrees(template_vault)

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)

        after = _branches(template_vault)
        assert set(after) == set(before)
        assert {name for name in after if after[name] != before[name]} == {default}
        assert copy.is_dir() and _worktrees(template_vault) == worktrees
        assert answer["claim"] == {
            "result": "kept_open",
            "work_item": ITEM,
            "candidate": branch,
            "commits": 2,
        }
        assert answer["entry"]["work_item"] == ITEM

    def test_a_claim_holding_nothing_stays_open_too(self, template_vault: Path) -> None:
        branch, copy = _claimed(template_vault)

        _apply(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)

        assert branch in _branches(template_vault) and copy.is_dir()

    def test_the_claim_is_still_open_work_and_a_later_end_publishes_it(
        self, template_vault: Path
    ) -> None:
        branch, _ = _claimed(template_vault, commits=1)
        _apply(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)
        flight = read_flight(VaultVcs(template_vault), TOPIC)
        assert [claim.branch for claim in flight.open_claims.items] == [branch]

        later = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH, title="Second session")

        assert later["claim"]["result"] == "published"
        assert branch not in _branches(template_vault)

    def test_a_guarded_file_is_a_note_and_the_end_goes_on(self, template_vault: Path) -> None:
        branch, _ = _guarded_claim(template_vault)
        tip = _branches(template_vault)[branch]

        answer = _apply(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)

        assert answer["unclean"] == [] and answer["committed"] is True
        assert [note["note"] for note in answer["notes"]] == ["merge_guarded_files"]
        assert _branches(template_vault)[branch] == tip


class TestEndingWithNoClaim:
    @pytest.mark.parametrize("item", ["", "a-name-nobody-claimed"])
    def test_one_commit_lands_and_no_branch_moves_but_the_default(
        self, item: str, template_vault: Path
    ) -> None:
        _claimed(template_vault, "another-item", commits=1)
        default = VaultVcs(template_vault).default_branch()
        before, commits = _branches(template_vault), git_commit_count(template_vault)

        answer = _apply(template_vault, item=item)

        after = _branches(template_vault)
        assert set(after) == set(before)
        assert {name for name in after if after[name] != before[name]} == {default}
        assert git_commit_count(template_vault) == commits + 1
        assert answer["claim"] == {"result": "none"}


@pytest.mark.parametrize(
    ("condition", "outcome"),
    [(number, Outcome.PUBLISH) for number in range(1, 6)]
    + [(number, Outcome.KEEP_OPEN) for number in range(1, 5)],
)
class TestAnUncleanExitIsRefusedWritingNothing:
    def test_the_refusal_names_the_condition_and_its_fix(
        self, condition: int, outcome: Outcome, template_vault: Path
    ) -> None:
        _build(template_vault, condition)
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, item=ITEM, outcome=outcome, mode="apply")

        assert refused.code is ErrorCode.UNCLEAN_EXIT
        assert f"`{list(UncleanCondition)[condition - 1].value}`:" in refused.message
        assert refused.fix.strip().startswith("1.") and "Nothing was written" in refused.fix
        assert _everything_git_holds(template_vault) == before


class TestUncleanExitDetails:
    def test_three_conditions_at_once_are_all_named_with_their_fixes_in_order(
        self, template_vault: Path
    ) -> None:
        _guarded_claim(template_vault)
        _uncommitted_topic_page(template_vault)
        _checkout_elsewhere(template_vault)

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.code is ErrorCode.UNCLEAN_EXIT
        named = [
            refused.message.index(f"`{one}`:")
            for one in ("off_default_branch", "uncommitted_changes", "merge_guarded_files")
        ]
        assert named == sorted(named) and "3 conditions" in refused.message
        assert all(f"{number}. " in refused.fix for number in (1, 2, 3))

    def test_a_merge_in_progress_is_refused_and_left_for_its_owner_to_finish(
        self, template_vault: Path
    ) -> None:
        _build(template_vault, 2)
        assert VaultVcs(template_vault).is_merge_in_progress()

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN, mode="apply")

        assert refused.code is ErrorCode.UNCLEAN_EXIT
        assert VaultVcs(template_vault).is_merge_in_progress()

    def test_a_condition_that_arises_before_the_lock_is_taken_is_refused_under_it(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _claimed(template_vault, commits=1)
        real = vault_mutation_span

        def span_after_a_change(vault: Path) -> Any:
            _uncommitted_topic_page(template_vault)
            return real(vault)

        monkeypatch.setattr(end_module, "vault_mutation_span", span_after_a_change)
        before = git_commit_count(template_vault)

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert (
            refused.code is ErrorCode.UNCLEAN_EXIT and "`uncommitted_changes`:" in refused.message
        )
        assert git_commit_count(template_vault) == before
        assert not (template_vault / journal_path(TOPIC)).exists()

    def test_a_claim_ended_meanwhile_is_refused_under_the_lock_as_having_no_open_claim(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch, copy = _claimed(template_vault)
        real = vault_mutation_span

        def span_after_another_session_ended_the_claim(vault: Path) -> Any:
            VaultVcs(template_vault).remove_worktree(copy)
            VaultVcs(template_vault).delete_branch(branch)
            return real(vault)

        monkeypatch.setattr(
            end_module, "vault_mutation_span", span_after_another_session_ended_the_claim
        )
        before = git_commit_count(template_vault)

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.code is ErrorCode.INVALID_ARGUMENT and "no open claim" in refused.message
        assert git_commit_count(template_vault) == before


@pytest.fixture
def lock_held_by_another_session(template_vault: Path) -> Iterator[None]:
    ready, release = threading.Event(), threading.Event()

    def hold() -> None:
        with vault_mutation_span(template_vault):
            ready.set()
            release.wait(HOLD_AT_MOST)

    holder = threading.Thread(target=hold)
    holder.start()
    assert ready.wait(HOLD_AT_MOST)
    try:
        yield
    finally:
        release.set()
        holder.join()


class TestALockHeldPastItsWait:
    def test_the_apply_answers_lock_busy_and_writes_nothing(
        self,
        template_vault: Path,
        lock_held_by_another_session: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            end_module,
            "vault_mutation_span",
            partial(vault_mutation_span, lock_timeout=NOT_WAITING),
        )
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, mode="apply")

        assert refused.code is ErrorCode.LOCK_BUSY
        assert _everything_git_holds(template_vault) == before


class TestTheOrderOfTheMoves:
    def test_the_entry_is_committed_first_then_the_copy_is_removed_then_the_branch_moves(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _claimed(template_vault, commits=1)
        steps: list[tuple[str, int]] = []
        for name in ("remove_worktree", "publish_branch"):
            real = getattr(VaultVcs, name)

            def spy(self: VaultVcs, *arguments: Any, _name: str = name, _real: Any = real) -> Any:
                steps.append((_name, git_commit_count(template_vault)))
                return _real(self, *arguments)

            monkeypatch.setattr(VaultVcs, name, spy)
        before = git_commit_count(template_vault)

        _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert steps == [("remove_worktree", before + 1), ("publish_branch", before + 1)]


class TestAFaultBetweenTheCommitAndTheMove:
    @staticmethod
    def _fail(monkeypatch: pytest.MonkeyPatch, method: str) -> None:
        def broken(self: VaultVcs, *arguments: Any, **keywords: Any) -> None:
            raise GitError("an injected fault")

        monkeypatch.setattr(VaultVcs, method, broken)

    def test_a_failed_removal_of_the_copy_leaves_the_entry_and_the_whole_claim(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch, copy = _claimed(template_vault, commits=2)
        tip, before = _branches(template_vault)[branch], git_commit_count(template_vault)
        self._fail(monkeypatch, "remove_worktree")

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.code is ErrorCode.GIT_ERROR
        assert branch in refused.message and "still open" in refused.message
        assert git_commit_count(template_vault) == before + 1
        assert _branches(template_vault)[branch] == tip and copy.is_dir()
        flight = read_flight(VaultVcs(template_vault), TOPIC)
        assert [claim.branch for claim in flight.open_claims.items] == [branch]

    def test_a_failed_move_after_the_copy_is_gone_leaves_the_entry_and_the_open_branch(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch, copy = _claimed(template_vault, commits=2)
        before = git_commit_count(template_vault)
        self._fail(monkeypatch, "publish_branch")

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.code is ErrorCode.GIT_ERROR and "an injected fault" in refused.message
        assert git_commit_count(template_vault) == before + 1
        assert branch in _branches(template_vault) and not copy.exists()
        flight = read_flight(VaultVcs(template_vault), TOPIC)
        assert [claim.branch for claim in flight.open_claims.items] == [branch]

    def test_calling_end_again_finishes_the_publication(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch, _ = _claimed(template_vault, commits=2)
        with monkeypatch.context() as broken:
            self._fail(broken, "publish_branch")
            _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        again = _apply(template_vault, item=ITEM, outcome=Outcome.PUBLISH, title="Second try")

        assert again["claim"]["result"] == "published"
        assert branch not in _branches(template_vault)
        assert again["claim"]["published_branch"] in _branches(template_vault)

    def test_a_failed_entry_moves_nothing(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch, copy = _claimed(template_vault, commits=1)

        def refuse(*arguments: Any, **keywords: Any) -> dict[str, Any]:
            raise KnoticaError(ErrorCode.GIT_ERROR, "the commit failed")

        monkeypatch.setattr(end_module, "append_progress", refuse)
        before = _branches(template_vault)

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH, mode="apply")

        assert refused.message == "the commit failed"
        assert _branches(template_vault) == before and copy.is_dir()


@pytest.mark.parametrize("outcome", list(Outcome))
def test_a_claim_changed_in_its_copy_is_refused_for_each_outcome(
    outcome: Outcome, template_vault: Path
) -> None:
    _, copy = _claimed(template_vault, commits=1)
    _changed_copy(copy)

    refused = _refusal(template_vault, item=ITEM, outcome=outcome, mode="apply")

    assert "`claim_uncommitted`:" in refused.message
