"""The one order in which a candidate that carries content is judged, whatever its kind.

A content candidate brings pages and sources, where a prompt candidate brings words for a
model. The floors judge what its merge would leave, and their verdict is recorded; then it is
evaluated once, compared with the baseline stored at that moment, and landed or kept with the
reason it was refused for. :func:`judge_candidate` holds that order; a kind
(:class:`ContentKind`) supplies only what differs: how it lands, how it is kept when refused,
and the words each leaves in the vault's history.

The rules every kind is held to stand here, not in the kinds:

* **one lock span for one ending.** What an ending is decided from is read in the span that
  makes it, so nothing decided before the lock is acted on after it. Whether another pass has
  ended the candidate meanwhile is the first thing asked there.
* **the vault is asked first.** Every ending checks the candidate's own topic's switch and the
  checkout before anything moves. A candidate the vault cannot end now waits as it was.
* **the verdict is on record before anything is billed**, and the record takes the ending before
  the candidate leaves its name: a pass killed between the two leaves a candidate the next pass
  ends again, never a record that says it waits when it is gone.
  Which verdict stands, and how it is kept, is :mod:`knotica.core.content_verdict`.
* **a failed floor refuses only with the topic's switch on**, and then it is asked before the
  evaluation, so nothing is billed, and once more before the merge, where the refusal keeps the
  reading. With the switch off it only reports. A look refuses nothing, and neither does a
  failure of what the default branch already holds.
* **what lands is what was judged.** An evaluation takes minutes, so a candidate that is about to
  land is judged as things stand then, and once more under the lock. Only a wiki or a switch that
  moved makes another verdict, or a merge that could not be made before; the newest one takes the
  ending.
* **no baseline, no bill.** With nothing to compare a reading with, a pass judges the next
  candidate that has no verdict yet, records it and asks for nothing. One published again after a
  refusal is taken up too, and its record then says that it waits.
* **known not to merge, no bill.** A candidate that conflicts, that the merge guard refuses or
  that shares no history ends before anything is evaluated, with a baseline or without one.
* **a refusal that was recorded is finished, not replaced.** When a pass was stopped before the
  candidate left its name, the next one ends it with the same reason, reading and baseline and
  asks for nothing. A floor's refusal alone is asked for again: once its verdict stands no more,
  the candidate is judged as any other, and the pass names the reading its record keeps.
* **a refusal is an answer, never an error**, and it is recorded in one place, by the gate, with
  the candidate's cursor removed, so the same commit published again is judged again.
* **never the arena.** Content is not prompt-fixable, and a variant that raced against it could
  hide what it did to the wiki.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol

from knotica.core.autonomy import Acting, refuse_if_switched_off
from knotica.core.candidate_gate import GuardRefused, Merged, gate_principal, merge_or_refuse
from knotica.core.content_verdict import (
    ReadBefore,
    UnfinishedEnding,
    asked_under,
    cannot_merge,
    had_no_merged_result,
    on_one_line,
    on_record,
    opening_verdict,
    record_ending,
    refuses,
    standing_verdict,
    the_wiki_moved,
    unfinished_ending,
    what_conflicts,
    what_the_guard_refuses,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import (
    ComparedRefusal,
    Fate,
    MergedFate,
    Subject,
    UncomparedRefusal,
    VerdictRecord,
    WaitingFate,
)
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
    "standing_verdict",
]


@dataclass(frozen=True)
class Refusal:
    """Why a candidate is refused: its reason, and the cause in words.

    ``sentence`` says the cause to who reads it away from the reason, where ``detail`` alone does
    not.
    """

    reason: RefusalReason
    detail: str
    sentence: str | None = None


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

    def subject(self) -> Subject:
        """What the record of the floors' verdict names as judged."""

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

    def land(
        self, state: LoopState, outcome: EvalOutcome, once_merged: Callable[[], object]
    ) -> Landed | Refusal:
        """Merge the candidate and record the pass, or say why it cannot be merged.

        Under the lock. ``once_merged`` is called when the merge stands and before the candidate's
        name goes: it records the ending. It raises only when git failed for a cause that says nothing about the
        candidate, which then waits at its name.
        """

    def kept_at(self, refusal: Refusal) -> str:
        """The name :meth:`keep` will move the candidate to."""

    def keep(self, state: LoopState, refusal: Refusal, outcome: EvalOutcome | None) -> Kept:
        """Move the refused candidate to the name it is kept under, every commit held.

        Under the lock. ``outcome`` is ``None`` when no evaluation gave a reading, and a
        :class:`~knotica.core.content_verdict.ReadBefore` when an earlier pass had it.
        """

    def after(self, landed: Landed) -> None:
        """What follows a landing once the lock is released: it may take minutes."""


def judge_candidate(
    runner: LoopRunner, state: LoopState, candidate: ContentKind
) -> LoopCycleResult:
    """Judge one waiting candidate: the floors first, then evaluate it, then land it or keep it.

    With no baseline in ``state`` it stops at the floors' verdict, and the candidate waits.
    """
    # No lock is held while the floors judge: it takes seconds on a large vault.
    judged = opening_verdict(runner, candidate)
    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=False)
        require_default_checkout(runner)
        left = unfinished_ending(runner._vcs, candidate.topic, candidate.sha)
        if left is not None and not left.by_a_floor:
            as_it_was = _as_it_was_refused(runner, candidate, left)
            return _finish(runner, state, candidate, left, as_it_was, left.record)
        judged = on_record(runner, judged)
        if _is_asked_for_again(judged):
            judged = on_record(runner, standing_verdict(runner, candidate))
        has_baseline = state.baseline_scalar is not None
        refusal = _failed_before_the_evaluation(runner, judged)
        refusal = refusal or (candidate.refused_before() if has_baseline else None)
        refusal = refusal or _known_not_to_merge(runner, candidate, judged)
        if refusal is not None and left is not None:
            return _finish(runner, state, candidate, left, refusal, judged)
        if refusal is not None:
            stored_now = _state_to_end_on(runner, state, candidate)
            return _refuse(runner, stored_now, candidate, refusal, None, judged, evaluated=False)
        if not has_baseline:
            # Its record may hold the ending of an earlier pass, and it waits now. Left so, every
            # pass would take it up again and none of those behind it.
            judged = record_ending(runner, judged, WaitingFate(state="waiting"))
            return _naming_an_earlier_reading(_waits_for_a_baseline(candidate, judged), left)
    state = record_evaluating(runner, state, candidate.branch, candidate.sha)
    try:
        outcome = runner._evaluate(runner._topic, runner._root, candidate.sha)
    except Exception as exc:  # noqa: BLE001 -- the failure is the candidate's ending
        ended = end_failed(runner, state, candidate, exc, judged)
    else:
        with discarded_clone(outcome.clone_root):
            ended = end_evaluated(runner, state, candidate, outcome, judged)
    return _naming_an_earlier_reading(ended, left)


def _finish(
    runner: LoopRunner,
    state: LoopState,
    candidate: ContentKind,
    left: UnfinishedEnding,
    refusal: Refusal,
    judged: VerdictRecord,
    *,
    evaluated: bool = False,
) -> LoopCycleResult:
    """End the candidate with the reading that ``left`` holds, if any, and say so. Under the lock.

    ``refusal`` is the one ``left`` recorded, or what refuses the candidate now that a floor's
    fell away; ``judged`` is the verdict that stands.
    """
    stored_now, fate, read = _state_to_end_on(runner, state, candidate), left.fate, None
    if isinstance(fate, ComparedRefusal):
        read = ReadBefore(fate.scalar)
        # For this refusal alone: the writer of the loop's state keeps the baseline stored there.
        stored_now = stored_now.model_copy(update={"baseline_scalar": fate.baseline_scalar})
        if refusal.reason == "floors_failed":
            before = asked_under(runner._vcs, judged)
            refusal = _failed_after_a_reading(
                runner, before, judged, fate.scalar, fate.baseline_scalar
            )
    ended = _refuse(runner, stored_now, candidate, refusal, read, judged, evaluated=evaluated)
    if refusal.reason != fate.refusal_reason:
        return _naming_an_earlier_reading(ended, left)
    return _saying(ended, _WAS_STOPPED if evaluated else f"{_WAS_STOPPED}, {_NONE_WAS_ASKED}")


def _as_it_was_refused(
    runner: LoopRunner, candidate: ContentKind, left: UnfinishedEnding
) -> Refusal:
    """The refusal ``left`` recorded, which no floor made.

    The record holds the reason alone, so its cause is found again, if it is still there.
    """
    reason, scalar = left.fate.refusal_reason, left.fate.scalar
    if reason == "worse" and scalar is not None:
        return _worse(scalar)
    now = None
    if reason == "suggestion_not_approved":
        now = candidate.refused_before()
    elif reason in ("merge_conflicted", "merge_guarded"):
        now = _cannot_be_merged_now(runner, candidate)
    if now is not None and now.reason == reason:
        return now
    return Refusal(reason, "the pass that found it was stopped, and why is not on record")


_WAS_STOPPED = "an earlier pass recorded this refusal and was stopped before it finished"
_NONE_WAS_ASKED = "so no evaluation was asked"


def _saying(ended: LoopCycleResult, more: str) -> LoopCycleResult:
    return replace(ended, message=f"{ended.message}; {more}")


def _naming_an_earlier_reading(
    ended: LoopCycleResult, left: UnfinishedEnding | None
) -> LoopCycleResult:
    """``ended``, and what an earlier pass read before a refusal by a floor that does not stand."""
    if left is None or not isinstance(left.fate, ComparedRefusal):
        return ended
    read = f"had read {left.fate.scalar:.4g} against {left.fate.baseline_scalar:.4g}"
    return _saying(ended, f"an earlier pass {read}, and the floors' refusal it recorded fell away")


def _waits_for_a_baseline(candidate: ContentKind, judged: VerdictRecord) -> LoopCycleResult:
    """The answer of a pass that judged the floors and had nothing to compare a reading with."""
    failed = _failed_floors(judged)
    found = f"failed: {failed}" if failed else judged.verdict.outcome.value.replace("_", " ")
    return LoopCycleResult(
        acted=True,
        branch=candidate.branch,
        sha=candidate.sha,
        decision=LoopDecision.none,
        scalar=None,
        message=f"floors judged ({found}); the candidate waits for a frozen baseline",
        floors_verdict=judged,
        evaluation_asked=False,
    )


def _failed_floors(judged: VerdictRecord) -> str:
    """The failed floors as a person reads them, empty when none failed."""
    return ", ".join(_floors_in_words(judged))


def _floors_in_words(judged: VerdictRecord) -> list[str]:
    return [floor.value.replace("_", " ") for floor in judged.failed_floors]


def _naming_the_failed_floors(message: str, judged: VerdictRecord) -> str:
    """The words of an ending, followed by the floors that failed and that did not decide it."""
    failed = _failed_floors(judged)
    if not failed:
        return message
    why_only_said = " (the switch is off)" if judged.switch == "off" else ""
    return f"{message}; floors failed: {failed}{why_only_said}"


def _is_asked_for_again(judged: VerdictRecord) -> bool:
    """Whether a verdict reached before the lock was taken is asked for once more under it.

    The wiki or the switch may have moved since, and an evaluation is billed. With the switch off
    a sound one refuses nothing either way; with no merged result the merge itself is tried again.
    """
    may_refuse = judged.switch == "on" and not had_no_merged_result(judged)
    return bool(judged.failed_floors) or may_refuse


def _failed_before_the_evaluation(runner: LoopRunner, judged: VerdictRecord) -> Refusal | None:
    if not refuses(runner._vcs, judged):
        return None
    sentence = f"{_that_failed(judged)}; no evaluation was asked"
    return Refusal("floors_failed", _failed_floors(judged), sentence)


def _failed_since_the_evaluation(
    runner: LoopRunner,
    before: VerdictRecord,
    judged: VerdictRecord,
    outcome: EvalOutcome,
    baseline: float,
) -> Refusal | None:
    """The refusal of a candidate that reads well and that a floor fails now, if one does."""
    if not refuses(runner._vcs, judged):
        return None
    return _failed_after_a_reading(runner, before, judged, float(outcome.scalar), baseline)


def _failed_after_a_reading(
    runner: LoopRunner,
    before: VerdictRecord,
    judged: VerdictRecord,
    scalar: float,
    baseline: float,
) -> Refusal:
    """The refusal by the floors of a candidate that was evaluated, naming what moved.

    ``before`` is the verdict its evaluation was asked under, which refused nothing.
    """
    failed = _that_failed(judged)
    if the_wiki_moved(runner._vcs, before, judged):
        failed = f"{failed} against the wiki as it stands now"
    if judged.switch != before.switch:
        failed = f"{failed}, and the floors' switch was turned on while it was evaluated"
    said = f"{failed}; the evaluation had read {scalar:.4g} against {baseline:.4g}"
    return Refusal("floors_failed", said, said)


def _that_failed(judged: VerdictRecord) -> str:
    """The failed floors as the start of a sentence: ``a, b and c failed``."""
    *others, last = _floors_in_words(judged)
    return f"{', '.join(others)} and {last} failed" if others else f"{last} failed"


def _known_not_to_merge(
    runner: LoopRunner, candidate: ContentKind, judged: VerdictRecord
) -> Refusal | None:
    """The refusal of a candidate that cannot be merged on the wiki as it is now, if it cannot.

    Under the lock. The merge is tried again, since the verdict was reached before the lock and
    may have been recorded by another pass; and only where the floors had no merged result.
    """
    return _cannot_be_merged_now(runner, candidate) if had_no_merged_result(judged) else None


def _cannot_be_merged_now(runner: LoopRunner, candidate: ContentKind) -> Refusal | None:
    trial = cannot_merge(runner, candidate.sha)
    if trial is None:
        return None
    if trial.reason == "merge_guarded":
        return Refusal(trial.reason, what_the_guard_refuses(trial.paths))
    return Refusal(trial.reason, what_conflicts(trial.paths))


def _worse(scalar: float) -> Refusal:
    return Refusal("worse", f"scalar {scalar:.4f} is worse than the baseline")


def end_evaluated(
    runner: LoopRunner,
    state: LoopState,
    candidate: ContentKind,
    outcome: EvalOutcome,
    judged: VerdictRecord,
) -> LoopCycleResult:
    """Land an evaluated candidate whose reading is not worse than the baseline; keep any other.

    ``judged`` is the recorded verdict the pass began with. A candidate that is to land is judged
    again as things stand now, and the verdict given last takes the ending.

    A person may set the baseline by hand while the candidate evaluates, so the gate decides
    against the state stored now, under the lock; ``state`` is the one the pass began with.
    """
    # The source gate imports this module, so it is imported where it is used.
    from knotica.core.source_gate import holds_the_baseline

    # Judged with no lock held where it may take seconds; under the lock it is then a lookup.
    may_land = holds_the_baseline(runner, _stored_state(runner, state, candidate), outcome)
    again = standing_verdict(runner, candidate) if may_land else None
    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=True)
        stored_now = _state_to_end_on(runner, state, candidate)
        if not holds_the_baseline(runner, stored_now, outcome):
            worse = _worse(outcome.scalar)
            return _refuse(runner, stored_now, candidate, worse, outcome, judged)
        if again is not None:
            on_record(runner, again)
        before, judged = judged, on_record(runner, standing_verdict(runner, candidate))
        baseline = float(stored_now.baseline_scalar or 0.0)
        failed = _failed_since_the_evaluation(runner, before, judged, outcome, baseline)
        if failed is not None:
            return _refuse(runner, stored_now, candidate, failed, outcome, judged)
        merged = MergedFate(state="merged", scalar=float(outcome.scalar), baseline_scalar=baseline)
        landed = candidate.land(stored_now, outcome, lambda: record_ending(runner, judged, merged))
        if isinstance(landed, Refusal):
            return _refuse(runner, stored_now, candidate, landed, outcome, judged)
    candidate.after(landed)
    return LoopCycleResult(
        acted=True,
        branch=candidate.branch,
        sha=candidate.sha,
        decision=LoopDecision.pass_,
        scalar=float(outcome.scalar),
        message=_naming_the_failed_floors(landed.message, judged),
        floors_verdict=judged.model_copy(update={"fate": merged}),
        evaluation_asked=True,
    )


def end_failed(
    runner: LoopRunner,
    state: LoopState,
    candidate: ContentKind,
    exc: BaseException,
    judged: VerdictRecord,
) -> LoopCycleResult:
    """Keep a candidate whose evaluation raised.

    Left at ``loop/c/`` it would be picked first by name on every pass and starve the queue.
    """
    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=True)
        left = unfinished_ending(runner._vcs, candidate.topic, candidate.sha)
        if left is not None and left.record.id == judged.id:
            # Another pass read the candidate meanwhile: this one would write over its reading.
            as_it_was = _as_it_was_refused(runner, candidate, left)
            return _finish(runner, state, candidate, left, as_it_was, judged, evaluated=True)
        stored_now = _state_to_end_on(runner, state, candidate)
        return _refuse(runner, stored_now, candidate, candidate.failed(exc), None, judged)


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
        evaluation_asked=evaluated,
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
    return _stored_state(runner, begun, candidate)


def _stored_state(runner: LoopRunner, begun: LoopState, candidate: ContentKind) -> LoopState:
    stored = read_loop_state(runner._store, runner._topic)
    return candidate.state_if_none_is_stored(begun) if stored is None else stored


def _refuse(
    runner: LoopRunner,
    state: LoopState,
    candidate: ContentKind,
    refusal: Refusal,
    outcome: EvalOutcome | None,
    judged: VerdictRecord,
    *,
    evaluated: bool = True,
) -> LoopCycleResult:
    """Keep the refused candidate as its kind does and record the verdict.

    ``evaluated`` says whether an evaluation was asked for, which one that failed was too.
    """
    refusal = replace(refusal, detail=on_one_line(refusal.detail))
    with runner._mutation_span():
        # Asked again: a merge may have been tried since, and the lock holds no person's git.
        require_default_checkout(runner)
        fate = _refused_fate(state, refusal, candidate.kept_at(refusal), outcome)
        judged = record_ending(runner, judged, fate)
        kept = candidate.keep(state, refusal, outcome)
        # The loop's last reading names its instrument and generation, which no record of an
        # earlier pass holds: it stays as it was, and the error says what was read.
        read_now = None if isinstance(outcome, ReadBefore) else outcome
        said = f"{refusal.reason}: {refusal.detail}" if read_now is not outcome else None
        record_verdict(
            runner,
            state,
            candidate.branch,
            read_now,
            stage=LoopStage.failed,
            decision=LoopDecision.fail,
            title=kept.title,
            error=kept.error or said,
        )
    # A refusal by the floors has named them.
    by_a_floor = refusal.reason == "floors_failed"
    return LoopCycleResult(
        acted=True,
        branch=candidate.branch,
        sha=candidate.sha,
        decision=LoopDecision.fail,
        scalar=None if outcome is None else float(outcome.scalar),
        message=kept.message if by_a_floor else _naming_the_failed_floors(kept.message, judged),
        floors_verdict=judged,
        refusal_reason=refusal.reason,
        evaluation_asked=evaluated,
    )


def _refused_fate(
    state: LoopState, refusal: Refusal, kept_at: str, outcome: EvalOutcome | None
) -> Fate:
    """The ending of a refused candidate; the form refuses a reason its reading does not allow."""
    said = {"state": "refused", "refusal_reason": refusal.reason, "kept_at": kept_at}
    if outcome is None:
        return UncomparedRefusal.model_validate(said)
    baseline = float(state.baseline_scalar or 0.0)
    return ComparedRefusal.model_validate(
        {**said, "scalar": float(outcome.scalar), "baseline_scalar": baseline}
    )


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
                    return CannotMerge("merge_conflicted", conflicted, what_conflicts(conflicted))
            elif not vcs.merge_bases("HEAD", ref):
                return CannotMerge("merge_conflicted", (), what_conflicts(()))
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
