"""What the work gate does when it cannot merge or cannot act: a content conflict, a vault off
its default branch, a switched-off topic. Each answers without wreckage and without a model.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_work_gate import (
    BASELINE,
    HARNESS,
    NOT_WORSE,
    THE_SCHEDULED_LOOP,
    TOPIC,
    WORSE,
    _fails,
    _first_parent_since,
    _gate,
    _is_merge,
    _judge,
    _loop_pass,
    _loop_picks_next,
    _publish,
    _stand_in,
    _tip,
)

from knotica.core.goals.record import goals_path
from knotica.core.branch_namespaces import published_branch, refused_branch
from knotica.core.candidate_gate import belongs_to_another_topic, next_candidate, poll_once
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopDecision
from knotica.core.operations.create_topic import create_topic
from knotica.core.loop_state import LoopStage, read_loop_state, write_loop_state
from knotica.core.work_gate import handle_work_eval_failure
from knotica.store import LocalFSStore
from support.autonomy import switch_topic_on
from support.bound import LoopRunner, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

PERSON_BRANCH = "a-persons-branch"
OTHER_TOPIC = "robotics"
EARLIER_TOPIC = "acoustics"


def _commit_a_conflicting_page(vault: Path, item: str) -> None:
    """A person's page on the default branch, at the path the published item also wrote."""
    page = vault / TOPIC / f"{item}-0.md"
    page.write_text("# written on the default branch\n", encoding="utf-8")
    run_git(vault, "add", "--", str(page.relative_to(vault)))
    run_git(vault, "commit", "-q", "-m", "a person's page")


def test_a_conflict_is_recorded_as_the_verdict_and_the_queue_moves_on_to_the_next_item(
    template_vault: Path,
) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    contested, _ = _publish(template_vault, "contested", commits=1)
    later, _ = _publish(template_vault, "later", commits=1)
    kept = refused_branch(TOPIC, "contested", _tip(template_vault, contested))
    _commit_a_conflicting_page(template_vault, "contested")

    result = _loop_pass(runner, template_vault, contested)

    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert result.decision is LoopDecision.fail
    assert (recorded.stage, recorded.last_decision) == (LoopStage.failed, LoopDecision.fail)
    assert recorded.last_error is not None and "merge_conflicted" in recorded.last_error
    assert recorded.candidate_branch is None and contested not in recorded.cursors
    assert VaultVcs(template_vault).branch_exists(kept)
    assert _loop_picks_next(runner, template_vault) == (later, _tip(template_vault, later))
    assert len(asked) == 1


def test_work_that_shares_no_history_with_the_wiki_is_refused_as_a_conflict_and_kept(
    template_vault: Path,
) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    published, _ = _publish(template_vault, "an-orphan", commits=1)
    alone = run_git(
        template_vault, "commit-tree", f"{published}^{{tree}}", "-m", "a history of its own"
    ).strip()
    branch = published_branch(TOPIC, "an-orphan", alone)
    run_git(template_vault, "branch", "-D", published)
    run_git(template_vault, "branch", branch, alone)

    result = _loop_pass(runner, template_vault, branch)

    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert result.decision is LoopDecision.fail
    assert "merge_conflicted" in result.message and "shares no history" in result.message
    assert recorded.last_error is not None and "merge_conflicted" in recorded.last_error
    assert _tip(template_vault, refused_branch(TOPIC, "an-orphan", alone)) == alone
    assert poll_once(runner).acted is False
    assert len(asked) == 1


def test_a_merge_commit_git_will_not_make_is_no_conflict_and_the_work_waits(
    template_vault: Path, tmp_path: Path
) -> None:
    """A clean merge whose commit a hook refuses: nothing is known against the work."""
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    hook = tmp_path / "hooks" / "pre-commit"
    hook.parent.mkdir()
    hook.write_text('#!/bin/sh\n! test -f "$(git rev-parse --git-path MERGE_HEAD)"\n')
    hook.chmod(0o755)
    run_git(template_vault, "config", "core.hooksPath", str(hook.parent))

    with pytest.raises(KnoticaError) as waits:
        _judge(runner, template_vault, branch)

    assert waits.value.code is ErrorCode.GIT_ERROR
    assert "still pending" in waits.value.message
    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded.last_error is not None and "was not made" in recorded.last_error
    vcs = VaultVcs(template_vault)
    assert vcs.branch_exists(branch)
    assert vcs.list_branch_tips("work/refused/") == []
    assert vcs.is_merge_in_progress() is False


def test_a_vault_off_its_default_branch_merges_nothing_and_moves_no_checkout(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    vcs = VaultVcs(template_vault)
    default = vcs.default_branch()
    run_git(template_vault, "checkout", "-q", "-b", PERSON_BRANCH, default)
    before = _tip(template_vault, default)

    with pytest.raises(KnoticaError) as refused:
        _judge(runner, template_vault, branch)

    assert refused.value.code is ErrorCode.GIT_ERROR
    assert vcs.current_branch() == PERSON_BRANCH
    assert _tip(template_vault, default) == before
    assert vcs.branch_exists(branch)
    assert [
        c for c in _first_parent_since(template_vault, before) if _is_merge(template_vault, c)
    ] == []


def test_a_vault_off_its_default_branch_keeps_worse_work_where_it_is(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    vcs = VaultVcs(template_vault)
    run_git(template_vault, "checkout", "-q", "-b", PERSON_BRANCH, vcs.default_branch())

    with pytest.raises(KnoticaError) as refused:
        _judge(runner, template_vault, branch)

    assert refused.value.code is ErrorCode.GIT_ERROR
    assert vcs.current_branch() == PERSON_BRANCH
    assert vcs.branch_exists(branch)


def test_the_candidates_own_switch_is_checked_when_the_runner_acts_for_another_topic(
    template_vault: Path,
) -> None:
    """The mutation span checks the runner's topic; the work's topic has a switch of its own."""
    switch_topic_on(template_vault, TOPIC)
    runner, _ = _gate(template_vault, NOT_WORSE, principal=THE_SCHEDULED_LOOP, evaluate=_fails)
    tip = _tip(template_vault, _publish(template_vault, "three-pages")[0])
    create_topic(
        LocalFSStore(template_vault), template_vault, OTHER_TOPIC, principal=TEST_PRINCIPAL
    )
    branch = published_branch(OTHER_TOPIC, "three-pages", tip)
    run_git(template_vault, "branch", branch, tip)
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)

    with pytest.raises(KnoticaError) as refused:
        handle_work_eval_failure(runner, state, branch, tip, RuntimeError("it failed"))

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert VaultVcs(template_vault).branch_exists(branch)


# --- whose published work a runner judges, and when ----------------------------------------------


def _runner_of(vault: Path, topic: str, scalar: float, *, push_remote: str | None = None):
    """A person-frozen baseline and a runner for ``topic`` over the stand-in evaluation, with
    the refs the evaluation is asked."""
    asked: list[str | None] = []
    evaluate = _stand_in(scalar, asked)
    LoopRunner(vault, topic, evaluate=evaluate, principal=TEST_PRINCIPAL).set_baseline(
        BASELINE, harness_version=HARNESS
    )
    runner = LoopRunner(
        vault,
        topic,
        evaluate=evaluate,
        branch_prefix="loop/c/",
        principal=TEST_PRINCIPAL,
        push_remote=push_remote,
    )
    return runner, asked


def _with_topic(vault: Path, topic: str) -> None:
    create_topic(LocalFSStore(vault), vault, topic, principal=TEST_PRINCIPAL)


def _everything_written(vault: Path) -> tuple[str, str]:
    """The commit count of every branch and every branch's tip: unchanged when nothing wrote."""
    return (
        run_git(vault, "rev-list", "--all", "--count"),
        run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
    )


def _the_published_work_of_another_topic(vault: Path, topic: str, item: str) -> str:
    own, _ = _publish(vault, item, commits=1)
    branch = published_branch(topic, item, _tip(vault, own))
    run_git(vault, "branch", "-m", own, branch)
    return branch


def test_a_pass_of_another_topics_runner_asks_no_evaluation_and_writes_nothing(
    template_vault: Path,
) -> None:
    _with_topic(template_vault, OTHER_TOPIC)
    other, other_asked = _runner_of(template_vault, OTHER_TOPIC, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    written = _everything_written(template_vault)

    answered = poll_once(other)

    assert answered.acted is False
    assert other_asked == []
    assert _everything_written(template_vault) == written
    assert VaultVcs(template_vault).branch_exists(branch)


def test_published_work_is_then_judged_by_the_runner_of_its_own_topic(
    template_vault: Path,
) -> None:
    _with_topic(template_vault, OTHER_TOPIC)
    other, _ = _runner_of(template_vault, OTHER_TOPIC, NOT_WORSE)
    runner, asked = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    tip = _tip(template_vault, branch)
    poll_once(other)

    answered = poll_once(runner)

    assert (answered.acted, answered.decision, answered.branch) == (
        True,
        LoopDecision.pass_,
        branch,
    )
    assert asked == [tip]
    assert not VaultVcs(template_vault).branch_exists(branch)


def test_the_scan_goes_on_past_another_topics_work_to_the_runners_own(
    template_vault: Path,
) -> None:
    _with_topic(template_vault, EARLIER_TOPIC)
    runner, asked = _gate(template_vault, NOT_WORSE)
    foreign = _the_published_work_of_another_topic(template_vault, EARLIER_TOPIC, "earlier")
    own, _ = _publish(template_vault, "three-pages")
    own_tip = _tip(template_vault, own)
    assert foreign < own

    answered = poll_once(runner)

    assert (answered.decision, answered.branch) == (LoopDecision.pass_, own)
    assert asked == [own_tip]
    assert VaultVcs(template_vault).branch_exists(foreign)


def test_a_vault_on_a_persons_branch_has_its_work_wait_and_nothing_written(
    template_vault: Path,
) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    vcs = VaultVcs(template_vault)
    run_git(template_vault, "checkout", "-q", "-b", PERSON_BRANCH, vcs.default_branch())
    written = _everything_written(template_vault)

    answered = poll_once(runner)

    assert answered.acted is False
    assert "default branch" in answered.message
    assert "already been gated" not in answered.message
    assert asked == []
    assert _everything_written(template_vault) == written
    assert vcs.current_branch() == PERSON_BRANCH
    assert vcs.branch_exists(branch)


def test_the_next_pass_after_the_checkout_returns_judges_the_work_that_waited(
    template_vault: Path,
) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    tip = _tip(template_vault, branch)
    vcs = VaultVcs(template_vault)
    run_git(template_vault, "checkout", "-q", "-b", PERSON_BRANCH, vcs.default_branch())
    poll_once(runner)
    run_git(template_vault, "checkout", "-q", vcs.default_branch())

    answered = poll_once(runner)

    assert (answered.acted, answered.decision, answered.branch) == (
        True,
        LoopDecision.pass_,
        branch,
    )
    assert asked == [tip]


def test_a_detached_checkout_waits_for_the_default_branch_as_a_persons_branch_does(
    template_vault: Path,
) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    _publish(template_vault, "three-pages")
    run_git(template_vault, "checkout", "-q", "--detach")

    answered = poll_once(runner)

    assert answered.acted is False and "default branch" in answered.message
    assert asked == []


def test_another_topics_work_is_not_reported_as_waiting_for_this_vault_or_as_gated(
    template_vault: Path,
) -> None:
    _with_topic(template_vault, OTHER_TOPIC)
    other, _ = _runner_of(template_vault, OTHER_TOPIC, NOT_WORSE)
    _publish(template_vault, "three-pages")

    answered = poll_once(other)

    assert answered.acted is False
    assert answered.message == "no pending loop branches"


@pytest.mark.parametrize(
    "branch",
    [
        f"loop/c/{TOPIC}/source-abcd1234",
        f"loop/c/{TOPIC}/a-prompt-change",
        f"loop/c/{OTHER_TOPIC}/a-prompt-change",
    ],
    ids=["a source", "a prompt", "a prompt naming no topic of the vault"],
)
def test_other_kinds_are_listed_as_before(template_vault: Path, branch: str) -> None:
    """The scan reads names alone; a tick off the default branch declines before it."""
    runner, _ = _gate(template_vault, NOT_WORSE)
    tip = _tip(template_vault, VaultVcs(template_vault).default_branch())
    run_git(template_vault, "branch", branch, tip)

    assert next_candidate(runner, read_loop_state(LocalFSStore(template_vault), TOPIC)) == (
        branch,
        tip,
    )


def _a_remote_the_vault_pushes_to(vault: Path, where: Path) -> None:
    run_git(where.parent, "init", "-q", "--bare", str(where))
    run_git(vault, "remote", "add", "origin", str(where))


def test_a_pass_pushes_the_default_branch_alone_when_the_runner_has_a_push_remote(
    template_vault: Path, tmp_path: Path
) -> None:
    remote = tmp_path / "remote.git"
    _a_remote_the_vault_pushes_to(template_vault, remote)
    runner, _ = _runner_of(template_vault, TOPIC, NOT_WORSE, push_remote="origin")
    _publish(template_vault, "three-pages")
    default = VaultVcs(template_vault).default_branch()

    poll_once(runner)

    assert run_git(remote, "rev-parse", default) == run_git(template_vault, "rev-parse", default)
    assert run_git(remote, "for-each-ref", "--format=%(refname:short)").split() == [default]


def test_a_pass_pushes_nothing_when_the_runner_has_no_push_remote(
    template_vault: Path, tmp_path: Path
) -> None:
    remote = tmp_path / "remote.git"
    _a_remote_the_vault_pushes_to(template_vault, remote)
    runner, _ = _runner_of(template_vault, TOPIC, NOT_WORSE)
    _publish(template_vault, "three-pages")

    poll_once(runner)

    assert run_git(remote, "for-each-ref").strip() == ""


def test_a_refusal_pushes_nothing(template_vault: Path, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    _a_remote_the_vault_pushes_to(template_vault, remote)
    runner, _ = _runner_of(template_vault, TOPIC, WORSE, push_remote="origin")
    _publish(template_vault, "three-pages")

    answered = poll_once(runner)

    assert answered.decision is LoopDecision.fail
    assert run_git(remote, "for-each-ref").strip() == ""


@pytest.mark.parametrize(
    ("topic", "another_topics"),
    [(TOPIC, False), (OTHER_TOPIC, True)],
    ids=["its own", "another's"],
)
def test_published_work_is_a_runners_to_judge_by_its_topic(
    template_vault: Path, topic: str, another_topics: bool
) -> None:
    """By name alone; the checkout is the tick's entry guard's to answer, for every kind."""
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch = published_branch(topic, "three-pages", _tip(template_vault, "HEAD"))

    assert belongs_to_another_topic(runner, branch) is another_topics


def test_a_scheduled_loop_passes_over_work_of_a_topic_switched_off_without_an_error(
    template_vault: Path,
) -> None:
    """The work's switch is the work's topic's: another topic's runner is not refused by it."""
    _with_topic(template_vault, OTHER_TOPIC)
    switch_topic_on(template_vault, TOPIC)
    runner, asked = _runner_of(template_vault, OTHER_TOPIC, NOT_WORSE)
    scheduled = LoopRunner(
        template_vault,
        OTHER_TOPIC,
        evaluate=_stand_in(NOT_WORSE, asked),
        branch_prefix="loop/c/",
        principal=THE_SCHEDULED_LOOP,
    )
    _publish(template_vault, "three-pages")
    written = _everything_written(template_vault)

    answered = poll_once(scheduled)

    assert answered.acted is False
    assert asked == []
    assert _everything_written(template_vault) == written


def test_work_the_guard_refuses_pushes_nothing(template_vault: Path, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    _a_remote_the_vault_pushes_to(template_vault, remote)
    runner, _ = _runner_of(template_vault, TOPIC, NOT_WORSE, push_remote="origin")
    _publish(template_vault, "goal-edit", also=goals_path(TOPIC))

    answered = poll_once(runner)

    assert answered.decision is LoopDecision.fail
    assert run_git(remote, "for-each-ref").strip() == ""


def test_a_vault_with_no_candidate_at_all_still_reads_as_plain_idle(template_vault: Path) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)

    assert poll_once(runner).message == "no pending loop branches"


def test_another_topics_work_beside_a_gated_candidate_leaves_the_idle_reason_as_it_was(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    store = LocalFSStore(template_vault)
    tip = _tip(template_vault, "HEAD")
    gated = f"loop/c/{TOPIC}/a-prompt-change"
    run_git(template_vault, "branch", gated, tip)
    write_loop_state(
        store,
        template_vault,
        read_loop_state(store, TOPIC).mark_processed(gated, tip),
        title="a prompt change was gated",
        principal=TEST_PRINCIPAL,
    )
    _the_published_work_of_another_topic(template_vault, EARLIER_TOPIC, "earlier")

    assert poll_once(runner).message.endswith("every candidate has already been gated")
