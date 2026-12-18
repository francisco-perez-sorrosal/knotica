"""What the work gate does when it cannot merge or cannot act: a content conflict, a vault off
its default branch, a switched-off topic. Each answers without wreckage and without a model.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_work_gate import (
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
    _tip,
)

from knotica.core.branch_namespaces import published_branch, refused_branch
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopDecision
from knotica.core.operations.create_topic import create_topic
from knotica.core.loop_state import LoopStage, read_loop_state
from knotica.core.work_gate import handle_work_eval_failure
from knotica.store import LocalFSStore
from support.autonomy import switch_topic_on
from support.bound import VaultVcs
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

PERSON_BRANCH = "a-persons-branch"
OTHER_TOPIC = "robotics"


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
