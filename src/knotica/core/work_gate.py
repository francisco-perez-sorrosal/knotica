"""Work-candidate gate -- judge a session's published work once, at its tip.

A ``work`` candidate is the work of one session, published by ``end`` at
``loop/c/<topic>/work-<item>.<sha12>``. :func:`gate_work_candidate` judges it as the loop
judges any candidate, on the evaluation of its tip, and then differs from the other kinds:

* **one merge commit.** A pass merges the published tip with ``--no-ff``, so the first-parent
  line gains one commit that holds every commit of the work, whether or not a fast-forward was
  possible. The gate's own loop-state records are the only other commits it adds, and they
  change no page or source of the topic.
* **never the arena, never a prune.** Content is not prompt-fixable, as for a source
  candidate, and the work's branches live outside every prefix a prune lists.
* **a refusal keeps the work.** Worse work, work the merge guard refuses and work whose merge
  conflicts with the default branch are renamed to ``work/refused/<topic>/<item>.<sha12>`` with
  every commit, and answer a result, never an error.
* **only its own topic's, only on the default branch.** :func:`work_turn` says whether a
  published branch is the runner's to judge now; a pass over any other leaves it unjudged.
* **no suggestion and no training set.** A work item is no gap's source: nothing is stamped
  and nothing grows.
* **always compared.** The reading is judged under the source gate's comparison member through
  :func:`~knotica.core.source_gate.holds_the_baseline`: no instrument exemption, no re-freeze.

Every final verdict removes the candidate's cursor entry in the one loop-state commit that
records it, so a republication of an unchanged tip, which has the same name, is judged again.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from knotica.core.autonomy import Acting, refuse_if_switched_off
from knotica.core.branch_namespaces import (
    CANDIDATE_BRANCH_PREFIX,
    failed_branch,
    refused_branch,
    work_item_from_leaf,
)
from knotica.core.candidate_gate import GuardRefused, gate_principal, merge_or_refuse
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import (
    LoopDecision,
    LoopStage,
    LoopState,
    read_loop_state,
    write_loop_state,
)
from knotica.core.source_gate import _require_default_checkout, holds_the_baseline
from knotica.core.vcs import GitError

if TYPE_CHECKING:
    from knotica.core.loop import EvalOutcome, LoopRunner

__all__ = ["WorkTurn", "gate_work_candidate", "handle_work_eval_failure", "work_turn"]

#: Whether published work is this runner's to judge now: ``now``, or what it waits for.
WorkTurn = Literal["now", "another_topic", "default_branch"]

RefusalReason = Literal["worse", "merge_guarded", "merge_conflicted", "evaluation_failed"]


def work_turn(runner: "LoopRunner", branch: str) -> WorkTurn:
    """Whether the published ``branch`` is this runner's to judge now, by name and checkout alone.

    A runner evaluates only its own topic's work, and records the verdict on the checked-out
    branch, so the vault must be on its default branch. The guards of the gate stay as the
    second line when it is called directly.
    """
    if _topic_of(branch) != runner._topic:
        return "another_topic"
    if runner._vcs.current_branch() != runner._vcs.default_branch():
        return "default_branch"
    return "now"


def gate_work_candidate(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    sha: str,
    outcome: "EvalOutcome",
) -> LoopCycleResult:
    """Judge one already-evaluated work candidate: merge it as one commit when not worse.

    A person may set the baseline by hand while the candidate evaluates, so the gate decides
    against the state stored now, under the lock; ``state`` is the fallback when none is
    stored. The merge and the record that follows share one span.
    """
    topic = _topic_of(branch)
    with runner._mutation_span():
        # The span acted for the runner's topic; the merge and the record that follow change
        # the candidate's, whose switch is its own.
        refuse_if_switched_off(runner._vcs, Acting(runner.principal, topic))
        stored_now = read_loop_state(runner._store, runner._topic) or state
        if not holds_the_baseline(runner, stored_now, outcome):
            detail = f"scalar {outcome.scalar:.4f} is worse than the baseline"
            return _keep_refused(runner, stored_now, branch, sha, outcome, "worse", detail)
        return _pass(runner, stored_now, branch, sha, outcome)


def handle_work_eval_failure(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str, exc: BaseException
) -> LoopCycleResult:
    """End a publication whose evaluation raised: keep the work under the failed root.

    Left at ``loop/c/`` the branch would be picked first by name on every pass and starve
    the queue. Kept at ``work/failed/``, it awaits rework, or republication unchanged to be
    judged again.
    """
    with runner._mutation_span():
        refuse_if_switched_off(runner._vcs, Acting(runner.principal, _topic_of(branch)))
        stored_now = read_loop_state(runner._store, runner._topic) or state
        return _keep_refused(runner, stored_now, branch, sha, None, "evaluation_failed", str(exc))


def _topic_of(branch: str) -> str:
    return branch.removeprefix(CANDIDATE_BRANCH_PREFIX).partition("/")[0]


def _item_of(branch: str) -> str:
    leaf = branch.removeprefix(CANDIDATE_BRANCH_PREFIX).partition("/")[2]
    return work_item_from_leaf(leaf)[0]


def _pass(
    runner: "LoopRunner", state: LoopState, branch: str, sha: str, outcome: "EvalOutcome"
) -> LoopCycleResult:
    """Merge the evaluated tip, drop its candidate name, and record the one verdict."""
    # Nested in the gate's span, which it reuses; each ref move stands inside one of its own.
    with runner._mutation_span():
        # The merge lands on the checked-out branch, and so does the record after it: a vault
        # a person has moved off the default branch merges nothing.
        _require_default_checkout(runner)
        refusal = _merge_tip(runner, sha)
        if refusal is not None:
            return _keep_refused(runner, state, branch, sha, outcome, *refusal)
        runner._safe_delete_branch(branch)
        _record_verdict(
            runner,
            state,
            branch,
            outcome,
            stage=LoopStage.passed,
            decision=LoopDecision.pass_,
            title=f"kept {branch} scalar={outcome.scalar:.4f}",
        )
        # The default branch alone: this kind has no result branch.
        if runner._push_remote:
            runner._vcs.push(runner._push_remote, runner._vcs.default_branch())
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.pass_,
        scalar=float(outcome.scalar),
        message=f"passed gate; merged {branch} into {runner._vcs.default_branch()}",
    )


def _merge_tip(runner: "LoopRunner", sha: str) -> tuple[RefusalReason, str] | None:
    """Merge the tip as one commit; the reason and detail when it is refused, else ``None``.

    A conflict leaves the merge in progress, and no pass may leave the vault that way.
    """
    # Nested in the gate's span, which it reuses; the merge and its abort stand inside one.
    with runner._mutation_span():
        try:
            merged = merge_or_refuse(runner, sha, no_ff=True, principal=runner.principal)
        except GitError:
            if not runner._vcs.is_merge_in_progress():
                raise
            conflicted = ", ".join(runner._vcs.unmerged_paths())
            runner._vcs.abort_merge()
            return "merge_conflicted", f"conflicts with the default branch in {conflicted}"
    if isinstance(merged, GuardRefused):
        return "merge_guarded", merged.message
    return None


def _keep_refused(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    sha: str,
    outcome: "EvalOutcome | None",
    reason: RefusalReason,
    detail: str,
) -> LoopCycleResult:
    """Rename the work to its refused or failed name, every commit kept, and record the verdict.

    ``outcome`` is ``None`` when the evaluation produced none.
    """
    root = failed_branch if reason == "evaluation_failed" else refused_branch
    kept = root(_topic_of(branch), _item_of(branch), sha)
    # Nested in the gate's span, which it reuses; the rename stands inside one of its own.
    with runner._mutation_span():
        _require_default_checkout(runner)
        if runner._vcs.branch_exists(kept):
            # The same tip was refused before and published again: it is already kept there.
            runner._safe_delete_branch(branch)
        else:
            runner._vcs.publish_branch(branch, kept)
        _record_verdict(
            runner,
            state,
            branch,
            outcome,
            stage=LoopStage.failed,
            decision=LoopDecision.fail,
            title=f"work refused ({reason}) {branch}{_reading_note(outcome)}",
            error=f"{reason}: {detail}",
        )
    return LoopCycleResult(
        acted=True,
        branch=branch,
        sha=sha,
        decision=LoopDecision.fail,
        scalar=None if outcome is None else float(outcome.scalar),
        message=f"work refused ({reason}: {detail}); kept at {kept}",
    )


def _reading_note(outcome: "EvalOutcome | None") -> str:
    return "" if outcome is None else f" scalar={outcome.scalar:.4f}"


def _record_verdict(
    runner: "LoopRunner",
    state: LoopState,
    branch: str,
    outcome: "EvalOutcome | None",
    *,
    stage: LoopStage,
    decision: LoopDecision,
    title: str,
    error: str | None = None,
) -> None:
    """The one loop-state commit of a final verdict: the gate's, with the cursor entry removed."""
    cursors = {name: tip for name, tip in state.cursors.items() if name != branch}
    # An evaluation that raised leaves the last reading as it was.
    reading = (
        {}
        if outcome is None
        else {
            "last_scalar": float(outcome.scalar),
            "last_generation": int(outcome.generation),
            "last_harness_version": outcome.harness_version,
        }
    )
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": stage,
                **reading,
                "last_decision": decision,
                "candidate_branch": None,
                "candidate_sha": None,
                "last_error": error,
                "cursors": cursors,
            }
        ),
        title=title,
        principal=gate_principal(runner.principal),
    )
