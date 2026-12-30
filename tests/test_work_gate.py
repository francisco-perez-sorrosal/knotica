"""The gate's merge as a result, and the work kind's judgement of published work.

``merge_or_refuse`` is the gate's one merge: it answers ``Merged`` or ``GuardRefused`` and
raises nothing for the guard, so a caller that must keep the branch (the work kind) can.
The work kind judges published work (``loop/c/<topic>/work-<item>.<sha12>``) once, at its
tip, as one change; no scenario here calls a model: the evaluation is a stand-in that
answers a fixed scalar over a real clone, as the landed gate tests do.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import pytest

from knotica.core.arena import arena_state_path
from knotica.core.branch_namespaces import (
    claim_branch,
    failed_branch,
    published_branch,
    refused_branch,
)
from knotica.core.candidate_gate import (
    GuardRefused,
    Merged,
    gate_principal,
    merge_or_refuse,
    next_candidate,
    process_candidate,
)
from knotica.core.content_gate import end_evaluated, standing_verdict
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.record import goals_path
from knotica.core.loop import LoopDecision, wrap_harness_result
from knotica.core.loop_state import LoopStage, read_loop_state, write_loop_state
from knotica.core.operations.record_floor_verdict import record_floor_verdict
from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL, Principal
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.vcs import MachineRecordMergeError, discarded_clone
from knotica.core.session.flight import read_flight
from knotica.core.work_gate import WorkCandidate
from knotica.evals.harness import EvalRunResult
from knotica.mcp_server.tools_vault import _execute_run_once
from knotica.store import LocalFSStore
from support.autonomy import switch_topic_on
from support.bound import LoopRunner, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.vault import run_git

TOPIC = "agentic-systems"
HARNESS = "fake-work-gate"
BASELINE = 0.80
NOT_WORSE = 0.95
WORSE = 0.40
THE_SCHEDULED_LOOP = SCHEDULED_LOOP_PRINCIPAL
GOLDEN_SET = f"{TOPIC}/.knotica/datasets/golden.jsonl"


class _Runner:
    """What ``merge_or_refuse`` reads of a runner: its vcs."""

    def __init__(self, vault: Path) -> None:
        self._vcs = VaultVcs(vault)


def _branch_with(vault: Path, name: str, path: str, body: str = "one line\n") -> None:
    """A branch off the default branch holding one commit that writes ``path``."""
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", "-b", name, default)
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    run_git(vault, "add", "--", path)
    run_git(vault, "commit", "-q", "-m", f"work: write {path}")
    run_git(vault, "checkout", "-q", default)


def _parents(vault: Path, commit: str) -> list[str]:
    return run_git(vault, "rev-list", "--parents", "-n", "1", commit).split()[1:]


# --- the gate's merge, as a result --------------------------------------------------------------


def test_a_branch_that_could_fast_forward_merges_as_a_merge_commit_when_no_ff_is_asked(
    template_vault: Path,
) -> None:
    _branch_with(template_vault, "work/a", f"{TOPIC}/page.md")

    outcome = merge_or_refuse(
        _Runner(template_vault), "work/a", no_ff=True, principal=TEST_PRINCIPAL
    )

    assert isinstance(outcome, Merged)
    assert outcome.commit == VaultVcs(template_vault).head_sha()
    assert len(_parents(template_vault, outcome.commit)) == 2


def test_a_branch_that_could_fast_forward_does_so_when_no_ff_is_not_asked(
    template_vault: Path,
) -> None:
    _branch_with(template_vault, "work/a", f"{TOPIC}/page.md")

    outcome = merge_or_refuse(
        _Runner(template_vault), "work/a", no_ff=False, principal=TEST_PRINCIPAL
    )

    assert isinstance(outcome, Merged)
    assert len(_parents(template_vault, outcome.commit)) == 1


def test_the_merge_commit_names_the_gate_not_the_run(template_vault: Path) -> None:
    _branch_with(template_vault, "work/a", f"{TOPIC}/page.md")

    outcome = merge_or_refuse(
        _Runner(template_vault), "work/a", no_ff=True, principal=TEST_PRINCIPAL
    )

    assert isinstance(outcome, Merged)
    body = run_git(template_vault, "log", "-1", "--format=%B", outcome.commit)
    assert gate_principal(TEST_PRINCIPAL).id in body


def test_a_branch_the_guard_refuses_is_a_result_naming_the_paths_and_changes_nothing(
    template_vault: Path,
) -> None:
    _branch_with(template_vault, "work/a", GOLDEN_SET, '{"q": "forged"}\n')
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    outcome = merge_or_refuse(
        _Runner(template_vault), "work/a", no_ff=True, principal=TEST_PRINCIPAL
    )

    assert isinstance(outcome, GuardRefused)
    assert outcome.paths == (GOLDEN_SET,)
    assert GOLDEN_SET in outcome.message
    assert isinstance(outcome.error, MachineRecordMergeError)
    assert vcs.head_sha() == before
    assert not vcs.is_merge_in_progress()
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_a_result_is_one_of_the_two_shapes() -> None:
    assert Merged("c0ffee") != GuardRefused((), "", MachineRecordMergeError("b", []))
    with pytest.raises(AttributeError):
        Merged("c0ffee").commit = "other"  # type: ignore[misc]


# --- the work kind: a pass -----------------------------------------------------------------------


def _stand_in(scalar: float, asked: list[str | None]):
    """An evaluation that answers ``scalar`` over a real clone of the ref it is asked about."""

    def _evaluate(topic: str, source_root: Path, ref: str | None):
        asked.append(ref)
        clone = VaultVcs(source_root).clone_to(
            Path(tempfile.mkdtemp(prefix="knotica-work-gate-")), ref
        )
        record = MetricsRecord(
            topic=topic,
            timestamp="2026-12-18T00:00:00Z",
            generation=1,
            harness_version=HARNESS,
            scalar=scalar,
            components=MetricsComponents(
                qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate


def _gate(
    vault: Path,
    scalar: float,
    *,
    principal: Principal = TEST_PRINCIPAL,
    arena: Callable[..., float] | None = None,
    evaluate: Callable[..., object] | None = None,
) -> tuple[LoopRunner, list[str | None]]:
    """A runner acting as ``principal`` over a baseline a person froze at 0.80, and the refs
    its evaluation was asked. ``arena`` scores a race, which a work item must never enter."""
    asked: list[str | None] = []
    evaluate = evaluate or _stand_in(scalar, asked)
    LoopRunner(vault, TOPIC, evaluate=evaluate, principal=TEST_PRINCIPAL).set_baseline(
        BASELINE, harness_version=HARNESS
    )
    runner = LoopRunner(
        vault,
        TOPIC,
        evaluate=evaluate,
        branch_prefix="loop/c/",
        principal=principal,
        arena_enabled=True,
        arena_score=arena,
    )
    return runner, asked


def _publish(
    vault: Path, item: str, commits: int = 3, *, also: str | None = None
) -> tuple[str, list[str]]:
    """Published work of ``commits`` commits: its ``loop/c/`` name and the commits, newest last.

    ``also`` is a path the newest commit writes besides its page.
    """
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", "-b", "work-in-progress", default)
    for number in range(commits):
        page = vault / TOPIC / f"{item}-{number}.md"
        page.write_text(f"# {item} {number}\n", encoding="utf-8")
        run_git(vault, "add", "--", str(page.relative_to(vault)))
        if also is not None and number == commits - 1:
            (vault / also).parent.mkdir(parents=True, exist_ok=True)
            (vault / also).write_text("{}\n", encoding="utf-8")
            run_git(vault, "add", "--", also)
        run_git(vault, "commit", "-q", "-m", f"work: {item} {number}")
    tip = run_git(vault, "rev-parse", "HEAD").strip()
    commits_made = run_git(vault, "rev-list", "--reverse", f"{default}..{tip}").split()
    published = published_branch(TOPIC, item, tip)
    run_git(vault, "branch", "-m", "work-in-progress", published)
    run_git(vault, "checkout", "-q", default)
    return published, commits_made


def _judge(runner: LoopRunner, vault: Path, branch: str, *, recorded: bool = True):
    """The gate's verdict on ``branch`` as the loop reaches it: evaluate the tip, then judge.
    ``recorded`` is false where the vault cannot take the floors' verdict first."""
    sha = run_git(vault, "rev-parse", branch).strip()
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    outcome = runner._evaluate(TOPIC, vault, sha)
    with discarded_clone(outcome.clone_root):
        candidate = WorkCandidate(runner, branch, sha)
        judged = standing_verdict(runner, candidate)
        if recorded:
            record_floor_verdict(LocalFSStore(vault), vault, judged, principal=TEST_PRINCIPAL)
        return end_evaluated(runner, state, candidate, outcome, judged)


def _is_a_page_or_source(path: str) -> bool:
    """A topic's own file: its records under ``.knotica`` and the vault's log are neither."""
    in_topic = path.startswith(f"{TOPIC}/") and not path.startswith(f"{TOPIC}/.knotica/")
    return in_topic or path.startswith(f"sources/{TOPIC}/")


def _first_parent_since(vault: Path, before: str) -> list[str]:
    return run_git(vault, "rev-list", "--first-parent", f"{before}..HEAD").split()


def _is_merge(vault: Path, commit: str) -> bool:
    return len(_parents(vault, commit)) == 2


def test_work_that_is_not_worse_merges_as_one_merge_commit_holding_all_three(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, three = _publish(template_vault, "three-pages")
    before = VaultVcs(template_vault).head_sha()

    result = _judge(runner, template_vault, branch)

    merges = [
        c for c in _first_parent_since(template_vault, before) if _is_merge(template_vault, c)
    ]
    assert result.decision is LoopDecision.pass_
    assert len(merges) == 1
    held = set(run_git(template_vault, "rev-list", f"{merges[0]}^1..{merges[0]}").split())
    assert set(three) <= held


def test_the_other_commits_a_passing_gate_adds_change_no_page_or_source(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    before = VaultVcs(template_vault).head_sha()

    _judge(runner, template_vault, branch)

    others = [
        c for c in _first_parent_since(template_vault, before) if not _is_merge(template_vault, c)
    ]
    changed = [
        path
        for commit in others
        for path in run_git(
            template_vault, "show", "--no-renames", "--name-only", "--format=", commit
        ).split()
    ]
    assert len(others) == 3, "the floors' verdict, its ending and one record of the loop"
    assert [path for path in changed if _is_a_page_or_source(path)] == []


def test_a_pass_merges_the_tip_that_was_evaluated_and_leaves_no_result_branch(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, three = _publish(template_vault, "three-pages")

    _judge(runner, template_vault, branch)

    vcs = VaultVcs(template_vault)
    assert not vcs.branch_exists(branch)
    assert list(vcs.list_branch_tips("loop/r/")) == []
    assert run_git(template_vault, "merge-base", "--is-ancestor", three[-1], "HEAD") == ""


def test_merged_work_is_not_judged_again_by_a_second_pass(template_vault: Path) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    _judge(runner, template_vault, branch)
    asked_before = list(asked)

    state = read_loop_state(LocalFSStore(template_vault), TOPIC)

    assert next_candidate(runner, state) is None
    assert asked == asked_before


def test_a_pass_records_the_gates_verdict_and_removes_the_candidates_cursor_entry(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    stale = run_git(template_vault, "rev-parse", branch).strip()
    seeded = read_loop_state(LocalFSStore(template_vault), TOPIC).mark_processed(branch, stale)
    write_loop_state(
        runner._store, runner._root, seeded, title="seed a cursor", principal=TEST_PRINCIPAL
    )

    _judge(runner, template_vault, branch)

    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded.stage is LoopStage.passed
    assert recorded.last_decision is LoopDecision.pass_
    assert recorded.last_scalar == NOT_WORSE
    assert recorded.candidate_branch is None
    assert branch not in recorded.cursors
    subject = run_git(template_vault, "log", "-1", "--format=%B", "HEAD")
    assert gate_principal(TEST_PRINCIPAL).id in subject


def test_a_pass_prunes_no_branch(template_vault: Path) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, three = _publish(template_vault, "three-pages")
    kept = [f"loop/x/{TOPIC}/work-old{number}.{three[0][:12]}" for number in range(7)]
    kept.append(f"work/refused/{TOPIC}/older.{three[0][:12]}")
    for name in kept:
        run_git(template_vault, "branch", name, three[0])

    _judge(runner, template_vault, branch)

    vcs = VaultVcs(template_vault)
    assert [name for name in kept if not vcs.branch_exists(name)] == []


def test_a_topic_switched_off_refuses_an_unattended_gate_before_any_merge(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE, principal=THE_SCHEDULED_LOOP)
    branch, _ = _publish(template_vault, "three-pages")
    before = VaultVcs(template_vault).head_sha()

    with pytest.raises(KnoticaError) as refused:
        _judge(runner, template_vault, branch, recorded=False)

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert VaultVcs(template_vault).head_sha() == before
    assert VaultVcs(template_vault).branch_exists(branch)


def test_a_topic_switched_on_lets_an_unattended_gate_merge(template_vault: Path) -> None:
    switch_topic_on(template_vault, TOPIC)
    runner, _ = _gate(template_vault, NOT_WORSE, principal=THE_SCHEDULED_LOOP)
    branch, _ = _publish(template_vault, "three-pages")

    result = _judge(runner, template_vault, branch)

    assert result.decision is LoopDecision.pass_


def test_a_conflicting_merge_is_aborted_and_the_work_is_kept_under_the_refused_name(
    template_vault: Path,
) -> None:
    vcs = VaultVcs(template_vault)
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, three = _publish(template_vault, "contested", commits=1)
    kept = refused_branch(TOPIC, "contested", run_git(template_vault, "rev-parse", branch).strip())
    contested = template_vault / TOPIC / "contested-0.md"
    contested.write_text("# written on the default branch\n", encoding="utf-8")
    run_git(template_vault, "add", "--", str(contested.relative_to(template_vault)))
    run_git(template_vault, "commit", "-q", "-m", "a person's page")

    result = _judge(runner, template_vault, branch)

    assert result.decision is LoopDecision.fail
    assert "merge_conflicted" in result.message
    assert not vcs.is_merge_in_progress()
    assert vcs.unmerged_paths() == []
    assert run_git(template_vault, "status", "--porcelain") == ""
    assert not vcs.branch_exists(branch)
    assert (
        run_git(template_vault, "rev-parse", kept).strip()
        == run_git(template_vault, "rev-parse", three[-1]).strip()
    )


# --- the work kind: a refusal --------------------------------------------------------------------


def _tip(vault: Path, ref: str) -> str:
    return run_git(vault, "rev-parse", ref).strip()


def _work_commits(vault: Path, ref: str) -> set[str]:
    """The commits ``ref`` holds that the default branch does not."""
    return set(run_git(vault, "rev-list", f"HEAD..{ref}").split())


def _arena_state(vault: Path) -> bytes | None:
    path = vault / arena_state_path(TOPIC)
    return path.read_bytes() if path.is_file() else None


def _refused_name(vault: Path, branch: str, item: str) -> str:
    return refused_branch(TOPIC, item, _tip(vault, branch))


def test_worse_work_is_kept_under_the_refused_name_with_every_commit(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, three = _publish(template_vault, "three-pages")
    kept = _refused_name(template_vault, branch, "three-pages")
    tip = _tip(template_vault, branch)

    result = _judge(runner, template_vault, branch)

    vcs = VaultVcs(template_vault)
    assert result.decision is LoopDecision.fail
    assert result.scalar == WORSE
    assert not vcs.branch_exists(branch)
    assert _tip(template_vault, kept) == tip
    assert set(three) <= _work_commits(template_vault, kept)


def test_worse_work_changes_neither_the_arena_nor_a_page_and_merges_nothing(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    arena, before = _arena_state(template_vault), VaultVcs(template_vault).head_sha()

    _judge(runner, template_vault, branch)

    added = _first_parent_since(template_vault, before)
    changed = [
        path
        for commit in added
        for path in run_git(
            template_vault, "show", "--no-renames", "--name-only", "--format=", commit
        ).split()
    ]
    assert _arena_state(template_vault) == arena
    assert [c for c in added if _is_merge(template_vault, c)] == []
    assert len(added) == 3, "the floors' verdict, its ending and one record of the loop"
    assert [path for path in changed if _is_a_page_or_source(path)] == []
    assert not (template_vault / TOPIC / "three-pages-0.md").exists()


def test_worse_work_no_longer_lists_as_published_and_does_as_refused_awaiting_rework(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    vcs = VaultVcs(template_vault)
    assert [w.item for w in read_flight(vcs, TOPIC).awaiting_gate.items] == ["three-pages"]

    _judge(runner, template_vault, branch)

    flight = read_flight(vcs, TOPIC)
    assert flight.awaiting_gate.items == ()
    (kept,) = flight.awaiting_rework.items
    assert (kept.item, kept.reason) == ("three-pages", "refused")
    assert kept.branch == _refused_name(template_vault, kept.branch, "three-pages")


def test_a_refusal_records_the_gates_verdict_and_removes_the_candidates_cursor_entry(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    seeded = read_loop_state(LocalFSStore(template_vault), TOPIC).mark_processed(
        branch, _tip(template_vault, branch)
    )
    write_loop_state(
        runner._store, runner._root, seeded, title="seed a cursor", principal=TEST_PRINCIPAL
    )

    _judge(runner, template_vault, branch)

    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded.stage is LoopStage.failed
    assert recorded.last_decision is LoopDecision.fail
    assert recorded.last_scalar == WORSE
    assert recorded.candidate_branch is None and recorded.candidate_sha is None
    assert branch not in recorded.cursors
    body = run_git(template_vault, "log", "-1", "--format=%B", "HEAD")
    assert gate_principal(TEST_PRINCIPAL).id in body


def test_the_checkout_stays_on_the_default_branch_after_a_refusal(template_vault: Path) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, _ = _publish(template_vault, "three-pages")
    vcs = VaultVcs(template_vault)

    _judge(runner, template_vault, branch)

    assert vcs.current_branch() == vcs.default_branch()
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_work_changing_the_goal_list_is_refused_as_a_result_and_kept_with_every_commit(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, three = _publish(template_vault, "goal-edit", also=goals_path(TOPIC))
    kept = _refused_name(template_vault, branch, "goal-edit")
    tip = _tip(template_vault, branch)
    before = VaultVcs(template_vault).head_sha()

    result = _judge(runner, template_vault, branch)

    vcs = VaultVcs(template_vault)
    assert result.decision is LoopDecision.fail
    assert goals_path(TOPIC) in result.message
    assert not vcs.branch_exists(branch)
    assert _tip(template_vault, kept) == tip
    assert set(three) <= _work_commits(template_vault, kept)
    assert not vcs.is_merge_in_progress()
    assert [
        c for c in _first_parent_since(template_vault, before) if _is_merge(template_vault, c)
    ] == []
    assert not (template_vault / goals_path(TOPIC)).exists()
    assert list(vcs.list_branch_tips("loop/r/")) == []


def test_a_guard_refusal_is_recorded_with_its_paths_and_lists_as_refused(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, _ = _publish(template_vault, "goal-edit", also=goals_path(TOPIC))
    seeded = read_loop_state(LocalFSStore(template_vault), TOPIC).mark_processed(
        branch, _tip(template_vault, branch)
    )
    write_loop_state(
        runner._store, runner._root, seeded, title="seed a cursor", principal=TEST_PRINCIPAL
    )

    _judge(runner, template_vault, branch)

    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded.stage is LoopStage.failed
    assert recorded.last_decision is LoopDecision.fail
    assert recorded.last_error is not None and goals_path(TOPIC) in recorded.last_error
    assert "merge_guarded" in recorded.last_error
    assert branch not in recorded.cursors
    flight = read_flight(VaultVcs(template_vault), TOPIC)
    assert flight.awaiting_gate.items == ()
    (kept,) = flight.awaiting_rework.items
    assert (kept.item, kept.reason) == ("goal-edit", "refused")


def test_work_published_again_unchanged_after_a_refusal_is_refused_again_without_an_error(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE)
    branch, three = _publish(template_vault, "three-pages")
    kept = _refused_name(template_vault, branch, "three-pages")
    tip = _tip(template_vault, branch)
    _judge(runner, template_vault, branch)
    run_git(template_vault, "branch", branch, tip)

    result = _judge(runner, template_vault, branch)

    vcs = VaultVcs(template_vault)
    assert result.decision is LoopDecision.fail
    assert not vcs.branch_exists(branch)
    assert _tip(template_vault, kept) == tip
    assert set(three) <= _work_commits(template_vault, kept)


def test_a_switched_off_topic_refuses_an_unattended_gate_before_it_renames_the_work(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, WORSE, principal=THE_SCHEDULED_LOOP)
    branch, _ = _publish(template_vault, "three-pages")

    with pytest.raises(KnoticaError) as refused:
        _judge(runner, template_vault, branch)

    assert refused.value.code is ErrorCode.ACCESS_DENIED
    assert VaultVcs(template_vault).branch_exists(branch)


# --- the loop's own pass over a work item ---------------------------------------------------------


def _raced(arena_calls: list[object]) -> Callable[..., float]:
    def _score(*args: object, **kwargs: object) -> float:
        arena_calls.append(args)
        return 0.0

    return _score


def _loop_pass(runner: LoopRunner, vault: Path, branch: str):
    """One pass of the loop over ``branch``: the whole of ``process_candidate``, evaluation and all."""
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    return process_candidate(runner, state, branch, _tip(vault, branch))


def _loop_picks_next(runner: LoopRunner, vault: Path) -> tuple[str, str] | None:
    return next_candidate(runner, read_loop_state(LocalFSStore(vault), TOPIC))


def _fails(_topic: str, _root: Path, _ref: str | None):
    raise RuntimeError("the evaluation of the published work failed")


def test_a_loop_pass_merges_published_work_as_work_and_never_as_a_prompt_candidate(
    template_vault: Path,
) -> None:
    raced: list[object] = []
    runner, _ = _gate(template_vault, NOT_WORSE, arena=_raced(raced))
    branch, three = _publish(template_vault, "three-pages")
    tip = _tip(template_vault, branch)
    before = VaultVcs(template_vault).head_sha()

    result = _loop_pass(runner, template_vault, branch)

    (merge,) = [
        c for c in _first_parent_since(template_vault, before) if _is_merge(template_vault, c)
    ]
    assert result.decision is LoopDecision.pass_
    subject = run_git(template_vault, "log", "-1", "--format=%s", merge).strip()
    assert subject == f"Merge commit '{tip}'"
    assert set(three) <= set(run_git(template_vault, "rev-list", f"{merge}^1..{merge}").split())
    assert list(VaultVcs(template_vault).list_branch_tips("loop/r/")) == []
    assert raced == []


def test_a_loop_pass_over_worse_work_keeps_it_and_never_races_or_deletes_it(
    template_vault: Path,
) -> None:
    raced: list[object] = []
    runner, _ = _gate(template_vault, WORSE, arena=_raced(raced))
    branch, three = _publish(template_vault, "three-pages")
    kept = _refused_name(template_vault, branch, "three-pages")

    result = _loop_pass(runner, template_vault, branch)

    assert result.decision is LoopDecision.fail
    assert raced == []
    assert set(three) <= _work_commits(template_vault, kept)
    assert _loop_picks_next(runner, template_vault) is None


def test_a_loop_pass_over_work_the_guard_refuses_answers_a_result_and_keeps_it(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    branch, three = _publish(template_vault, "goal-edit", also=goals_path(TOPIC))
    kept = _refused_name(template_vault, branch, "goal-edit")

    result = _loop_pass(runner, template_vault, branch)

    assert result.decision is LoopDecision.fail
    assert set(three) <= _work_commits(template_vault, kept)
    assert read_loop_state(LocalFSStore(template_vault), TOPIC).stage is LoopStage.failed
    assert _loop_picks_next(runner, template_vault) is None


def test_work_whose_evaluation_fails_is_kept_under_the_failed_name_and_listed_for_rework(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE, evaluate=_fails)
    branch, three = _publish(template_vault, "three-pages")
    kept = failed_branch(TOPIC, "three-pages", _tip(template_vault, branch))
    before = VaultVcs(template_vault).head_sha()

    result = _loop_pass(runner, template_vault, branch)

    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    flight = read_flight(VaultVcs(template_vault), TOPIC)
    assert result.decision is LoopDecision.fail
    assert "the evaluation of the published work failed" in result.message
    assert set(three) <= _work_commits(template_vault, kept)
    assert (recorded.stage, recorded.candidate_branch) == (LoopStage.failed, None)
    assert "the evaluation of the published work failed" in (recorded.last_error or "")
    assert branch not in recorded.cursors
    assert flight.awaiting_gate.items == ()
    (listed,) = flight.awaiting_rework.items
    assert (listed.item, listed.reason) == ("three-pages", "evaluation_failed")
    assert [
        c for c in _first_parent_since(template_vault, before) if _is_merge(template_vault, c)
    ] == []
    assert _loop_picks_next(runner, template_vault) is None


def test_failed_work_published_again_unchanged_is_picked_and_judged_again(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE, evaluate=_fails)
    branch, _ = _publish(template_vault, "three-pages")
    tip = _tip(template_vault, branch)
    _loop_pass(runner, template_vault, branch)

    run_git(template_vault, "branch", branch, tip)

    assert _loop_picks_next(runner, template_vault) == (branch, tip)


def test_a_loop_pass_leaves_an_open_claim_and_kept_work_alone_and_scans_none_of_them(
    template_vault: Path,
) -> None:
    runner, _ = _gate(template_vault, NOT_WORSE)
    older, _ = _publish(template_vault, "older", commits=1)
    old_tip = _tip(template_vault, older)
    run_git(template_vault, "branch", claim_branch(TOPIC, "old-claim"), old_tip)
    run_git(template_vault, "branch", refused_branch(TOPIC, "kept", old_tip), old_tip)
    run_git(template_vault, "branch", failed_branch(TOPIC, "lost", old_tip), old_tip)
    claim_tip = _tip(template_vault, claim_branch(TOPIC, "old-claim"))
    assert _loop_picks_next(runner, template_vault) == (older, old_tip)

    _loop_pass(runner, template_vault, older)

    assert _tip(template_vault, claim_branch(TOPIC, "old-claim")) == claim_tip
    assert _loop_picks_next(runner, template_vault) is None


@pytest.mark.parametrize(
    ("scalar", "item", "also", "decision", "kept_at"),
    [
        (NOT_WORSE, "three-pages", None, "pass", None),
        (WORSE, "three-pages", None, "fail", refused_branch),
        (NOT_WORSE, "goal-edit", goals_path(TOPIC), "fail", refused_branch),
    ],
    ids=["a pass", "a refusal", "a guard refusal"],
)
def test_the_loops_run_once_answers_a_result_for_published_work(
    vault_config: Path,
    template_vault: Path,
    scalar: float,
    item: str,
    also: str | None,
    decision: str,
    kept_at: Callable[[str, str, str], str] | None,
) -> None:
    runner, _ = _gate(template_vault, scalar)
    branch, three = _publish(template_vault, item, also=also)
    tip = _tip(template_vault, branch)
    stand_in = _stand_in(scalar, [])

    with (
        patch("knotica.core.loop.harness_evaluate", stand_in),
        patch("knotica.mcp_server.tools_vault.harness_evaluate", stand_in),
    ):
        answered = _execute_run_once(runner._store, template_vault, TOPIC, principal=TEST_PRINCIPAL)

    data = answered["data"] if "data" in answered else answered
    assert (data["acted"], data["decision"], data["sha"]) == (True, decision, tip)
    if kept_at is None:
        assert run_git(template_vault, "merge-base", "--is-ancestor", three[-1], "HEAD") == ""
    else:
        assert set(three) <= _work_commits(template_vault, kept_at(TOPIC, item, tip))
