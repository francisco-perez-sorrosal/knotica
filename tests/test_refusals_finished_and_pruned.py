"""A refusal that was finished stays finished once its kept name is gone.

Only the newest kept names of a topic's sources stay, and a person may delete any, so a refused
commit that no branch holds does not say that its pass was stopped. The history does: the loop's own
record of a refusal comes after the ending on the verdict's record. Such a candidate, published
again, is judged and evaluated afresh. One whose ending no record of the loop follows is still
finished with the reading that was paid for.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, clear_by_hand, set_by_hand
from support.bound import LoopDecision, gapfill
from support.source_candidate import publish_source_candidate, stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import PublishesOne, _records, _sha
from test_content_gate_second_judgement import _a_source, _Floors, floors
from test_source_endings import (
    BASELINE,
    NOT_WORSE,
    WORSE,
    _commit,
    _gate_outcome,
    _heads,
    _runner,
    _while,
    _withdraw,
)
from test_source_replay_fingerprints import (
    _approved,
    _kept_names,
    _not_to_be_asked,
    _reads_worse,
    _refuse,
)
from test_source_replay_fingerprints import _kept_name as _kept_source
from test_source_submission_endings import (
    Evaluate,
    _call,
    _submitted,
    _written_source,
    evaluate_with,
    vault,
)
from test_unfinished_endings import (
    _SAYS_SO,
    KINDS,
    _a_stale_lock,
    _ending,
    _kept_name,
    _next_pass,
    _read_and_left,
    _waiting,
)

from knotica.core.loop_state import loop_state_path
from knotica.core.source_ingest import IngestHandle, open_ingest, publish_ingest
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

__all__ = ["evaluate_with", "floors", "vault"]

_READ_BETWEEN = 0.2


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _reopened(vault: Path, suggestion_id: str) -> IngestHandle:
    return open_ingest(LocalFSStore(vault), vault, TOPIC, suggestion_id)


def _published_unchanged(vault: Path, handle: IngestHandle) -> str:
    """The commit that waits again, which no kept name holds any more."""
    sha = _sha(vault, publish_ingest(handle))
    assert not run_git(vault, "branch", "--list", "loop/x/*", "--contains", sha).strip()
    return sha


# --- pruned by the refusals of five other sources -------------------------------------------------


def test_a_source_approved_again_is_evaluated_though_its_kept_name_was_pruned(
    template_vault: Path,
) -> None:
    source, *others = _approved(template_vault, 6)
    withdraws = _while(lambda: _withdraw(template_vault, source), evaluating(NOT_WORSE))
    _refuse(template_vault, source, withdraws)
    outcome = _gate_outcome(template_vault, source)
    assert (outcome["refusal_reason"], outcome["scalar"]) == ("suggestion_not_approved", NOT_WORSE)
    gapfill.apply_decision(
        LocalFSStore(template_vault), template_vault, TOPIC, source, decision="approve"
    )
    session = _reopened(template_vault, source)
    _reads_worse(template_vault, *others)
    assert _kept_names(template_vault) == {_kept_source(one) for one in others}
    sha = _published_unchanged(template_vault, session)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.decision) == ([sha], LoopDecision.pass_)
    assert "an earlier pass" not in result.message
    assert sha in run_git(template_vault, "rev-list", "HEAD").split()


def test_a_source_read_worse_is_held_to_the_baseline_of_today_though_its_kept_name_was_pruned(
    template_vault: Path,
) -> None:
    """Refused twice: the second time at the commit its first refusal kept, which does not grow."""
    source, *others = _approved(template_vault, 6)
    _refuse(template_vault, source, evaluating(WORSE))
    twice = _sha(template_vault, publish_ingest(_reopened(template_vault, source)))
    assert _next_pass(template_vault, [], WORSE).refusal_reason == "worse"
    session = _reopened(template_vault, source)
    _reads_worse(template_vault, *others)
    set_by_hand(template_vault, 0.05)
    sha = _published_unchanged(template_vault, session)
    assert sha == twice
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked, WORSE)

    assert (asked, result.decision, result.scalar) == ([sha], LoopDecision.pass_, WORSE)


# --- deleted by hand ------------------------------------------------------------------------------


def _refused_and_deleted(vault: Path, publishes: PublishesOne) -> tuple[str, str]:
    """A candidate read worse whose kept name is gone, waiting again: its name and its commit."""
    branch = _waiting(vault, publishes)
    sha = _sha(vault, branch)
    assert _next_pass(vault, [], WORSE).refusal_reason == "worse"
    run_git(vault, "branch", "-D", _kept_name(branch, sha))
    run_git(vault, "branch", branch, sha)
    return branch, sha


@KINDS
def test_a_finished_refusal_whose_kept_name_was_deleted_is_not_finished_again(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    _, sha = _refused_and_deleted(template_vault, publishes)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.decision) == ([sha], LoopDecision.pass_)
    assert "an earlier pass" not in result.message


@KINDS
def test_with_no_baseline_such_a_candidate_is_judged_once_and_then_waits(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    branch, sha = _refused_and_deleted(template_vault, publishes)
    clear_by_hand(template_vault)

    taken = [_next_pass(template_vault, []).branch for _ in range(2)]

    assert taken == [branch, None]
    assert _heads(template_vault, "loop/c/") == {branch: sha}


# --- still unfinished -----------------------------------------------------------------------------


@KINDS
def test_a_newer_ending_that_was_not_finished_is_finished_though_an_older_one_was(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    """The loop's record of the older refusal comes before the ending that is on record now."""
    branch, _ = _refused_and_deleted(template_vault, publishes)
    _read_and_left(template_vault, branch, _READ_BETWEEN)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "worse", _READ_BETWEEN)
    assert _SAYS_SO in result.message
    assert _heads(template_vault, "loop/c/") == {}


def test_a_rework_whose_refusal_was_not_finished_is_finished_though_the_first_version_was(
    template_vault: Path, floors: _Floors
) -> None:
    """Every version of a source waits at one name, and the loop's record gives that name alone."""
    branch = _waiting(template_vault, _a_source)
    assert _next_pass(template_vault, [], WORSE).refusal_reason == "worse"
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", "-b", branch, _kept_name(branch, ""))
    _commit(template_vault, f"{TOPIC}/reworked.md", "# Reworked\n")
    run_git(template_vault, "checkout", "-q", default)
    _read_and_left(template_vault, branch, _READ_BETWEEN)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "worse", _READ_BETWEEN)


def test_another_sources_refusal_does_not_finish_one_whose_name_it_begins_with(
    template_vault: Path,
) -> None:
    left, other = _approved(template_vault, 2)
    set_by_hand(template_vault, BASELINE)
    store = LocalFSStore(template_vault)
    longer = publish_source_candidate(template_vault, store, other, page=f"{TOPIC}/other.md")
    published = publish_source_candidate(template_vault, store, left, page=f"{TOPIC}/left.md")
    branch = longer[:-2]
    run_git(template_vault, "branch", "-m", published, branch)
    sha = _sha(template_vault, branch)
    run_git(template_vault, "branch", "-m", longer, "held-back")
    _read_and_left(template_vault, branch, WORSE)
    run_git(template_vault, "branch", "-D", branch)
    run_git(template_vault, "branch", "-m", "held-back", longer)
    assert _next_pass(template_vault, [], WORSE).branch == longer
    run_git(template_vault, "branch", branch, sha)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "worse", WORSE)


# --- the history ----------------------------------------------------------------------------------


def test_a_refusal_counts_as_finished_when_git_cannot_read_the_history(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch = _waiting(template_vault, _a_source)
    _read_and_left(template_vault, branch, WORSE)
    sha = _sha(template_vault, branch)

    def _fail(*_args: object) -> object:
        raise GitError("no answer")

    monkeypatch.setattr(VaultVcs, "topic_log", _fail)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.decision) == ([sha], LoopDecision.pass_)


@KINDS
def test_no_history_is_read_for_a_candidate_whose_refusal_a_branch_holds(
    template_vault: Path,
    floors: _Floors,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
) -> None:
    branch = _waiting(template_vault, publishes)
    sha = _sha(template_vault, branch)
    read: list[str] = []
    log = VaultVcs.topic_log

    def _noted(vcs: VaultVcs, paths: list[str], limit: int) -> object:
        read.extend(paths)
        return log(vcs, paths, limit)

    monkeypatch.setattr(VaultVcs, "topic_log", _noted)

    _next_pass(template_vault, [], WORSE)
    run_git(template_vault, "branch", branch, sha)
    assert _next_pass(template_vault, []).decision is LoopDecision.pass_

    assert set(read) <= {loop_state_path(TOPIC)}, "the prune alone reads the loop's records"


# --- what the pass that finishes a refusal stamps -------------------------------------------------


def test_a_worse_reading_finished_by_a_later_pass_is_never_given_again_from_storage(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    """What decided the reading is not known any more, so nothing says that it still holds."""
    evaluate_with(evaluating(WORSE))
    suggestion_id = _written_source(vault)
    kept = _kept_source(suggestion_id)
    with _a_stale_lock(vault, kept):
        _call("source_ingest_submit", suggestion_id, mode="apply")
    assert _ending(_records(vault)[0]) == ("refused", "worse", WORSE, BASELINE)
    assert _runner(vault).poll_once().refusal_reason == "worse"
    stamped = _gate_outcome(vault, suggestion_id)
    assert (stamped["scalar"], stamped["ref"], "inputs" in stamped) == (WORSE, kept, False)
    asked = _not_to_be_asked(evaluate_with)

    answered = _submitted(suggestion_id)

    assert "cached" not in answered
    assert (answered["verdict"], len(asked)) == ("merged", 1)
