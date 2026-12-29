"""A refusal never drops a commit: what becomes of a refused source's kept name.

The first refusal of a source renames its candidate to ``loop/x/<topic>/source-<id8>``. A later
one finds that name taken: it moves forward when the new tip contains the old one, and otherwise
the older tip is first set aside as ``<name>.<sha12>``. The prune that follows never drops the
source it has just kept, nor the tip it has just set aside.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from knotica.core import source_ingest
from knotica.core.content_gate import record_verdict
from knotica.core.loop_state import LoopDecision, LoopStage, empty_loop_state, read_loop_state
from knotica.core.records import MetricsComponents, MetricsRecord, parse_suggestions_jsonl
from knotica.core.source_quarantine import (
    KeptSource,
    prune_quarantine_branches,
    quarantine_refused_source,
)
from knotica.core.vcs import GitError
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore
from support.bound import LoopRunner, VaultVcs, gapfill, wrap_harness_result
from support.source_candidate import approved_suggestion, publish_source_candidate
from support.vault import run_git

TOPIC = "agentic-systems"
ID8 = "0000abcd"
CANDIDATE = f"loop/c/{TOPIC}/source-{ID8}"
KEPT = f"loop/x/{TOPIC}/source-{ID8}"


def _commit(vault: Path, parent: str, message: str, *, day: int = 1) -> str:
    """A commit on ``parent`` dated ``day`` of January 2030, on no branch yet."""
    when = f"2030-01-{day:02d}T00:00:00Z"
    made = subprocess.run(
        ["git", "-C", str(vault), "commit-tree", f"{parent}^{{tree}}", "-p", parent, "-m", message],
        capture_output=True,
        text=True,
        check=True,
        env={
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_AUTHOR_DATE": when,
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_DATE": when,
        },
    )
    return made.stdout.strip()


def _runner(vault: Path) -> LoopRunner:
    """A runner over ``vault`` for a call that evaluates nothing."""
    return LoopRunner(vault, TOPIC, evaluate=_reads_worse)


def _refuse(vault: Path, tip: str) -> KeptSource:
    """Keep ``tip``, waiting at the candidate name, as the gate keeps a refused source."""
    run_git(vault, "branch", CANDIDATE, tip)
    return quarantine_refused_source(_runner(vault), CANDIDATE, TOPIC, ID8)


def _kept_branches(vault: Path) -> dict[str, str]:
    return dict(VaultVcs(vault).list_branch_tips("loop/x/"))


def _set_aside(tip: str) -> str:
    return f"{KEPT}.{tip[:12]}"


# --- a second refusal -----------------------------------------------------------------------------


def test_a_tip_that_contains_the_kept_one_moves_the_name_forward(template_vault: Path) -> None:
    first = _commit(template_vault, "HEAD", "first try")
    second = _commit(template_vault, first, "reworked")
    _refuse(template_vault, first)

    assert _refuse(template_vault, second).set_aside is None

    assert _kept_branches(template_vault) == {KEPT: second}
    assert not VaultVcs(template_vault).branch_exists(CANDIDATE)


def test_a_tip_that_does_not_contain_the_kept_one_sets_the_older_tip_aside(
    template_vault: Path,
) -> None:
    first = _commit(template_vault, "HEAD", "first try")
    second = _commit(template_vault, "HEAD", "started over")
    _refuse(template_vault, first)

    _refuse(template_vault, second)

    assert _kept_branches(template_vault) == {KEPT: second, _set_aside(first): first}


def test_the_same_tip_refused_again_needs_no_second_name(template_vault: Path) -> None:
    first = _commit(template_vault, "HEAD", "first try")
    _refuse(template_vault, first)

    _refuse(template_vault, first)

    assert _kept_branches(template_vault) == {KEPT: first}


def test_a_tip_already_set_aside_by_an_interrupted_pass_is_left_there(
    template_vault: Path,
) -> None:
    first = _commit(template_vault, "HEAD", "first try")
    second = _commit(template_vault, "HEAD", "started over")
    _refuse(template_vault, first)
    run_git(template_vault, "branch", _set_aside(first), first)

    _refuse(template_vault, second)

    assert _kept_branches(template_vault) == {KEPT: second, _set_aside(first): first}


def test_a_pass_that_comes_second_to_refuse_a_source_leaves_the_kept_branches_alone(
    template_vault: Path,
) -> None:
    root = run_git(template_vault, "rev-parse", "HEAD").strip()
    _refuse(template_vault, _commit(template_vault, root, "refused by the pass that came first"))
    left_by_the_first = _kept_branches(template_vault)

    with pytest.raises(GitError):
        quarantine_refused_source(_runner(template_vault), CANDIDATE, TOPIC, ID8)

    assert _kept_branches(template_vault) == left_by_the_first


def test_a_set_aside_name_is_not_read_as_the_sources_current_one(template_vault: Path) -> None:
    suggestion_id = f"{ID8}0000"
    run_git(template_vault, "branch", _set_aside(_commit(template_vault, "HEAD", "older")))

    assert source_ingest.preview_resume(template_vault, TOPIC, suggestion_id) is None


# --- the prune ------------------------------------------------------------------------------------


def _keep_others(vault: Path, *days: int) -> list[str]:
    """One kept branch of another source for each day, its tip committed that day."""
    names = []
    for day in days:
        name = f"loop/x/{TOPIC}/source-{day:08x}"
        run_git(vault, "branch", name, _commit(vault, "HEAD", f"other {day}", day=day))
        names.append(name)
    return names


def test_the_source_just_refused_is_kept_however_old_its_tip_is(template_vault: Path) -> None:
    run_git(template_vault, "branch", KEPT, _commit(template_vault, "HEAD", "oldest", day=1))
    others = _keep_others(template_vault, 2, 3, 4, 5, 6)

    prune_quarantine_branches(_runner(template_vault), KeptSource(KEPT))

    assert set(_kept_branches(template_vault)) == {KEPT, *others[1:]}


def test_a_name_an_earlier_refusal_set_aside_counts_among_the_five(template_vault: Path) -> None:
    run_git(template_vault, "branch", KEPT, _commit(template_vault, "HEAD", "current", day=9))
    older = _commit(template_vault, "HEAD", "set aside", day=1)
    run_git(template_vault, "branch", _set_aside(older), older)
    others = _keep_others(template_vault, 2, 3, 4, 5)

    prune_quarantine_branches(_runner(template_vault), KeptSource(KEPT))

    assert set(_kept_branches(template_vault)) == {KEPT, *others}


def test_the_name_this_refusal_set_aside_is_kept_however_old_its_tip_is(
    template_vault: Path,
) -> None:
    first = _commit(template_vault, "HEAD", "first try", day=1)
    second = _commit(template_vault, "HEAD", "started over", day=2)
    others = _keep_others(template_vault, 3, 4, 5, 6, 7)
    _refuse(template_vault, first)

    prune_quarantine_branches(_runner(template_vault), _refuse(template_vault, second))

    assert set(_kept_branches(template_vault)) == {KEPT, _set_aside(first), *others[2:]}


def test_a_name_an_interrupted_pass_set_aside_is_kept_by_the_refusal_that_ends_it(
    template_vault: Path,
) -> None:
    first = _commit(template_vault, "HEAD", "first try", day=1)
    second = _commit(template_vault, "HEAD", "started over", day=2)
    others = _keep_others(template_vault, 3, 4, 5, 6, 7)
    _refuse(template_vault, first)
    run_git(template_vault, "branch", _set_aside(first), first)

    prune_quarantine_branches(_runner(template_vault), _refuse(template_vault, second))

    assert set(_kept_branches(template_vault)) == {KEPT, _set_aside(first), *others[2:]}


def _end_refused(vault: Path, name: str, tip: str) -> None:
    """One whole refusal of the source ``name`` at ``tip``: kept, pruned after, recorded."""
    runner = _runner(vault)
    candidate = f"loop/c/{TOPIC}/source-{name}"
    run_git(vault, "branch", candidate, tip)
    prune_quarantine_branches(runner, quarantine_refused_source(runner, candidate, TOPIC, name))
    state = read_loop_state(LocalFSStore(vault), TOPIC) or empty_loop_state(TOPIC)
    record_verdict(
        runner,
        state,
        candidate,
        None,
        stage=LoopStage.failed,
        decision=LoopDecision.fail,
        title=f"source refused {candidate}",
        error="evaluation_failed: no answer",
    )


def test_the_source_refused_longest_ago_is_dropped_first_however_new_its_tip_is(
    template_vault: Path,
) -> None:
    """A re-opened source submitted unchanged is refused at the old tip it had before."""
    for day, name in enumerate(["aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd"], start=2):
        tip = _commit(template_vault, "HEAD", name, day=day)
        _end_refused(template_vault, name, tip)
    _end_refused(template_vault, ID8, _commit(template_vault, "HEAD", "old tip", day=1))

    _end_refused(template_vault, "eeeeeeee", _commit(template_vault, "HEAD", "e", day=9))

    left = {name.rpartition("-")[2] for name in _kept_branches(template_vault)}
    assert left == {"bbbbbbbb", "cccccccc", "dddddddd", ID8, "eeeeeeee"}


def test_a_name_set_aside_counts_from_the_refusal_of_its_source(template_vault: Path) -> None:
    first = _commit(template_vault, "HEAD", "first try", day=1)
    _end_refused(template_vault, ID8, first)
    for day, name in enumerate(["aaaaaaaa", "bbbbbbbb", "cccccccc"], start=3):
        _end_refused(template_vault, name, _commit(template_vault, "HEAD", name, day=day))
    _end_refused(template_vault, ID8, _commit(template_vault, "HEAD", "started over", day=2))

    _end_refused(template_vault, "eeeeeeee", _commit(template_vault, "HEAD", "e", day=9))

    left = {name.rpartition("-")[2] for name in _kept_branches(template_vault)}
    assert left == {"bbbbbbbb", "cccccccc", ID8, f"{ID8}.{first[:12]}", "eeeeeeee"}


# --- through the gate -----------------------------------------------------------------------------


def _reads_worse(topic: str, source_root: Path, ref: str | None):
    clone = VaultVcs(source_root).clone_to(Path(tempfile.mkdtemp(prefix="knotica-kept-")), ref)
    record = MetricsRecord(
        topic=topic,
        timestamp="2030-01-01T00:00:00Z",
        generation=1,
        harness_version="fake-kept",
        scalar=0.40,
        components=MetricsComponents(
            qa_accuracy=0.40, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=1,
        corpus_ref=f"git:{clone.head_sha()}",
        artifact_ref=None,
    )
    return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))


def _submit_and_gate(
    runner: LoopRunner, store: LocalFSStore, suggestion_id: str, *, page: str
) -> str:
    """One ingest session of ``page``, published and gated; the candidate's tip."""
    candidate = publish_source_candidate(runner._root, store, suggestion_id, page=page)
    tip = VaultVcs(runner._root).ref_sha(candidate)
    assert runner.poll_once().acted is True
    return tip


def test_a_source_refused_twice_is_refused_both_times_and_keeps_every_commit(
    template_vault: Path,
) -> None:
    store = LocalFSStore(template_vault)
    suggestion_id = approved_suggestion(template_vault, store, qa_id="twice", gap_id="gap-twice")
    runner = LoopRunner(template_vault, TOPIC, evaluate=_reads_worse, branch_prefix="loop/c/")
    runner.set_baseline(0.80, harness_version="fake-kept")

    first = _submit_and_gate(runner, store, suggestion_id, page=f"{TOPIC}/a-first-page.md")
    second = _submit_and_gate(runner, store, suggestion_id, page=f"{TOPIC}/a-second-page.md")

    kept = f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"
    vcs = VaultVcs(template_vault)
    assert set(_kept_branches(template_vault)) == {kept}
    assert (vcs.is_ancestor(first, kept), vcs.is_ancestor(second, kept)) == (True, True)
    records = parse_suggestions_jsonl(store.read_text(gapfill.suggestions_path(TOPIC)))
    assert [r.gate_outcome["ref"] for r in records if r.gate_outcome] == [kept]
