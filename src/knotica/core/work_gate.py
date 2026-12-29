"""How a session's published work lands on the wiki, and how it is kept when refused.

A ``work`` candidate is the work of one session, published by ``end`` at
``loop/c/<topic>/work-<item>.<sha12>``. The one order of the content gate
(:mod:`knotica.core.content_gate`) judges it on the evaluation of its tip;
:class:`WorkCandidate` is what this kind does its own way:

* **one merge commit.** A pass merges the published tip with ``--no-ff``, so the first-parent
  line gains one commit that holds every commit of the work, whether or not a fast-forward was
  possible. The gate's own loop-state records are the only other commits it adds, and they
  change no page or source of the topic.
* **never a prune.** The work's branches live outside every prefix a prune lists.
* **a refusal keeps the work.** Worse work, work the merge guard refuses and work that conflicts
  with the default branch or shares no history with it are renamed to ``work/refused/<topic>/<item>.<sha12>`` with
  every commit, and work whose evaluation failed to ``work/failed/...``. Either awaits rework,
  or republication unchanged to be judged again.
* **only its own topic's.** The candidate scan passes over another topic's work
  (:func:`~knotica.core.candidate_gate.belongs_to_another_topic`).
* **no suggestion and no training set.** A work item is no gap's source: nothing is looked up
  before it is evaluated, nothing is stamped and nothing grows.
* **always compared.** The reading is judged under the source gate's comparison member through
  :func:`~knotica.core.source_gate.holds_the_baseline`: no instrument exemption, no re-freeze.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from knotica.core.branch_namespaces import (
    CANDIDATE_BRANCH_PREFIX,
    failed_branch,
    refused_branch,
    work_item_from_leaf,
)
from knotica.core.candidate_gate import CannotMerge, merge_or_abort
from knotica.core.content_gate import (
    Kept,
    Landed,
    Refusal,
    end_evaluated,
    end_failed,
    record_verdict,
)
from knotica.core.loop_state import LoopDecision, LoopStage, LoopState
from knotica.core.source_gate import merge_not_made
from knotica.core.vcs import GitError

if TYPE_CHECKING:
    from knotica.core.loop import EvalOutcome, LoopCycleResult, LoopRunner

__all__ = ["WorkCandidate", "gate_work_candidate", "handle_work_eval_failure"]


@dataclass(frozen=True)
class WorkCandidate:
    """Published work waiting at ``branch``, judged at its tip ``sha``."""

    runner: LoopRunner
    branch: str
    sha: str

    @property
    def topic(self) -> str:
        return self._named[0]

    @property
    def _named(self) -> tuple[str, str]:
        """The topic and the work item the branch's name carries."""
        topic, _, leaf = self.branch.removeprefix(CANDIDATE_BRANCH_PREFIX).partition("/")
        return topic, work_item_from_leaf(leaf)[0]

    def refused_before(self) -> None:
        """Nothing: no approval stands behind work, so none can be missing."""

    def land(self, state: LoopState, outcome: EvalOutcome) -> Landed | Refusal:
        """Merge the evaluated tip, drop its candidate name, and record the one verdict."""
        runner, branch = self.runner, self.branch
        # Nested in the gate's span, which it reuses; each ref move stands inside one of its own.
        with runner._mutation_span():
            try:
                merged = merge_or_abort(runner, self.sha, no_ff=True)
            except GitError as exc:
                raise merge_not_made(runner, state, branch, exc) from exc
            if isinstance(merged, CannotMerge):
                return Refusal(merged.reason, merged.detail)
            runner._safe_delete_branch(branch)
            record_verdict(
                runner,
                state,
                branch,
                outcome,
                stage=LoopStage.passed,
                decision=LoopDecision.pass_,
                title=f"kept {branch}",
            )
            default = runner._vcs.default_branch()
            # The default branch alone: this kind has no result branch.
            if runner._push_remote:
                runner._vcs.push(runner._push_remote, default)
        return Landed(f"passed gate; merged {branch} into {default}")

    def keep(self, _state: LoopState, refusal: Refusal, _outcome: EvalOutcome | None) -> Kept:
        """Rename the work to its refused or failed name, every commit kept."""
        runner, branch = self.runner, self.branch
        root = failed_branch if refusal.reason == "evaluation_failed" else refused_branch
        kept = root(*self._named, self.sha)
        # Nested in the gate's span, which it reuses; the rename stands inside one of its own.
        with runner._mutation_span():
            if runner._vcs.branch_exists(kept):
                # The same tip was refused before and published again: it is already kept there.
                runner._safe_delete_branch(branch)
            else:
                runner._vcs.publish_branch(branch, kept)
        error = f"{refusal.reason}: {refusal.detail}"
        return Kept(
            name=kept,
            title=f"work refused ({refusal.reason}) {branch}",
            error=error,
            message=f"work refused ({error}); kept at {kept}",
        )

    def after(self, _landed: Landed) -> None:
        """Nothing: no training set grows from work."""


def gate_work_candidate(
    runner: LoopRunner, state: LoopState, branch: str, sha: str, outcome: EvalOutcome
) -> LoopCycleResult:
    """Judge one already-evaluated work candidate."""
    return end_evaluated(runner, state, WorkCandidate(runner, branch, sha), outcome)


def handle_work_eval_failure(
    runner: LoopRunner, state: LoopState, branch: str, sha: str, exc: BaseException
) -> LoopCycleResult:
    """End a publication whose evaluation raised."""
    return end_failed(runner, state, WorkCandidate(runner, branch, sha), exc)
