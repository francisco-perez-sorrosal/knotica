"""The floors' verdict on a candidate that carries content: which one stands, and its record.

The content gate (:mod:`knotica.core.content_gate`) decides when a verdict is asked for and what
follows from it. Here a verdict is found among those kept or given anew (:func:`standing_verdict`),
kept (:func:`on_record`), and told what became of its candidate (:func:`record_ending`).
:func:`first_unjudged` picks the candidate a pass with no baseline takes up.

Whether a candidate merges does not follow from what a verdict is kept for: the wiki's digest leaves
out what lies below a dot name, and a prompt that two sides changed is a conflict. So a verdict given
with no merged result is never taken again, and a pass begins with a kept one only while the
candidate still merges (:func:`opening_verdict`).

Nor does the wiki's digest tell what git takes the candidate to add: once the default branch has
merged a part of it and taken that back, the wiki reads as before and a merge brings only the rest.
So a kept verdict stands only while the two histories still part where they did
(:func:`_digest_to_keep_under`).

A record says refused before its candidate leaves its name, and the loop's own record of the
refusal comes last. :func:`unfinished_ending` finds the refusal a pass recorded and was stopped
before it finished.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Protocol

from knotica.core import trial_merge
from knotica.core.branch_namespaces import classify_candidate
from knotica.core.candidate_gate import gate_principal
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.judge import judge, unreadable_verdict
from knotica.core.floors.read import ChangeReader, UnreadableChangeError
from knotica.core.floors.recorded import (
    ComparedRefusal,
    DecidedFrom,
    Fate,
    SwitchState,
    TopicVerdicts,
    UncomparedRefusal,
    VerdictRecord,
    WaitingFate,
    new_record,
    read_verdicts,
    verdict_by_id,
    verdict_for_commit,
    verdict_record_path,
)
from knotica.core.floors.switch import read_switches, state_of
from knotica.core.floors.verdict import RULES_VERSION, Floor, Outcome, Verdict, replay_id
from knotica.core.loop_state import loop_state_path
from knotica.core.operations.record_floor_verdict import record_fate, record_floor_verdict
from knotica.core.running_build import RUNNING_BUILD
from knotica.core.vcs import GitError, VaultVcs

if TYPE_CHECKING:
    from knotica.core.content_gate import ContentKind
    from knotica.core.loop import LoopRunner

__all__ = [
    "SOURCE_REFUSED",
    "ReadBefore",
    "UnfinishedEnding",
    "asked_under",
    "cannot_merge",
    "first_unjudged",
    "had_no_merged_result",
    "on_one_line",
    "on_record",
    "opening_verdict",
    "record_ending",
    "refused_by_a_floor",
    "refused_title",
    "refuses",
    "standing_verdict",
    "tells_of_refusal",
    "the_wiki_moved",
    "titles_of_endings",
    "unfinished_ending",
    "what_conflicts",
    "what_the_guard_refuses",
]


class _FloorRead(Protocol):
    """What one floor answered, whether just judged or as a record holds it."""

    @property
    def outcome(self) -> Outcome: ...

    @property
    def examined(self) -> int: ...


#: What stands for a finding's words when the findings together hold what looks like a secret.
_HIDDEN = "hidden"
_WHY_HIDDEN = "the words are hidden: together the findings hold what looks like a secret"

#: How the loop's record of a refused source begins.
SOURCE_REFUSED = "source refused"

#: The newest commits looked through for the endings of a candidate refused before.
_ENDINGS_READ = 1000


def first_unjudged(
    runner: LoopRunner, waiting: Iterable[tuple[str, str]]
) -> tuple[str, str] | None:
    """The first of ``waiting`` (branch, commit) with no verdict under today's rules and switch.

    Told from what the records store and with no judging, so an idle watcher stays cheap: a clone
    is made only for one whose newest verdict had no merged result to read. The wiki a verdict was
    decided from is not asked: a change of it alone judges nothing again until an evaluation is due.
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
    """Whether a pass has nothing to do for the waiting candidate commit ``sha``.

    A commit the default branch holds keeps the verdict it has, whatever changed since. Any other
    must have a record under today's rules and switch that says it waits: with none but those of an
    ending, a pass died before the candidate left its name, or it was published again. And one that
    waits though it cannot be merged, or though a floor refuses it, is one whose pass died before
    it ended it. So is one with a refusal that is to be finished, whatever its other records say.
    A damaged record named for the commit is never passed by: taking the candidate up
    answers it.
    """
    named_for_it = f"{replay_id(runner._topic, sha)}."
    if any(PurePosixPath(one.path).name.startswith(named_for_it) for one in kept.unreadable):
        return False
    its = [one for one in kept.records if one.verdict.commit == sha]
    left = _left_unfinished(runner._vcs, its)
    if left is not None and not left.by_a_floor:
        return False
    today = [
        one for one in its if one.verdict.rules_version == RULES_VERSION and one.switch == switch
    ]
    waits = any(isinstance(one.fate, WaitingFate) for one in today)
    may_be_refused = switch == "on" and any(one.failed_floors for one in today)
    if waits and not may_be_refused and not had_no_merged_result(today[0]):
        return True
    vcs = runner._vcs
    if its and vcs.is_ancestor(sha, vcs.default_ref()):
        return True
    if may_be_refused and _now_or_last(runner, today).failed_floors:
        return False
    return waits and (not had_no_merged_result(today[0]) or cannot_merge(runner, sha) is None)


def _now_or_last(runner: LoopRunner, kept: Sequence[VerdictRecord]) -> VerdictRecord:
    """Of one commit's verdicts, newest first: the one on the wiki as it is now, else the newest.

    The newest alone would not do: once the wiki is back where an older verdict passed, one that
    failed since would have its candidate taken up on every pass, and none behind it.
    """
    vcs, newest = runner._vcs, kept[0]
    tip = vcs.ref_sha(vcs.default_ref())
    digest = _digest_to_keep_under(
        vcs, runner._topic, newest.verdict.commit, base=tip, switch=newest.switch
    )
    return next((one for one in kept if one.wiki_digest == digest), newest)


@dataclass(frozen=True)
class UnfinishedEnding:
    """A refusal on record whose candidate still waits: its pass was stopped before the move."""

    record: VerdictRecord
    fate: ComparedRefusal | UncomparedRefusal

    @property
    def by_a_floor(self) -> bool:
        """Whether it follows from a verdict, and so may not stand any more; no other does."""
        return self.fate.refusal_reason == "floors_failed"


@dataclass(frozen=True)
class ReadBefore:
    """The reading an earlier pass paid for and its record holds, in the place of an evaluation.

    Nothing else of that evaluation is kept, so the rest stands for nothing and is never stored.
    """

    scalar: float
    generation: int = 0
    harness_version: str = ""
    corpus_ref: str = ""
    clone_root: Path = Path()


def unfinished_ending(vcs: VaultVcs, topic: str, sha: str) -> UnfinishedEnding | None:
    """The refusal of the waiting candidate commit ``sha`` that was recorded and never finished.

    Told from the records and the branches, and from the history when no branch holds the commit:
    a refusal that was finished keeps it under the name it gives, also when the candidate is
    published again, until the name is pruned or deleted. One of a commit that the default branch
    has come to hold is none.
    """
    records = read_verdicts(vcs, [topic])[topic].records
    return _left_unfinished(vcs, [one for one in records if one.verdict.commit == sha])


def _left_unfinished(vcs: VaultVcs, its: Sequence[VerdictRecord]) -> UnfinishedEnding | None:
    """:func:`unfinished_ending` among the records of one commit, newest first."""
    refusals = [
        UnfinishedEnding(one, one.fate)
        for one in its
        if isinstance(one.fate, ComparedRefusal | UncomparedRefusal)
    ]
    # A floor's comes last: it may be on record for good, passed over because it stood no more.
    refusals.sort(key=lambda one: one.by_a_floor)
    left = next((one for one in refusals if not _was_finished(vcs, one)), None)
    if left is None or vcs.is_ancestor(left.record.verdict.commit, vcs.default_ref()):
        return None
    return left


def _was_finished(vcs: VaultVcs, ending: UnfinishedEnding) -> bool:
    return _is_kept(vcs, ending) or _the_loop_recorded_it(vcs, ending)


def _is_kept(vcs: VaultVcs, ending: UnfinishedEnding) -> bool:
    """Whether a branch the refusal gives the name of holds the commit.

    A later version of a source takes the name, and the earlier one then has it with a suffix.
    """
    tips = vcs.list_branch_tips(ending.fate.kept_at)
    return any(vcs.is_ancestor(ending.record.verdict.commit, tip) for _, tip in tips)


def _the_loop_recorded_it(vcs: VaultVcs, ending: UnfinishedEnding) -> bool:
    """Whether the loop's own record of the refusal came after the ending on the verdict's record.

    A source's names the source and not the commit. That is enough: nothing but an ending frees a
    candidate's name for another version. With neither of the two in what git gives, the refusal
    counts as finished, and the candidate is evaluated again.
    """
    record = ending.record
    for title in titles_of_endings(vcs, record.verdict.topic, [record]):
        if tells_of_refusal(title, ending.fate.refusal_reason, record.branch):
            return True
        if record.id in title:
            return False
    return True


def refused_title(reason: str, branch: str) -> str:
    """How the loop's record of a refusal begins, by which the refusal is found in the history."""
    if classify_candidate(branch) == "source":
        return f"{SOURCE_REFUSED} {branch}"
    return f"work refused ({reason}) {branch}"


def tells_of_refusal(title: str, reason: str, branch: str) -> bool:
    """Whether a commit's ``title`` is the loop's record of that refusal, or quotes it.

    The whole name must stand there: one candidate's name may begin with another's.
    """
    return re.search(rf'{re.escape(refused_title(reason, branch))}(?![^\s"])', title) is not None


def titles_of_endings(vcs: VaultVcs, topic: str, records: Iterable[VerdictRecord]) -> Sequence[str]:
    """The titles, newest first, of what the loop and the writer of ``records`` have committed.

    Of one ending the record's comes first, and the loop's follows once the candidate has moved.
    None when git cannot read the history.
    """
    paths = [loop_state_path(topic), *(verdict_record_path(topic, one.id) for one in records)]
    try:
        return [commit.subject for commit in vcs.topic_log(paths, _ENDINGS_READ)]
    except GitError:
        return ()


def asked_under(vcs: VaultVcs, refused: VerdictRecord) -> VerdictRecord:
    """The verdict the evaluation was asked under, of a candidate ``refused`` refuses since.

    The newest other one that refuses nothing; ``refused`` itself when none is kept.
    """
    topic, sha = refused.verdict.topic, refused.verdict.commit
    others = (
        one
        for one in read_verdicts(vcs, [topic])[topic].records
        if one.verdict.commit == sha
        and one.id != refused.id
        and not (one.failed_floors and one.switch == "on")
    )
    return next(others, refused)


def opening_verdict(runner: LoopRunner, candidate: ContentKind) -> VerdictRecord:
    """:func:`standing_verdict` for a pass that has yet to ask for an evaluation.

    A kept verdict on a candidate that cannot be merged any more gives way to one that says so.
    The merge is tried in a clone, so no lock may be held.
    """
    kept = _kept_verdict(runner._vcs, candidate.topic, candidate.sha)
    if kept is not None and cannot_merge(runner, candidate.sha) is None:
        return kept
    return _verdict_given_now(runner, candidate)


def standing_verdict(runner: LoopRunner, candidate: ContentKind) -> VerdictRecord:
    """The floors' verdict on the candidate as things stand now: the one kept, or a new one.

    It reads and judges, and writes nothing. Raises ``RECORD_UNREADABLE`` when any record of the
    commit cannot be read: it may hold a failure.
    """
    kept = _kept_verdict(runner._vcs, candidate.topic, candidate.sha)
    return kept or _verdict_given_now(runner, candidate)


def refuses(vcs: VaultVcs, judged: VerdictRecord) -> bool:
    """Whether ``judged``, the verdict that stands, refuses its candidate.

    What the default branch already holds is not refused: its verdict only reports.
    """
    if not judged.failed_floors or judged.switch != "on":
        return False
    return not vcs.is_ancestor(judged.verdict.commit, vcs.default_ref())


def refused_by_a_floor(vcs: VaultVcs, topic: str, sha: str) -> bool:
    """Whether a verdict on record refuses the candidate commit ``sha`` as things stand now.

    With none on record it is not known, and the answer is no. Raises ``RECORD_UNREADABLE``.
    """
    kept = _kept_verdict(vcs, topic, sha)
    return kept is not None and refuses(vcs, kept)


def _kept_verdict(vcs: VaultVcs, topic: str, sha: str) -> VerdictRecord | None:
    """The verdict kept for the same commit, wiki, rules and switch, if any.

    It is not merely the newest: a switch turned there and back makes an earlier one the answer
    again. For a candidate the default branch already holds, the verdict it was given before
    stands, whatever changed since.
    """
    newest = verdict_for_commit(vcs, topic, sha)
    if newest is None:
        return None
    tip = vcs.ref_sha(vcs.default_ref())
    switch = state_of(read_switches(vcs, [topic])[topic])
    if vcs.is_ancestor(sha, tip):
        return _kept_under(vcs, topic, sha, trial_merge.wiki_digest(vcs, tip), switch) or newest
    digest = _digest_to_keep_under(vcs, topic, sha, base=tip, switch=switch)
    return _kept_under(vcs, topic, sha, digest, switch)


def _kept_under(
    vcs: VaultVcs, topic: str, sha: str, digest: str, switch: SwitchState
) -> VerdictRecord | None:
    decided = DecidedFrom(sha, digest, RULES_VERSION, switch)
    return verdict_by_id(vcs, topic, decided.record_id(topic))


def _digest_to_keep_under(
    vcs: VaultVcs, topic: str, sha: str, *, base: str, switch: SwitchState
) -> str:
    """The digest a verdict on ``sha`` merged into ``base`` is kept under: that of the wiki there.

    Where one is kept under it that was given while the two histories parted elsewhere, the place
    they part at counts too: that one judged another merge, and a record never comes to hold
    another verdict.
    """
    wiki = trial_merge.wiki_digest(vcs, base)
    kept = _kept_under(vcs, topic, sha, wiki, switch)
    parts_at = _where_they_part(vcs, base, sha)
    if kept is None or _where_they_part(vcs, kept.verdict.base, sha) == parts_at:
        return wiki
    return hashlib.sha256("\0".join((wiki, *parts_at)).encode()).hexdigest()


def _where_they_part(vcs: VaultVcs, base: str, sha: str) -> list[str]:
    """The newest commits both hold; none when git knows no ``base`` any more."""
    return sorted(vcs.merge_bases(base, sha))


def the_wiki_moved(vcs: VaultVcs, before: VerdictRecord, judged: VerdictRecord) -> bool:
    """Whether the default branch changed what is judged, from one verdict on a commit to another.

    Asked of the bases: the digest of a record may count more than the wiki.
    """

    def _stood_on(one: VerdictRecord) -> tuple[str, list[str]]:
        base = one.verdict.base
        return trial_merge.wiki_digest(vcs, base), _where_they_part(vcs, base, one.verdict.commit)

    return _stood_on(before) != _stood_on(judged)


def _verdict_given_now(runner: LoopRunner, candidate: ContentKind) -> VerdictRecord:
    vcs, topic = runner._vcs, candidate.topic
    switch = state_of(read_switches(vcs, [topic])[topic])
    verdict = _judged_by_the_floors(runner, candidate, vcs.ref_sha(vcs.default_ref()))
    return new_record(
        verdict,
        candidate.subject(),
        branch=candidate.branch,
        wiki_digest=_digest_judged_on(vcs, verdict, switch),
        switch=switch,
        build=RUNNING_BUILD.version,
        judged_at=datetime.now(UTC),
        judged_by=runner.principal,
    )


def _digest_judged_on(vcs: VaultVcs, verdict: Verdict, switch: SwitchState) -> str:
    """The digest of the wiki that ``verdict`` is recorded under: that of the base it was judged on.

    With no merged result the verdict follows from why there was none as well, so the reason
    counts too. The same cause then finds its record again, and the verdict on a merged result,
    once there is one, gets an id of its own: a record never comes to hold another verdict.
    """
    if not _nothing_was_read(verdict.floors.values()):
        return _digest_to_keep_under(
            vcs, verdict.topic, verdict.commit, base=verdict.base, switch=switch
        )
    wiki = trial_merge.wiki_digest(vcs, verdict.base)
    return hashlib.sha256(f"{wiki}\0{on_one_line(verdict.reason)}".encode()).hexdigest()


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


def had_no_merged_result(judged: VerdictRecord) -> bool:
    """Whether no floor examined anything and each asks for a look.

    That is how the floors answer when there is no merged result to read: the candidate cannot be
    merged, or the trial itself failed.
    """
    return _nothing_was_read(judged.verdict.of(floor) for floor in Floor)


def _nothing_was_read(floors: Iterable[_FloorRead]) -> bool:
    return all(not one.examined and one.outcome is Outcome.DOUBTFUL for one in floors)


def cannot_merge(runner: LoopRunner, sha: str) -> trial_merge.CannotMerge | None:
    """Why ``sha`` cannot be merged on the wiki as it is now, tried in a clone; ``None`` if it can.

    A trial that fails says nothing about the candidate.
    """
    try:
        with trial_merge.trial_merge(runner._vcs, sha, run=runner.principal) as trial:
            return trial if isinstance(trial, trial_merge.CannotMerge) else None
    except Exception:  # noqa: BLE001 -- the evaluation and the merge itself then decide
        return None


def _why_it_cannot_merge(trial: trial_merge.CannotMerge) -> str:
    if trial.reason == "merge_guarded":
        return what_the_guard_refuses(trial.paths)
    return on_one_line(f"the candidate {what_conflicts(trial.paths)}")


def what_the_guard_refuses(paths: tuple[str, ...]) -> str:
    return on_one_line(f"the merge guard refuses what the candidate changes in {', '.join(paths)}")


def what_conflicts(paths: tuple[str, ...]) -> str:
    """What keeps a merge from being made, of a candidate; no path means no shared history."""
    if not paths:
        return "shares no history with the default branch"
    return f"conflicts with the default branch in {', '.join(paths)}"


def on_record(runner: LoopRunner, judged: VerdictRecord) -> VerdictRecord:
    """Keep the verdict on the default branch as the gate, unless it is kept there; as it is kept.

    The writer hides a secret inside one text and refuses one that opens in a finding and ends in
    another. Such a verdict is kept with its words hidden: refused, it would stop its candidate,
    and every one behind it, on each pass.
    """
    gate = gate_principal(runner.principal)
    try:
        return record_floor_verdict(runner._store, runner._root, judged, principal=gate).record
    except KnoticaError as refused:
        if refused.code is not ErrorCode.INVALID_ARGUMENT:
            raise
    # Refused for any other cause, it is refused again for the same one.
    hidden = _with_its_words_hidden(judged)
    return record_floor_verdict(runner._store, runner._root, hidden, principal=gate).record


def _with_its_words_hidden(judged: VerdictRecord) -> VerdictRecord:
    """The same outcomes, pages and counts, with no text that a finding took from a page."""
    stored = judged.model_dump(mode="json")
    verdict = stored["verdict"]
    for floor in verdict["floors"].values():
        for finding in floor["findings"]:
            finding.update(about=_HIDDEN, reason=_WHY_HIDDEN)
    # A verdict that asks for a look quotes a finding in its reason; any other counts them.
    if judged.verdict.outcome is Outcome.DOUBTFUL:
        verdict["reason"] = _WHY_HIDDEN
    return VerdictRecord.model_validate_json(json.dumps(stored))


def record_ending(runner: LoopRunner, judged: VerdictRecord, fate: Fate) -> VerdictRecord:
    """Say on the verdict's record what became of its candidate."""
    return record_fate(
        runner._store,
        runner._root,
        judged.verdict.topic,
        judged.id,
        fate,
        principal=gate_principal(runner.principal),
    ).record


def on_one_line(text: str) -> str:
    """``text`` as one line that can be stored: an evaluation's words and a path hold anything.

    A suggestion is one line of its file, which its readers split at every line break Unicode
    has; and a lone surrogate cannot be written as UTF-8 at all.
    """
    return " ".join(text.split()).encode("utf-8", "backslashreplace").decode("utf-8")
