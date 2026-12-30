"""Candidate-gate path -- poll, classify, evaluate, gate one ``loop/*`` tip.

Free functions over the driving :class:`~knotica.core.loop.LoopRunner`, kept out of the
already-large ``loop.py`` (td-008).

``poll_once`` and ``keep`` stay reachable from ``LoopRunner`` through thin
delegator methods on the class itself: ``poll_once`` is the runner's public
API. ``keep`` lands a prompt candidate. Published work and sources go through
:func:`knotica.core.content_gate.judge_candidate` instead: they never race in the arena, which
could surface a prompt that hides what their content did, and one that cannot be merged is
refused where a prompt candidate raises. A source shares ``keep``'s two steps around its merge
(:func:`bring_result_home`, :func:`record_kept`).

A verdict's own commit -- the merge of a kept candidate, the record of a
rejected one -- names the gate (:func:`gate_principal`), never whoever started
the run, so what the gate decided is not counted as that person's decision. The
bookkeeping around the verdict (stage changes, the merge-conflict record) stays
the run's.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from knotica.core.branch_namespaces import (
    QUARANTINE_BRANCH_PREFIX,
    RESULT_BRANCH_PREFIX,
    WIP_BRANCH_PREFIX,
    candidate_topic,
    classify_candidate,
)
from knotica.core.best_effort import best_effort
from knotica.core.comparison import Member, passes
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_observe import declined_off_default
from knotica.core.loop_state import (
    LoopDecision,
    LoopStage,
    LoopState,
    empty_loop_state,
    read_loop_state,
    verdict_against,
    write_loop_state,
)
from knotica.core.operation_classes import MergeOperation
from knotica.core.principal import Principal
from knotica.core.topics import is_topic
from knotica.core.vcs import MachineRecordMergeError, discarded_clone

if TYPE_CHECKING:
    from knotica.core.loop import EvalOutcome, LoopRunner

# ``merge_or_refuse`` is public but not listed: the writer-floor census reads a helper's name in
# a string as a reference to it, and a listing is not a call that holds the span.
__all__ = [
    "GATE_ID",
    "GuardRefused",
    "MergeOutcome",
    "Merged",
    "belongs_to_another_topic",
    "bring_result_home",
    "discard",
    "gate_principal",
    "keep",
    "next_candidate",
    "poll_once",
    "process_candidate",
    "record_kept",
]

#: The id every gate verdict records. One word for knotica's loop gate, which
#: judges prompt and source candidates alike; history depends on it, so it never changes.
GATE_ID = "loop-gate"


def gate_principal(run: Principal) -> Principal:
    """The principal of a verdict commit: the gate, on the surface ``run`` came through."""
    return Principal("gate", GATE_ID, run.surface)


def poll_once(runner: "LoopRunner") -> LoopCycleResult:
    """Process at most one unhandled ``loop/*`` tip; no-op when idle or off the default branch.

    With no frozen baseline, only a content candidate with no verdict yet is taken up: the floors
    judge it and nothing is evaluated.
    """
    off_default = declined_off_default(runner)
    if off_default is not None:
        return off_default
    state = read_loop_state(runner._store, runner._topic) or empty_loop_state(runner._topic)
    if state.baseline_scalar is None:
        pending = _next_to_judge(runner, state)
        if pending is None:
            return _idle("no baseline frozen; call set_baseline first")
    else:
        pending = next_candidate(runner, state)
        if pending is None:
            return _idle(_idle_reason(runner, state))

    branch, sha = pending
    return process_candidate(runner, state, branch, sha)


def _idle(message: str) -> LoopCycleResult:
    return LoopCycleResult(
        acted=False,
        branch=None,
        sha=None,
        decision=LoopDecision.none,
        scalar=None,
        message=message,
        evaluation_asked=False,
    )


@dataclass(frozen=True)
class Merged:
    """The gate's merge landed; ``commit`` is the default branch's new tip."""

    commit: str


@dataclass(frozen=True)
class GuardRefused:
    """The merge guard refused the branch, and no merge is in progress.

    ``paths`` are the protected locations the branch would have changed and ``message``
    says what each is (``<path> (<what>)``, joined by ``; ``). ``error`` is the guard's
    own exception, kept so a caller that raises can chain it as the cause.
    """

    paths: tuple[str, ...]
    message: str
    error: MachineRecordMergeError


MergeOutcome = Merged | GuardRefused


def merge_or_refuse(
    runner: "LoopRunner", ref: str, *, no_ff: bool, principal: Principal
) -> MergeOutcome:
    """Merge ``ref`` onto the checked-out default branch as the gate; answer a guard refusal.

    The merge commit names the gate, not ``principal``, the run's. ``no_ff`` forces a merge
    commit even where a fast-forward would do. A refusal by the merge guard is a result, so
    a caller that must keep its branch can; a conflict is not, and raises as the vcs does,
    with the merge left in progress for the caller to abort.
    """
    try:
        commit = runner._vcs.merge_branch(
            ref,
            principal=gate_principal(principal),
            operation=MergeOperation.GATE_MERGE,
            ff_only=False,
            no_ff=no_ff,
        )
    except MachineRecordMergeError as exc:
        return GuardRefused(exc.paths, _refused_text(exc), exc)
    return Merged(commit)


def _refused_text(refusal: MachineRecordMergeError) -> str:
    return "; ".join(f"{path} ({what})" for path, what in refusal.refused)


def _merge_or_leave_clean(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    result_branch: str,
    *,
    principal: Principal,
) -> None:
    """Merge the eval tip onto the default branch, or leave no wreckage behind.

    ``git merge`` on a conflict exits non-zero **and leaves the working tree mid-merge**, and an
    unattended watcher must not hand that tree to the next thing that touches the vault. So the
    merge is aborted, the cycle recorded as failed, and a typed error raised that names the cause
    and the way out. The candidate branch is left, so a refreshed candidate can be re-submitted.

    The merge is the gate's verdict and names the gate; the failure record names
    ``principal``, the run's.
    """
    try:
        outcome = merge_or_refuse(runner, result_branch, no_ff=False, principal=principal)
    except Exception as exc:
        conflicted = _abort_and_report(runner)
        write_loop_state(
            runner._store,
            runner._root,
            state.model_copy(
                update={
                    "stage": LoopStage.failed,
                    "last_decision": LoopDecision.fail,
                    "last_error": f"merge of {result_branch} conflicted: {conflicted}",
                }
            ),
            title=f"merge conflict on {branch}",
            principal=principal,
        )
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"merging {result_branch!r} onto the default branch conflicted on "
            f"{conflicted or 'unknown paths'}; the merge was aborted and the vault "
            "left clean. The candidate branch is untouched and still pending.",
            fix=(
                "This happens when the candidate was branched before the default "
                "branch gained a metrics generation, so the candidate's eval writes "
                "a colliding generation number. Refresh the candidate against the "
                "default branch and re-submit."
            ),
        ) from exc
    if isinstance(outcome, GuardRefused):
        raise _record_refusal(
            runner, state, branch, outcome.error, principal=principal
        ) from outcome.error


#: The way out of a guard refusal, recorded in the loop state and raised alike.
_REFUSAL_WAY_OUT = (
    "Rebuild the candidate from the default branch without changing a topic's loop "
    "state, its measurement records, its verdict records, its floors' switch or its frozen "
    "golden set, or putting a link where they are read, and re-submit."
)


def _record_refusal(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    refusal: MachineRecordMergeError,
    *,
    principal: Principal,
) -> KnoticaError:
    """Record the guard's refusal as a failed cycle; return the error naming what it refused.

    A refused merge is never left in progress (the guard aborts any merge it began), so
    there is nothing to abort here.
    """
    refused = _refused_text(refusal)
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                "last_decision": LoopDecision.fail,
                "last_error": f"merge of {refusal.branch} refused: it brings in {refused}. "
                + _REFUSAL_WAY_OUT,
            }
        ),
        title=f"merge refused on {branch}",
        principal=principal,
    )
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"refused to merge {refusal.branch!r} onto the default branch: it brings in {refused}, "
        "which only knotica's own writers change, on the default branch. Nothing was merged; "
        "the candidate branch is untouched and still pending.",
        fix=_REFUSAL_WAY_OUT,
    )


def _abort_and_report(runner: "LoopRunner") -> str:
    """Abort the in-flight merge; return the conflicted paths for the message.

    Best-effort by necessity: this runs on the failure path, and an abort that
    itself fails must not replace the merge error with its own.
    """
    conflicted: list[str] = []
    with best_effort():
        conflicted = runner._vcs.unmerged_paths()
    with best_effort():
        if runner._vcs.is_merge_in_progress():
            runner._vcs.abort_merge()
    return ", ".join(conflicted)


def _idle_reason(runner: "LoopRunner", state: LoopState) -> str:
    """Say *why* there is nothing to gate, not merely that there is nothing.

    An unsubmitted ingest and a refused candidate awaiting rework are work the loop cannot see,
    and must not read like an idle topic. That they are invisible is correct: ``loop/wip/`` is
    private until :func:`~knotica.core.source_ingest.publish_ingest` renames it, so the gate
    never evaluates a half-written candidate.
    """
    with best_effort():
        if any(True for _ in runner._vcs.list_branch_tips(WIP_BRANCH_PREFIX)):
            return (
                "no pending loop branches; an ingest session is open but not submitted "
                "(finish it with source_ingest_submit mode=apply -- a WIP candidate is "
                "deliberately invisible to the gate until then)"
            )
        if any(True for _ in runner._vcs.list_branch_tips(QUARANTINE_BRANCH_PREFIX)):
            return (
                "no pending loop branches; a refused candidate is quarantined and awaiting "
                "rework (re-open it with source_ingest_open to resume, then resubmit)"
            )
        if any(True for _ in _own_tips(runner)):
            return "no pending loop branches; every candidate has already been gated"
    return "no pending loop branches"


def next_candidate(runner: "LoopRunner", state: LoopState) -> tuple[str, str] | None:
    """First of this runner's own tips (:func:`_own_tips`) whose SHA is not in ``state.cursors``."""
    return next(_unhandled_tips(runner, state), None)


def _next_to_judge(runner: "LoopRunner", state: LoopState) -> tuple[str, str] | None:
    """The content candidate a pass with no baseline takes up; a prompt candidate has no floors."""
    from knotica.core.content_verdict import first_unjudged  # it imports this module

    content = (
        (branch, sha)
        for branch, sha in _unhandled_tips(runner, state)
        if classify_candidate(branch) in ("work", "source")
    )
    return first_unjudged(runner, content)


def _unhandled_tips(runner: "LoopRunner", state: LoopState) -> Iterator[tuple[str, str]]:
    return ((branch, sha) for branch, sha in _own_tips(runner) if state.cursors.get(branch) != sha)


def _own_tips(runner: "LoopRunner") -> Iterator[tuple[str, str]]:
    """The tips under the runner's prefix but the default branch's, another topic's passed over.

    Passed over, a candidate is neither recorded nor evaluated: its own topic's runner judges it.
    """
    default = runner._vcs.default_branch()
    for branch, sha in runner._vcs.list_branch_tips(runner._prefix):
        if branch != default and not belongs_to_another_topic(runner, branch):
            yield branch, sha


def belongs_to_another_topic(runner: "LoopRunner", branch: str) -> bool:
    """Whether ``branch`` is a candidate of another topic of the vault than the runner's.

    A runner evaluates only its own topic, so it judges only its own topic's candidates. A source
    candidate and published work carry their topic by their name's form; any other candidate
    under ``loop/c/<name>/...`` is another topic's only when ``<name>`` is a topic of the vault.
    A candidate whose name carries no topic of the vault is the runner's to judge, as before.
    """
    named = candidate_topic(branch)
    if named is None or named == runner._topic:
        return False
    if classify_candidate(branch) in ("source", "work"):
        return True
    return is_topic(runner._store, named)


def process_candidate(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str
) -> LoopCycleResult:
    """Evaluate → gate → merge or revert one candidate tip."""
    # The gates import this module, so they are imported where they are used.
    from knotica.core.content_gate import judge_candidate, record_evaluating
    from knotica.core.source_gate import SourceCandidate
    from knotica.core.work_gate import WorkCandidate

    kind = classify_candidate(branch)
    runner._ensure_union_log_merge()
    if kind == "work":
        return judge_candidate(runner, state, WorkCandidate(runner, branch, sha))
    if kind == "source":
        return judge_candidate(runner, state, SourceCandidate(runner, branch, sha))
    state = record_evaluating(runner, state, branch, sha)
    return replace(_judge_prompt_candidate(runner, state, branch, sha), evaluation_asked=True)


def _judge_prompt_candidate(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str
) -> LoopCycleResult:
    """Evaluate a prompt candidate, then merge it, race a better one, or revert it."""
    try:
        outcome = runner._evaluate(runner._topic, runner._root, sha)
    except Exception as exc:  # noqa: BLE001 — surface into loop-state, keep runner alive
        return _record_eval_failure(runner, state, branch, sha, exc)

    with discarded_clone(outcome.clone_root):
        # Decide against the baseline stored now, under the lock, not the one read before
        # the evaluation: a person may have set one meanwhile. The refusal, the keep and
        # the discard record inside this span; a race holds no lock for minutes, so it runs
        # after the span, held to the state captured in it.
        with runner._mutation_span():
            stored_now = read_loop_state(runner._store, runner._topic) or empty_loop_state(
                runner._topic
            )
            # A reading under another instrument than the baseline's is not compared
            # with it at all: cross-instrument scalars are incomparable.
            stale = _stale_baseline_instrument(stored_now, outcome)
            if stale is not None:
                return _refuse_stale_baseline(runner, stored_now, branch, sha, outcome, stale)
            if _holds_the_baseline(runner, stored_now, outcome):
                return runner._keep(stored_now, branch, sha, outcome)
            if not (runner._arena_enabled and runner._arena_score is not None):
                return discard(runner, stored_now, branch, sha, outcome)
        return runner._race_then_resolve(stored_now, branch, sha, outcome)


def _holds_the_baseline(runner: "LoopRunner", stored: LoopState, outcome: "EvalOutcome") -> bool:
    """Whether the candidate's reading is not worse than the stored baseline.

    The golden set in force is read here, inside the span that decides, so the band's
    applicability is judged on it; a baseline that is cleared compares as zero.
    """
    verdict = verdict_against(
        Member.PROMPT_CANDIDATE_GATE,
        stored,
        reading=float(outcome.scalar),
        reference=float(stored.baseline_scalar or 0.0),
        golden_in_force=runner._golden_manifest_sha(),
    )
    return passes(Member.PROMPT_CANDIDATE_GATE, verdict)


def _record_eval_failure(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str, exc: Exception
) -> LoopCycleResult:
    """Record the failed evaluation and mark the tip processed, so it costs one eval, not one per tick."""
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                "last_error": str(exc),
                "last_decision": LoopDecision.fail,
            }
        ).mark_processed(branch, sha),
        title=f"eval error on {branch}",
        principal=runner.principal,
    )
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.fail,
        scalar=None,
        message=f"eval failed: {exc}",
    )


def _stale_baseline_instrument(state: LoopState, outcome: "EvalOutcome") -> str | None:
    """The frozen baseline's instrument when it no longer matches, else ``None``.

    A scalar is only comparable under the instrument that produced it: a formula bump that
    merely rescaled the ruler must not be read as the candidate having got better or worse.
    """
    frozen = state.baseline_harness_version
    if not frozen or not outcome.harness_version or frozen == outcome.harness_version:
        return None
    return frozen


def _refuse_stale_baseline(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
    frozen_instrument: str,
) -> LoopCycleResult:
    """Neither merge nor revert: record the measurement, name the way out.

    Not an exception: this persists until a person re-freezes, and raising it every tick would
    kill an unattended watcher. Marked processed, the candidate costs one eval, not one per tick.
    """
    message = (
        f"gate refused: baseline {float(state.baseline_scalar or 0.0):.4f} was frozen under "
        f"instrument {frozen_instrument!r} but this candidate measured "
        f"{float(outcome.scalar):.4f} under {outcome.harness_version!r}; "
        "cross-instrument scalars are not comparable"
    )
    write_loop_state(
        runner._store,
        runner._root,
        _ended(state, branch, sha, outcome, LoopStage.failed, LoopDecision.none, error=message),
        title=f"gate refused {branch}: stale baseline instrument",
        # The only record of a gate refusal is the gate's verdict, as in ``discard``.
        principal=gate_principal(runner.principal),
    )
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.none,
        scalar=float(outcome.scalar),
        message=(
            f"{message}. Re-freeze the bar under the current instrument with "
            "`improve action=loop loop_action=rebaseline mode=latest`, then re-submit "
            "the candidate."
        ),
    )


def _ended(
    state: LoopState,
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
    stage: LoopStage,
    decision: LoopDecision,
    *,
    error: str | None = None,
) -> LoopState:
    """``state`` once the evaluated candidate has its verdict: its reading held, its tip handled."""
    return state.model_copy(
        update={
            "stage": stage,
            "last_scalar": float(outcome.scalar),
            "last_generation": int(outcome.generation),
            "last_harness_version": outcome.harness_version,
            "last_decision": decision,
            "candidate_branch": None,
            "candidate_sha": None,
            "last_error": error,
        }
    ).mark_processed(branch, sha)


def keep(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str, outcome: "EvalOutcome"
) -> LoopCycleResult:
    """Fetch eval tip → FF-merge onto default branch → mark passed."""
    # One atomic span: the fetch/checkout/merge/delete sequence and the
    # pass-recording state write must not interleave with a concurrent pass's
    # own git steps on this working tree.
    with runner._mutation_span():
        state, result_branch = bring_result_home(runner, state, branch, sha, outcome)
        _merge_or_leave_clean(runner, state, branch, result_branch, principal=runner.principal)
        return record_kept(runner, state, branch, sha, outcome, result_branch)


def bring_result_home(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str, outcome: "EvalOutcome"
) -> tuple[LoopState, str]:
    """Record that ``branch`` is merging and fetch its evaluated tip into its result branch.

    Leaves the default branch checked out; returns the recorded state and the result branch.
    """
    with runner._mutation_span():
        state = write_loop_state(
            runner._store,
            runner._root,
            state.model_copy(update={"stage": LoopStage.merging}),
            title=f"merging {branch}",
            principal=runner.principal,
        )
        result_branch = f"{RESULT_BRANCH_PREFIX}{sha[:12]}"
        # A pass that ended before its merge leaves its own evaluation of this commit under the
        # name, and git refuses to fetch another over it.
        runner._safe_delete_branch(result_branch)
        # Pull the clone tip (includes the eval metrics commit) onto the source.
        runner._vcs.fetch_ref_from(outcome.clone_root, "HEAD", result_branch)
        runner._vcs.checkout_branch(runner._vcs.default_branch())
    return state, result_branch


def record_kept(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
    result_branch: str,
) -> LoopCycleResult:
    """Drop the merged candidate's name, push, prune, and record the pass."""
    default = runner._vcs.default_branch()
    with runner._mutation_span():
        # Candidate is consumed; drop it so the watch does not re-fire.
        runner._safe_delete_branch(branch)
        if runner._push_remote:
            runner._vcs.push(runner._push_remote, default)
            runner._vcs.push(runner._push_remote, result_branch)
        runner._prune_result_branches()

        write_loop_state(
            runner._store,
            runner._root,
            _ended(state, branch, sha, outcome, LoopStage.passed, LoopDecision.pass_),
            title=f"kept {branch} scalar={outcome.scalar:.4f}",
            principal=runner.principal,
        )
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.pass_,
        scalar=float(outcome.scalar),
        message=f"passed gate; merged {result_branch} into {default}",
    )


def discard(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str, outcome: "EvalOutcome"
) -> LoopCycleResult:
    """Delete the candidate branch; leave default branch untouched."""
    # One atomic span: the checkout/delete and the fail-recording state write
    # must not interleave with a concurrent pass's git steps on this tree.
    with runner._mutation_span():
        state = write_loop_state(
            runner._store,
            runner._root,
            state.model_copy(update={"stage": LoopStage.reverting}),
            title=f"reverting {branch}",
            principal=runner.principal,
        )
        default = runner._vcs.default_branch()
        if runner._vcs.current_branch() == branch:
            runner._vcs.checkout_branch(default)
        runner._safe_delete_branch(branch)

        write_loop_state(
            runner._store,
            runner._root,
            _ended(state, branch, sha, outcome, LoopStage.failed, LoopDecision.fail),
            title=f"reverted {branch} scalar={outcome.scalar:.4f}",
            # The record of a rejected candidate is the gate's verdict, not the run's.
            principal=gate_principal(runner.principal),
        )
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.fail,
        scalar=float(outcome.scalar),
        message=f"failed gate; deleted {branch}",
    )
