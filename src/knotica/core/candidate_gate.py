"""Candidate-gate path -- poll, classify, evaluate, gate one ``loop/*`` tip.

Extracted from :mod:`knotica.core.loop`'s ``LoopRunner`` methods
(``poll_once``/``_next_candidate``/``_process_candidate``/``_keep``/``_discard``)
to keep the already-large ``loop.py`` (td-008) from growing further. Free
functions taking the driving :class:`~knotica.core.loop.LoopRunner` as an
explicit first parameter, mirroring the precedent set by
:mod:`knotica.core.source_gate`.

``poll_once`` and ``keep`` stay reachable from ``LoopRunner`` through thin
delegator methods on the class itself: ``poll_once`` is the runner's public
API. ``keep`` lands a prompt candidate. A source lands by the same two steps around
its own merge (:func:`bring_result_home`, :func:`record_kept`), because a source
that cannot be merged is refused where a prompt candidate raises.

A verdict's own commit -- the merge of a kept candidate, the record of a
rejected one -- names the gate (:func:`gate_principal`), never whoever started
the run, so what the gate decided is not counted as that person's decision. The
bookkeeping around the verdict (stage changes, the merge-conflict record) stays
the run's.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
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
from knotica.core.vcs import GitError, MachineRecordMergeError, discarded_clone

if TYPE_CHECKING:
    from knotica.core.gate_inputs import RefusalReason
    from knotica.core.loop import EvalOutcome, LoopRunner

# ``merge_or_refuse`` is public but not listed: the writer-floor census reads a helper's name in
# a string as a reference to it, and a listing is not a call that holds the span.
__all__ = [
    "GATE_ID",
    "CannotMerge",
    "GuardRefused",
    "MergeOutcome",
    "Merged",
    "belongs_to_another_topic",
    "bring_result_home",
    "discard",
    "gate_principal",
    "keep",
    "merge_or_abort",
    "next_candidate",
    "poll_once",
    "process_candidate",
    "record_evaluating",
    "record_kept",
]

#: The id every gate verdict records. One word for knotica's loop gate, which
#: judges prompt and source candidates alike; history depends on it, so it never changes.
GATE_ID = "loop-gate"


def gate_principal(run: Principal) -> Principal:
    """The principal of a verdict commit: the gate, on the surface ``run`` came through."""
    return Principal("gate", GATE_ID, run.surface)


def poll_once(runner: "LoopRunner") -> LoopCycleResult:
    """Process at most one unhandled ``loop/*`` tip; no-op when idle or off the default branch."""
    off_default = declined_off_default(runner)
    if off_default is not None:
        return off_default
    state = read_loop_state(runner._store, runner._topic) or empty_loop_state(runner._topic)
    if state.baseline_scalar is None:
        return LoopCycleResult(
            acted=False,
            branch=None,
            sha=None,
            decision=LoopDecision.none,
            scalar=None,
            message="no baseline frozen; call set_baseline first",
        )

    pending = next_candidate(runner, state)
    if pending is None:
        return LoopCycleResult(
            acted=False,
            branch=None,
            sha=None,
            decision=LoopDecision.none,
            scalar=None,
            message=_idle_reason(runner, state),
        )

    branch, sha = pending
    return process_candidate(runner, state, branch, sha)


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


@dataclass(frozen=True)
class CannotMerge:
    """The candidate can never be merged as it stands, and no merge is in progress.

    ``paths`` are what conflicts or what the guard refuses, empty when the two histories share
    no commit; ``detail`` says the cause in words.
    """

    reason: RefusalReason
    paths: tuple[str, ...]
    detail: str


def merge_or_abort(runner: "LoopRunner", ref: str, *, no_ff: bool) -> Merged | CannotMerge:
    """Merge ``ref`` onto the checked-out default branch as the gate, or answer why it cannot be.

    A conflict is aborted, so no pass leaves the vault in the middle of a merge. ``GitError``
    is left for a merge git failed for any other cause: that says nothing about the candidate.
    """
    vcs = runner._vcs
    # Nested in the gate's span, which it reuses; the merge and its abort stand inside one.
    with runner._mutation_span():
        try:
            outcome = merge_or_refuse(runner, ref, no_ff=no_ff, principal=runner.principal)
        except GitError:
            if vcs.is_merge_in_progress():
                conflicted = tuple(vcs.unmerged_paths())
                vcs.abort_merge()
                if conflicted:
                    detail = f"conflicts with the default branch in {', '.join(conflicted)}"
                    return CannotMerge("merge_conflicted", conflicted, detail)
            elif not vcs.merge_bases("HEAD", ref):
                return CannotMerge(
                    "merge_conflicted", (), "shares no history with the default branch"
                )
            raise
    if isinstance(outcome, GuardRefused):
        return CannotMerge("merge_guarded", outcome.paths, outcome.message)
    return outcome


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

    ``git merge`` on a conflict exits non-zero **and leaves the working tree
    mid-merge** -- ``MERGE_HEAD`` set, conflict markers written into tracked
    files. Before this, that state simply propagated: the exception unwound out
    of the cycle and the live vault sat conflicted until some later span called
    :meth:`~knotica.core.vcs.VaultVcs.heal_git_mutation_state`. For an
    unattended watcher that is the wrong shape of failure -- the next thing to
    touch the vault (Obsidian, an MCP tool, a human) sees a broken tree, and
    nothing says why.

    Observed on a real ingest: a candidate branched before the default branch
    gained a metrics generation evaluates to a **colliding** generation number,
    so ``metrics.jsonl`` and ``eval-runs/gen-N/manifest.json`` both conflict on
    merge. The candidate's *content* merged cleanly; only the loop's own
    bookkeeping collided.

    So the merge failure is caught, the merge aborted, the cycle recorded as
    failed, and a typed error raised naming the cause and the way out. The
    candidate branch is left intact and unhandled, so nothing is lost -- a
    refreshed candidate can be re-submitted.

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
    "state, its measurement records or its frozen golden set, or putting a link where "
    "they are read, and re-submit."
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

    "no pending loop branches" covered four different situations, and the
    operator-facing ones are the situations where work exists and the loop
    cannot see it. An unsubmitted ingest and a refused candidate awaiting
    rework both read, to that message, exactly like an idle topic -- so the
    reported session showed ``refused_awaiting_rework: 1`` beside a loop
    reporting nothing pending, with no surface explaining the difference.

    The invisibility itself is correct and is not changed here: ``loop/wip/`` is
    private until :func:`~knotica.core.source_ingest.publish_ingest` renames it,
    which is what guarantees the gate never evaluates a half-written candidate.
    Only the silence about it was wrong.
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
    for branch, sha in _own_tips(runner):
        if state.cursors.get(branch) != sha:
            return branch, sha
    return None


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
    # The gates import this module (for the merge, the principal), so they are imported where
    # they are used.
    from knotica.core import content_gate, source_gate, work_gate

    kind = classify_candidate(branch)
    runner._ensure_union_log_merge()
    if kind == "work":
        work = work_gate.WorkCandidate(runner, branch, sha)
        return content_gate.judge_candidate(runner, state, work)
    if kind == "source":
        refused = source_gate.refuse_unapproved_source(runner, branch, sha)
        if refused is not None:
            return refused
    state = record_evaluating(runner, state, branch, sha)

    try:
        outcome = runner._evaluate(runner._topic, runner._root, sha)
    except Exception as exc:  # noqa: BLE001 — surface into loop-state, keep runner alive
        # Content is kept under a root of its own, never left at ``loop/c/`` to be picked
        # first on every pass.
        if kind == "source":
            return source_gate.handle_source_eval_failure(runner, branch, sha, exc)
        return _record_eval_failure(runner, state, branch, sha, exc)

    with discarded_clone(outcome.clone_root):
        # A source candidate (an ingested gap-fill source, named
        # ``loop/c/<topic>/source-<id8>``) is gated separately and is NEVER raced
        # through the arena: content dilution is not prompt-fixable, and racing
        # could surface a prompt that masks it. The orchestration lives in
        # ``source_gate`` to keep it out of this file.
        if kind == "source":
            return source_gate.gate_source_candidate(runner, branch, sha, outcome)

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


def record_evaluating(runner: "LoopRunner", state: LoopState, branch: str, sha: str) -> LoopState:
    """Record that ``branch`` is being evaluated at ``sha``; return the state as recorded."""
    return write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.evaluating,
                "candidate_branch": branch,
                "candidate_sha": sha,
                "last_error": None,
            }
        ),
        title=f"evaluating {branch}",
        principal=runner.principal,
    )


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

    A scalar is only comparable under the instrument that produced it. Three
    other consumers of ``baseline_scalar`` already treat a mismatch as
    inadmissible -- ``loop_state.compute_gate`` returns ``unknown``,
    ``status._baseline_unreachable`` bails, and ``observe_default`` re-freezes.
    This is the fourth, and the only one that merges or reverts branches: a
    formula bump that merely rescaled the ruler must not be read as the
    candidate having got better or worse.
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

    Deliberately *not* an exception -- this is a steady-state condition that
    persists until a human re-freezes, and raising it every tick would kill an
    unattended watcher. The candidate is marked processed so the refusal costs
    exactly one eval rather than one per tick; re-submitting it after the
    rebaseline re-gates it.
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
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                "last_scalar": float(outcome.scalar),
                "last_generation": int(outcome.generation),
                "last_harness_version": outcome.harness_version,
                "last_decision": LoopDecision.none,
                "candidate_branch": None,
                "candidate_sha": None,
                "last_error": message,
            }
        ).mark_processed(branch, sha),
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
            state.model_copy(
                update={
                    "stage": LoopStage.passed,
                    "last_scalar": float(outcome.scalar),
                    "last_generation": int(outcome.generation),
                    "last_harness_version": outcome.harness_version,
                    "last_decision": LoopDecision.pass_,
                    "candidate_branch": None,
                    "candidate_sha": None,
                    "last_error": None,
                }
            ).mark_processed(branch, sha),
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
            state.model_copy(
                update={
                    "stage": LoopStage.failed,
                    "last_scalar": float(outcome.scalar),
                    "last_generation": int(outcome.generation),
                    "last_harness_version": outcome.harness_version,
                    "last_decision": LoopDecision.fail,
                    "candidate_branch": None,
                    "candidate_sha": None,
                    "last_error": None,
                }
            ).mark_processed(branch, sha),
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
