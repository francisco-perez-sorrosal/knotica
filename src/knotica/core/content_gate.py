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
  ends again, never a record that says it waits when it is gone. A failed floor only reports.
* **what lands is what was judged.** An evaluation takes minutes, so a candidate that is about to
  land is judged as things stand then, and once more under the lock. Only a wiki or a switch that
  moved makes another verdict, and the newest one takes the ending.
* **no baseline, no bill.** With nothing to compare a reading with, a pass judges the next
  candidate that has no verdict yet (:func:`first_unjudged`), records it and asks for nothing.
* **known not to merge, no bill.** A candidate that conflicts, that the merge guard refuses or
  that shares no history ends before anything is evaluated, with a baseline or without one.
* **a refusal is an answer, never an error**, and it is recorded in one place, by the gate, with
  the candidate's cursor removed, so the same commit published again is judged again.
* **never the arena.** Content is not prompt-fixable, and a variant that raced against it could
  hide what it did to the wiki.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Protocol

from knotica.core import trial_merge
from knotica.core.autonomy import Acting, refuse_if_switched_off
from knotica.core.candidate_gate import GuardRefused, Merged, gate_principal, merge_or_refuse
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.judge import judge, unreadable_verdict
from knotica.core.floors.read import ChangeReader, UnreadableChangeError
from knotica.core.floors.recorded import (
    ComparedRefusal,
    DecidedFrom,
    Fate,
    MergedFate,
    Subject,
    SwitchState,
    TopicVerdicts,
    UncomparedRefusal,
    VerdictRecord,
    new_record,
    read_verdicts,
    verdict_by_id,
    verdict_for_commit,
)
from knotica.core.floors.switch import read_switches, state_of
from knotica.core.floors.verdict import RULES_VERSION, Floor, Outcome, Verdict, replay_id
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import (
    LoopDecision,
    LoopStage,
    LoopState,
    read_loop_state,
    write_loop_state,
)
from knotica.core.operations.record_floor_verdict import record_fate, record_floor_verdict
from knotica.core.running_build import RUNNING_BUILD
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
    "first_unjudged",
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

        Under the lock. ``outcome`` is ``None`` when no evaluation gave a reading.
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
    judged = standing_verdict(runner, candidate)
    with runner._mutation_span():
        elsewhere = candidate.ended_elsewhere()
        if elsewhere is not None:
            return _left_as_it_is(candidate, elsewhere, evaluated=False)
        require_default_checkout(runner)
        judged = _on_record(runner, judged)
        has_baseline = state.baseline_scalar is not None
        refusal = candidate.refused_before() if has_baseline else None
        refusal = refusal or _known_not_to_merge(runner, candidate, judged)
        if refusal is not None:
            stored_now = _state_to_end_on(runner, state, candidate)
            return _refuse(runner, stored_now, candidate, refusal, None, judged, evaluated=False)
        if not has_baseline:
            return _waits_for_a_baseline(candidate, judged)
    state = record_evaluating(runner, state, candidate.branch, candidate.sha)
    try:
        outcome = runner._evaluate(runner._topic, runner._root, candidate.sha)
    except Exception as exc:  # noqa: BLE001 -- the failure is the candidate's ending
        return end_failed(runner, state, candidate, exc, judged)
    with discarded_clone(outcome.clone_root):
        return end_evaluated(runner, state, candidate, outcome, judged)


def _waits_for_a_baseline(candidate: ContentKind, judged: VerdictRecord) -> LoopCycleResult:
    """The answer of a pass that judged the floors and had nothing to compare a reading with."""
    failed = _failed_floors(judged)
    found = f"failed: {failed}" if failed else judged.verdict.outcome.value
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
    return ", ".join(floor.value.replace("_", " ") for floor in judged.failed_floors)


def _naming_the_failed_floors(message: str, judged: VerdictRecord) -> str:
    """The words of an ending, followed by the floors that failed and that did not decide it."""
    failed = _failed_floors(judged)
    if not failed:
        return message
    why_only_said = " (the switch is off)" if judged.switch == "off" else ""
    return f"{message}; floors failed: {failed}{why_only_said}"


def first_unjudged(
    runner: LoopRunner, waiting: Iterable[tuple[str, str]]
) -> tuple[str, str] | None:
    """The first of ``waiting`` (branch, commit) with no verdict under today's rules and switch.

    Told from what the records store, with no clone and no judging, so an idle watcher stays
    cheap. The wiki a verdict was decided from is not asked: a change of it alone judges nothing
    again until an evaluation is due.
    """
    candidates = list(waiting)
    if not candidates:
        return None
    vcs, topic = runner._vcs, runner._topic
    switch = state_of(read_switches(vcs, [topic])[topic])
    kept = read_verdicts(vcs, [topic])[topic]
    return next(
        (one for one in candidates if not _has_its_verdict(runner, kept, one[1], switch)), None
    )


def _has_its_verdict(
    runner: LoopRunner, kept: TopicVerdicts, sha: str, switch: SwitchState
) -> bool:
    """Whether a pass has nothing to judge on the candidate commit ``sha``.

    A commit the default branch holds keeps the verdict it has, whatever changed since. A damaged
    record named for the commit is never passed by: taking the candidate up answers it.
    """
    named_for_it = f"{replay_id(runner._topic, sha)}."
    if any(PurePosixPath(one.path).name.startswith(named_for_it) for one in kept.unreadable):
        return False
    its = [one for one in kept.records if one.verdict.commit == sha]
    if any(one.verdict.rules_version == RULES_VERSION and one.switch == switch for one in its):
        return True
    vcs = runner._vcs
    return bool(its) and vcs.is_ancestor(sha, vcs.default_ref())


def standing_verdict(runner: LoopRunner, candidate: ContentKind) -> VerdictRecord:
    """The floors' verdict on the candidate as things stand now: the one kept, or a new one.

    It reads and judges, and writes nothing. The verdict kept is the one decided from the same
    commit, wiki, rules and switch, and not merely the newest: a switch turned there and back
    makes an earlier one the answer again. For a candidate the default branch already holds, the
    verdict it was given before stands, whatever changed since.

    Raises ``RECORD_UNREADABLE`` when any record of the commit cannot be read: it may hold a
    failure.
    """
    vcs, topic, sha = runner._vcs, candidate.topic, candidate.sha
    tip = vcs.ref_sha(vcs.default_ref())
    switch = state_of(read_switches(vcs, [topic])[topic])
    newest = verdict_for_commit(vcs, topic, sha)
    if newest is not None:
        now = DecidedFrom(sha, trial_merge.wiki_digest(vcs, tip), RULES_VERSION, switch)
        kept = verdict_by_id(vcs, topic, now.record_id(topic))
        if kept is not None:
            return kept
        if vcs.is_ancestor(sha, tip):
            return newest
    verdict = _judged_by_the_floors(runner, candidate, tip)
    return new_record(
        verdict,
        candidate.subject(),
        branch=candidate.branch,
        # Of the base that was judged: the default branch may have moved past ``tip`` meanwhile.
        wiki_digest=trial_merge.wiki_digest(vcs, verdict.base),
        switch=switch,
        build=RUNNING_BUILD.version,
        judged_at=datetime.now(UTC),
        judged_by=runner.principal,
    )


def _judged_by_the_floors(runner: LoopRunner, candidate: ContentKind, tip: str) -> Verdict:
    """What the floors say of the wiki as the candidate's merge would leave it, under its own commit.

    With no merged result, and for whatever goes wrong here, every floor asks for a look and says
    why: a fault says nothing about the candidate and must not stop the queue behind it.
    """
    topic, sha, base = candidate.topic, candidate.sha, tip
    try:
        with trial_merge.trial_merge(runner._vcs, sha, run=runner.principal) as trial:
            base = trial.base
            match trial:
                case trial_merge.Merged(vcs, merged):
                    change = ChangeReader(vcs).commit(topic, merged, base)
                    return replace(judge(change), commit=sha)
                case trial_merge.AlreadyIn():
                    change = ChangeReader(runner._vcs).commit(topic, base, base)
                    return replace(judge(change), commit=sha)
                case trial_merge.CannotMerge():
                    reason = _why_it_cannot_merge(trial)
    except (trial_merge.TrialMergeError, UnreadableChangeError) as error:
        reason = str(error)
    except Exception as error:  # noqa: BLE001 -- a doubt about this candidate alone
        # By its type alone: a message may hold the clone's place on disk.
        reason = f"judging the candidate raised {type(error).__name__}"
    return unreadable_verdict(topic, commit=sha, base=base, reason=reason)


def _why_it_cannot_merge(trial: trial_merge.CannotMerge) -> str:
    if trial.reason == "merge_guarded":
        return _what_the_guard_refuses(trial.paths)
    return on_one_line(f"the candidate {_what_conflicts(trial.paths)}")


def _what_the_guard_refuses(paths: tuple[str, ...]) -> str:
    return on_one_line(f"the merge guard refuses what the candidate changes in {', '.join(paths)}")


def _what_conflicts(paths: tuple[str, ...]) -> str:
    """What keeps a merge from being made, of a candidate; no path means no shared history."""
    if not paths:
        return "shares no history with the default branch"
    return f"conflicts with the default branch in {', '.join(paths)}"


def _known_not_to_merge(
    runner: LoopRunner, candidate: ContentKind, judged: VerdictRecord
) -> Refusal | None:
    """The refusal of a candidate that cannot be merged on the wiki as it is now, if it cannot.

    Under the lock. The merge is tried again, since the verdict was reached before the lock and
    may have been recorded by another pass; and only for a verdict with no floor that examined
    anything, which is how the floors answer when there is no merged result to read. A trial that
    fails says nothing about the candidate.
    """
    floors = [judged.verdict.of(floor) for floor in Floor]
    if any(one.examined or one.outcome is not Outcome.DOUBTFUL for one in floors):
        return None
    try:
        with trial_merge.trial_merge(runner._vcs, candidate.sha, run=runner.principal) as trial:
            if not isinstance(trial, trial_merge.CannotMerge):
                return None
    except Exception:  # noqa: BLE001 -- the evaluation and the merge itself then decide
        return None
    if trial.reason == "merge_guarded":
        return Refusal(trial.reason, _what_the_guard_refuses(trial.paths))
    return Refusal(trial.reason, _what_conflicts(trial.paths))


def _on_record(runner: LoopRunner, judged: VerdictRecord) -> VerdictRecord:
    """Keep the verdict on the default branch as the gate, unless it is kept there; as it is kept."""
    return record_floor_verdict(
        runner._store, runner._root, judged, principal=gate_principal(runner.principal)
    ).record


def _record_ending(runner: LoopRunner, judged: VerdictRecord, fate: Fate) -> VerdictRecord:
    """Say on the verdict's record what became of its candidate."""
    return record_fate(
        runner._store,
        runner._root,
        judged.verdict.topic,
        judged.id,
        fate,
        principal=gate_principal(runner.principal),
    ).record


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
            worse = Refusal("worse", f"scalar {outcome.scalar:.4f} is worse than the baseline")
            return _refuse(runner, stored_now, candidate, worse, outcome, judged)
        if again is not None:
            _on_record(runner, again)
        judged = _on_record(runner, standing_verdict(runner, candidate))
        merged = MergedFate(
            state="merged",
            scalar=float(outcome.scalar),
            baseline_scalar=float(stored_now.baseline_scalar or 0.0),
        )
        landed = candidate.land(stored_now, outcome, lambda: _record_ending(runner, judged, merged))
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
        judged = _record_ending(runner, judged, fate)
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
        message=_naming_the_failed_floors(kept.message, judged),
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
                    return CannotMerge("merge_conflicted", conflicted, _what_conflicts(conflicted))
            elif not vcs.merge_bases("HEAD", ref):
                return CannotMerge("merge_conflicted", (), _what_conflicts(()))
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
