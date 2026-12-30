"""The one order in which a candidate that carries content is judged, whatever its kind.

A content candidate brings pages and sources, where a prompt candidate brings words for a
model. It is evaluated once, compared with the baseline stored at that moment, and then landed
or kept with the reason it was refused for. :func:`judge_candidate` holds that order; a kind
(:class:`ContentKind`) supplies only what differs: how it lands, how it is kept when refused,
and the words each leaves in the vault's history.

The rules every kind is held to stand here, not in the kinds:

* **one lock span for one ending.** What an ending is decided from is read in the span that
  makes it, so nothing decided before the lock is acted on after it. Whether another pass has
  ended the candidate meanwhile is the first thing asked there.
* **the vault is asked first.** Every ending checks the candidate's own topic's switch and the
  checkout before anything moves. A candidate the vault cannot end now waits as it was.
* **a refusal is an answer, never an error**, and it is recorded in one place, by the gate, with
  the candidate's cursor removed, so the same commit published again is judged again.
* **never the arena.** Content is not prompt-fixable, and a variant that raced against it could
  hide what it did to the wiki.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol

from knotica.core.autonomy import Acting, refuse_if_switched_off
from knotica.core.candidate_gate import GuardRefused, Merged, gate_principal, merge_or_refuse
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import (
    LoopDecision,
    LoopStage,
    LoopState,
    read_loop_state,
    write_loop_state,
)
from knotica.core.vcs import GitError, discarded_clone

if TYPE_CHECKING:
    from knotica.core.gate_inputs import RefusalReason
    from knotica.core.loop import EvalOutcome, LoopRunner

__all__ = [
    "CannotMerge",
    "ContentKind",
    "Kept",
    "Landed",
    "Refusal",
    "end_evaluated",
    "end_failed",
    "ended_by_another_pass",
    "judge_candidate",
    "merge_not_made",
    "merge_or_abort",
    "on_one_line",
    "record_evaluating",
    "record_verdict",
    "require_default_checkout",
]


@dataclass(frozen=True)
class Refusal:
    """Why a candidate is refused: its reason, and the cause in words."""

    reason: RefusalReason
    detail: str


@dataclass(frozen=True)
class Landed:
    """The candidate is on the default branch and its pass is recorded; ``message`` says so.

    ``wiki_before`` is the default branch's tip before the merge, for a kind whose follow-up
    needs to know what landed.
    """

    message: str
    wiki_before: str | None = None


@dataclass(frozen=True)
class Kept:
    """A refused candidate is on the branch ``name``, and the words its kind has for that.

    ``title`` opens the record of the refusal and ``error`` is what the loop's state says went
    wrong, ``None`` where the reading says it. ``message`` is the pass's answer.
    """

    name: str
    title: str
    error: str | None
    message: str


class ContentKind(Protocol):
    """One candidate, as its kind lands it and keeps it. The order holds the lock where noted."""

    @property
    def branch(self) -> str: ...

    @property
    def sha(self) -> str:
        """The commit that is judged."""

    @property
    def topic(self) -> str:
        """The candidate's own topic, whose switch governs it."""

    def ended_elsewhere(self) -> str | None:
        """What to answer when the candidate no longer waits as this pass took it up, if so.

        Under the lock, and asked first in every span: the pass then changes nothing.
        """

    def state_if_none_is_stored(self, begun: LoopState) -> LoopState:
        """What to end on when the loop's state is gone; ``begun`` is the one the pass began with."""

    def refused_before(self) -> Refusal | None:
        """What refuses the candidate before anything is evaluated, if anything. Under the lock."""

    def failed(self, exc: BaseException) -> Refusal:
        """The refusal of a candidate whose evaluation raised ``exc``, in the kind's words."""

    def land(self, state: LoopState, outcome: EvalOutcome) -> Landed | Refusal:
        """Merge the candidate and record the pass, or say why it cannot be merged.

        Under the lock. It raises only when git failed for a cause that says nothing about the
        candidate, which then waits at its name.
        """

    def keep(self, state: LoopState, refusal: Refusal, outcome: EvalOutcome | None) -> Kept:
        """Move the refused candidate to the name it is kept under, every commit held.

        Under the lock. ``outcome`` is ``None`` when no evaluation gave a reading.
        """

    def after(self, landed: Landed) -> None:
        """What follows a landing once the lock is released: it may take minutes."""


def judge_candidate(
    runner: LoopRunner, state: LoopState, candidate: ContentKind
) -> LoopCycleResult:
    """Judge one waiting candidate: evaluate it, then land it or keep it with its reason."""
    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=False)
        refusal = candidate.refused_before()
        if refusal is not None:
            stored_now = _state_to_end_on(runner, state, candidate)
            return _refuse(runner, stored_now, candidate, refusal, None)
    state = record_evaluating(runner, state, candidate.branch, candidate.sha)
    try:
        outcome = runner._evaluate(runner._topic, runner._root, candidate.sha)
    except Exception as exc:  # noqa: BLE001 -- the failure is the candidate's ending
        return end_failed(runner, state, candidate, exc)
    with discarded_clone(outcome.clone_root):
        return end_evaluated(runner, state, candidate, outcome)


def end_evaluated(
    runner: LoopRunner, state: LoopState, candidate: ContentKind, outcome: EvalOutcome
) -> LoopCycleResult:
    """Land an evaluated candidate whose reading is not worse than the baseline; keep any other.

    A person may set the baseline by hand while the candidate evaluates, so the gate decides
    against the state stored now, under the lock; ``state`` is the one the pass began with.
    """
    # The source gate imports this module, so it is imported where it is used.
    from knotica.core.source_gate import holds_the_baseline

    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=True)
        stored_now = _state_to_end_on(runner, state, candidate)
        if not holds_the_baseline(runner, stored_now, outcome):
            worse = Refusal("worse", f"scalar {outcome.scalar:.4f} is worse than the baseline")
            return _refuse(runner, stored_now, candidate, worse, outcome)
        landed = candidate.land(stored_now, outcome)
        if isinstance(landed, Refusal):
            return _refuse(runner, stored_now, candidate, landed, outcome)
    candidate.after(landed)
    return LoopCycleResult(
        acted=True,
        branch=candidate.branch,
        sha=candidate.sha,
        decision=LoopDecision.pass_,
        scalar=float(outcome.scalar),
        message=landed.message,
    )


def end_failed(
    runner: LoopRunner, state: LoopState, candidate: ContentKind, exc: BaseException
) -> LoopCycleResult:
    """Keep a candidate whose evaluation raised.

    Left at ``loop/c/`` it would be picked first by name on every pass and starve the queue.
    """
    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=True)
        stored_now = _state_to_end_on(runner, state, candidate)
        return _refuse(runner, stored_now, candidate, candidate.failed(exc), None)


def _left_as_it_is(candidate: ContentKind, message: str, *, evaluated: bool) -> LoopCycleResult:
    """The answer of a pass whose candidate another pass has ended: it decides nothing.

    ``acted`` says only whether this pass had paid for an evaluation.
    """
    return LoopCycleResult(
        acted=evaluated,
        branch=candidate.branch,
        sha=candidate.sha,
        decision=LoopDecision.none,
        scalar=None,
        message=message,
    )


def ended_by_another_pass(runner: LoopRunner, branch: str, sha: str, what: str) -> str | None:
    """What to answer once ``branch`` is not at ``sha`` any more; ``None`` while it is."""
    vcs = runner._vcs
    if vcs.branch_exists(branch) and vcs.ref_sha(f"refs/heads/{branch}") == sha:
        return None
    return (
        f"another pass has ended this {what}: {branch} no longer waits at {sha[:12]}, "
        "so this pass changed nothing"
    )


def _state_to_end_on(runner: LoopRunner, begun: LoopState, candidate: ContentKind) -> LoopState:
    """The loop state stored now, once the vault may be written; raises while it may not."""
    # The span acted for the runner's topic; an ending changes the candidate's, whose switch is
    # its own.
    refuse_if_switched_off(runner._vcs, Acting(runner.principal, candidate.topic))
    # A person may have moved the checkout during the evaluation: every commit of an ending
    # would land on their branch.
    require_default_checkout(runner)
    stored = read_loop_state(runner._store, runner._topic)
    return candidate.state_if_none_is_stored(begun) if stored is None else stored


def _refuse(
    runner: LoopRunner,
    state: LoopState,
    candidate: ContentKind,
    refusal: Refusal,
    outcome: EvalOutcome | None,
) -> LoopCycleResult:
    """Keep the refused candidate as its kind does and record the verdict."""
    refusal = replace(refusal, detail=on_one_line(refusal.detail))
    with runner._mutation_span():
        # Asked again: a merge may have been tried since, and the lock holds no person's git.
        require_default_checkout(runner)
        kept = candidate.keep(state, refusal, outcome)
        record_verdict(
            runner,
            state,
            candidate.branch,
            outcome,
            stage=LoopStage.failed,
            decision=LoopDecision.fail,
            title=kept.title,
            error=kept.error,
        )
    return LoopCycleResult(
        acted=True,
        branch=candidate.branch,
        sha=candidate.sha,
        decision=LoopDecision.fail,
        scalar=None if outcome is None else float(outcome.scalar),
        message=kept.message,
    )


def on_one_line(text: str) -> str:
    """``text`` as one line that can be stored: an evaluation's words and a path hold anything.

    A suggestion is one line of its file, which its readers split at every line break Unicode
    has; and a lone surrogate cannot be written as UTF-8 at all.
    """
    return " ".join(text.split()).encode("utf-8", "backslashreplace").decode("utf-8")


def record_evaluating(runner: LoopRunner, state: LoopState, branch: str, sha: str) -> LoopState:
    """Record that ``branch`` is being evaluated at ``sha``; return the state as recorded.

    A prompt candidate's pass writes the same record.
    """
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


def record_verdict(
    runner: LoopRunner,
    state: LoopState,
    branch: str,
    outcome: EvalOutcome | None,
    *,
    stage: LoopStage,
    decision: LoopDecision,
    title: str,
    error: str | None = None,
) -> None:
    """The one loop-state commit of a final verdict: the gate's, with the cursor entry removed.

    The reading, when there is one, closes the title.
    """
    cursors = {name: tip for name, tip in state.cursors.items() if name != branch}
    # An evaluation that raised leaves the last reading as it was.
    reading: dict[str, object] = {}
    if outcome is not None:
        title = f"{title} scalar={outcome.scalar:.4f}"
        reading = {
            "last_scalar": float(outcome.scalar),
            "last_generation": int(outcome.generation),
            "last_harness_version": outcome.harness_version,
        }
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


@dataclass(frozen=True)
class CannotMerge:
    """The candidate can never be merged as it stands, and no merge is in progress.

    ``paths`` are what conflicts or what the guard refuses, empty when the two histories share
    no commit; ``detail`` says the cause in words.
    """

    reason: RefusalReason
    paths: tuple[str, ...]
    detail: str


def merge_or_abort(runner: LoopRunner, ref: str, *, no_ff: bool) -> Merged | CannotMerge:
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


def merge_not_made(
    runner: LoopRunner, state: LoopState, branch: str, cause: GitError
) -> KnoticaError:
    """Record a merge git failed for its own cause; return the error that names it."""
    write_loop_state(
        runner._store,
        runner._root,
        state.model_copy(
            update={
                "stage": LoopStage.failed,
                "last_decision": LoopDecision.fail,
                "last_error": f"merge of {branch} was not made: {cause}",
            }
        ),
        title=f"merge not made on {branch}",
        principal=runner.principal,
    )
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"merging {branch!r} onto the default branch was not made: {cause}. Nothing was merged; "
        "the candidate branch is untouched and still pending.",
        fix="Clear what git names in the vault. The next loop pass takes the candidate up again.",
    )


def require_default_checkout(runner: LoopRunner) -> None:
    """Assert the live checkout is on the default branch before a load-bearing commit.

    The gate-outcome record commit uses a ``VaultTransaction`` with no
    ``work_dir``, so it lands on whichever branch is currently checked out. This
    guard fails loud -- a typed error rather than a silent misroute -- if the
    checkout is not on the default branch, so a stranded quarantine-branch
    checkout can never redirect the record commit onto the wrong branch.
    """
    default = runner._vcs.default_branch()
    if runner._vcs.current_branch() != default:
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"gate aborted: the live checkout is not on the default branch {default!r}; "
            "refusing to commit the gate outcome onto the wrong branch.",
            fix=f"Restore the checkout with `git checkout {default}` and re-run the loop.",
        )
