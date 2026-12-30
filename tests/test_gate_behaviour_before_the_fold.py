"""What the source and work gates do today that must survive their fold into one.

A kept source reaches the push remote on both of its refs, prunes the merged result pointers,
and checks the checkout again before it stamps its suggestion. A work verdict checks the
candidate's own switch and judges against the baseline stored when it decides. Both merge a
diverged ``log.md`` on a vault that never carried the union rule.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone, and the
push remote is a local bare repository.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from support.autonomy import switch_topic_on
from support.bands import evaluating
from support.baseline_moved import HARNESS, TOPIC, set_by_hand, stored_baseline
from support.bound import LoopDecision, LoopRunner, VaultVcs, gapfill
from support.principal import TEST_PRINCIPAL
from support.source_candidate import (
    approved_suggestion,
    publish_source_candidate,
    stub_headless_trainset_grower,
)
from support.vault import run_git

from knotica.core.branch_namespaces import published_branch, refused_branch
from knotica.core.content_gate import end_evaluated, standing_verdict
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import read_loop_state
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.create_topic import create_topic
from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL, Principal
from knotica.core.records import SuggestionRecord, parse_suggestions_jsonl
from knotica.core.transaction import log_with_entry
from knotica.core.vcs import discarded_clone
from knotica.core.work_gate import WorkCandidate
from knotica.store import LocalFSStore

BASELINE = 0.50
NOT_WORSE = 0.95
OTHER_TOPIC = "robotics"
PERSON_BRANCH = "a-persons-branch"
RESULT_PREFIX = "loop/r/"
KEPT_RESULT_POINTERS = 5
WORK_ITEM = "an-item"
WORK_PAGE = f"{TOPIC}/{WORK_ITEM}.md"
WORK_LOG_TITLE = "the page the session wrote"


def _a_published_source(vault: Path) -> str:
    """A source candidate waiting at ``loop/c/`` under a frozen baseline; its suggestion's id."""
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-fold", gap_id="gap-fold")
    publish_source_candidate(vault, store, suggestion_id)
    set_by_hand(vault, BASELINE)
    return suggestion_id


def _runner(
    vault: Path,
    *,
    scalar: float = NOT_WORSE,
    principal: Principal = TEST_PRINCIPAL,
    push_remote: str | None = None,
) -> LoopRunner:
    return LoopRunner(
        vault,
        TOPIC,
        evaluate=evaluating(scalar),
        branch_prefix="loop/c/",
        arena_enabled=False,
        principal=principal,
        push_remote=push_remote,
    )


def _suggestion(vault: Path, suggestion_id: str) -> SuggestionRecord:
    text = LocalFSStore(vault).read_text(gapfill.suggestions_path(TOPIC))
    return next(r for r in parse_suggestions_jsonl(text) if r.suggestion_id == suggestion_id)


def _a_remote(vault: Path, where: Path) -> Path:
    run_git(where.parent, "init", "-q", "--bare", str(where))
    run_git(vault, "remote", "add", "origin", str(where))
    return where


def _branches(repo: Path) -> dict[str, str]:
    listed = run_git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")
    return dict(line.split() for line in listed.splitlines())


def _publish_work(vault: Path) -> tuple[str, str]:
    """One commit of session work, a page and its log entry, published; its branch and tip."""
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", "-b", "work-in-progress", default)
    (vault / WORK_PAGE).write_text("# A page the session wrote\n", encoding="utf-8")
    log = vault / "log.md"
    # Dated as a session's own transaction dates it: under the same day's heading as the pass's
    # record, so the two entries collide unless the log merges as a union.
    entry = (TransactionOperation.WRITE_PAGE, TOPIC, WORK_LOG_TITLE, (WORK_PAGE,))
    log.write_text(
        log_with_entry(log.read_text(encoding="utf-8"), *entry, on=datetime.now(UTC)),
        encoding="utf-8",
    )
    run_git(vault, "add", "--", WORK_PAGE, "log.md")
    run_git(vault, "commit", "-q", "-m", "work: a page and its log entry")
    tip = run_git(vault, "rev-parse", "HEAD").strip()
    branch = published_branch(TOPIC, WORK_ITEM, tip)
    run_git(vault, "branch", "-m", "work-in-progress", branch)
    run_git(vault, "checkout", "-q", default)
    return branch, tip


# --- a kept source -------------------------------------------------------------------------------


def test_a_kept_source_pushes_the_default_branch_holding_its_merge(
    template_vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_headless_trainset_grower(monkeypatch)
    suggestion_id = _a_published_source(template_vault)
    remote = _a_remote(template_vault, tmp_path / "remote.git")
    default = VaultVcs(template_vault).default_branch()

    _runner(template_vault, push_remote="origin").poll_once()

    merged = _suggestion(template_vault, suggestion_id).gate_outcome["ref"]
    assert default in _branches(remote), "the default branch never reached the remote"
    assert _branches(template_vault)[merged] in run_git(remote, "rev-list", default).split()


def test_a_kept_source_pushes_its_result_branch(
    template_vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_headless_trainset_grower(monkeypatch)
    suggestion_id = _a_published_source(template_vault)
    remote = _a_remote(template_vault, tmp_path / "remote.git")

    _runner(template_vault, push_remote="origin").poll_once()

    result_branch = _suggestion(template_vault, suggestion_id).gate_outcome["ref"]
    assert result_branch.startswith(RESULT_PREFIX)
    assert _branches(remote).get(result_branch) == _branches(template_vault)[result_branch]


def _older_merged_result_branches(vault: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Six merged result pointers, oldest first, each on a commit of its own year."""
    names = []
    for year in range(2001, 2007):
        with monkeypatch.context() as dated:
            dated.setenv("GIT_COMMITTER_DATE", f"{year}-01-01T00:00:00+00:00")
            run_git(vault, "commit", "-q", "--allow-empty", "-m", f"merged in {year}")
        names.append(f"{RESULT_PREFIX}older-{year}")
        run_git(vault, "branch", names[-1])
    return names


def test_a_kept_source_leaves_only_the_five_newest_merged_result_branches(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_headless_trainset_grower(monkeypatch)
    older = _older_merged_result_branches(template_vault, monkeypatch)
    suggestion_id = _a_published_source(template_vault)

    _runner(template_vault).poll_once()

    newest = _suggestion(template_vault, suggestion_id).gate_outcome["ref"]
    remaining = {name for name in _branches(template_vault) if name.startswith(RESULT_PREFIX)}
    assert remaining == {newest, *older[-(KEPT_RESULT_POINTERS - 1) :]}


def _switch_branches_once_the_pass_is_recorded(vault: Path, hooks: Path) -> None:
    """A person who switches branches right after the commit that records the pass."""
    hooks.mkdir()
    hook = hooks / "post-commit"
    hook.write_text(
        "#!/bin/sh\n"
        f"""grep -q '"stage": *"passed"' {TOPIC}/.knotica/loop-state.json || exit 0\n"""
        f"git rev-parse -q --verify refs/heads/{PERSON_BRANCH} >/dev/null && exit 0\n"
        f"git checkout -q -b {PERSON_BRANCH}\n",
        encoding="utf-8",
    )
    hook.chmod(0o755)
    run_git(vault, "config", "core.hooksPath", str(hooks))


def test_a_source_pass_stamps_nothing_when_the_checkout_moved_after_the_merge(
    template_vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_headless_trainset_grower(monkeypatch)
    suggestion_id = _a_published_source(template_vault)
    default = VaultVcs(template_vault).default_branch()
    _switch_branches_once_the_pass_is_recorded(template_vault, tmp_path / "hooks")

    with pytest.raises(KnoticaError) as refused:
        _runner(template_vault).poll_once()

    assert refused.value.code is ErrorCode.GIT_ERROR
    assert VaultVcs(template_vault).current_branch() == PERSON_BRANCH
    assert _branches(template_vault)[PERSON_BRANCH] == _branches(template_vault)[default]
    assert _suggestion(template_vault, suggestion_id).gate_outcome is None


# --- a work verdict ------------------------------------------------------------------------------


def test_a_work_verdict_is_refused_when_the_candidates_own_topic_is_switched_off(
    template_vault: Path,
) -> None:
    """The mutation span checks the runner's topic only; a direct call is the one way to reach
    a candidate of another topic, since the scan passes such work over."""
    switch_topic_on(template_vault, TOPIC)
    create_topic(
        LocalFSStore(template_vault), template_vault, OTHER_TOPIC, principal=TEST_PRINCIPAL
    )
    set_by_hand(template_vault, BASELINE)
    runner = _runner(template_vault, principal=SCHEDULED_LOOP_PRINCIPAL)
    own_name, tip = _publish_work(template_vault)
    branch = published_branch(OTHER_TOPIC, WORK_ITEM, tip)
    run_git(template_vault, "branch", "-m", own_name, branch)
    state = read_loop_state(LocalFSStore(template_vault), TOPIC)
    outcome = evaluating(NOT_WORSE)(TOPIC, template_vault, tip)
    before = VaultVcs(template_vault).head_sha()

    candidate = WorkCandidate(runner, branch, tip)
    judged = standing_verdict(runner, candidate)

    with discarded_clone(outcome.clone_root), pytest.raises(KnoticaError) as refused:
        end_evaluated(runner, state, candidate, outcome, judged)

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert VaultVcs(template_vault).head_sha() == before
    assert VaultVcs(template_vault).branch_exists(branch)


def test_work_is_judged_against_a_baseline_raised_by_hand_while_it_was_evaluated(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)
    runner = LoopRunner(
        template_vault,
        TOPIC,
        evaluate=evaluating(0.60, during=lambda: set_by_hand(template_vault, 0.90)),
        branch_prefix="loop/c/",
        arena_enabled=False,
    )
    _, tip = _publish_work(template_vault)

    result = runner.poll_once()

    assert result.decision is LoopDecision.fail
    assert _branches(template_vault).get(refused_branch(TOPIC, WORK_ITEM, tip)) == tip
    assert not (template_vault / WORK_PAGE).exists()
    assert stored_baseline(template_vault) == (0.90, HARNESS)


# --- the head of a pass --------------------------------------------------------------------------


def test_a_vault_without_the_logs_union_rule_has_it_made_before_the_gate_merges(
    template_vault: Path,
) -> None:
    run_git(template_vault, "rm", "-q", ".gitattributes")
    run_git(template_vault, "commit", "-q", "-m", "a vault from before the union rule")
    set_by_hand(template_vault, BASELINE)
    branch, _ = _publish_work(template_vault)

    result = _runner(template_vault).poll_once()

    assert result.decision is LoopDecision.pass_, result.message
    log = (template_vault / "log.md").read_text(encoding="utf-8")
    assert WORK_LOG_TITLE in log and f"evaluating {branch}" in log
