"""What a vault's history says about unattended writers: facts as values, predicates as pure functions.

A reader (``core/unattended_read``) turns one vault's history into a :class:`VaultHistoryFacts`;
everything here is then arithmetic on that value, so each term of the attention rule is testable
with no git. Two questions are answered:

* **Which commits were made where no one permitted them?** A topic's *flagged* commits
  (:func:`flagged_by_topic`): unpushed commits with no trailer block after an attributed history,
  and unpushed loop commits made while the topic's switch, as it read *at that commit*, was not
  on. A person's ``unattended-revert`` newer than a commit answers it, for the whole vault.
* **Did the instrument move without a person's act?** (:func:`instrument_drift`): the topic's loop
  state against its reference, and the newest change to its golden set and to its canary folder
  against who made it. The canary is judged from trailers and paths alone: its folder is a path
  filter (:func:`instrument_set_of`) and no file of it is ever opened.

A commit's ``position`` is its place in the default branch's topological order, newest first, so
a smaller position is a newer commit. The facts hold no fact the reader could not read: a history
that cannot be read is the reader's answer, never a facts value that reads as "nothing found".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from operator import attrgetter
from types import MappingProxyType
from typing import Literal

from pydantic import ValidationError

from knotica.core.autonomy import AutonomyReading, On
from knotica.core.loop_state import LoopState
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.vault_layout import machine_record_kind

__all__ = [
    "Attended",
    "Author",
    "CanaryDrift",
    "DriftPart",
    "GoldenSetDrift",
    "InstrumentDrift",
    "InstrumentSet",
    "LoopStateDrift",
    "Mark",
    "NoReference",
    "NoUpstream",
    "Reference",
    "ReferenceReading",
    "TipRun",
    "TopicHistory",
    "TopicUnattended",
    "Touch",
    "Unattended",
    "Unattributed",
    "UnpushedCommit",
    "Upstream",
    "UpstreamReading",
    "VaultHistoryFacts",
    "author_of",
    "flagged_by_topic",
    "instrument_drift",
    "instrument_set_of",
    "is_persons_act_on",
    "is_persons_unattended_revert",
    "parse_reference",
    "reference_commit",
    "reference_mark",
    "tip_run",
    "topic_unattended",
]

_UNATTENDED_SURFACE = "loop"
_HUMAN = "human"
# The trailer value of the operation that answers flagged commits. It is the closed set's own
# string (not its member) so the facts read a block that names it whichever build wrote it.
_UNATTENDED_REVERT = "unattended-revert"

type InstrumentSet = Literal["loop_state", "golden_set", "canary"]
type LoopStateField = Literal["band", "policy", "runs"]

_SET_OF_RECORD: Mapping[str, InstrumentSet] = MappingProxyType(
    {"loop-state": "loop_state", "golden-set": "golden_set", "canary": "canary"}
)


def _trailers(*operations: TransactionOperation) -> frozenset[str]:
    return frozenset(operation.trailer for operation in operations)


# What a person does to each set, by the operation a ``human`` commit records.
_PERSONS_ACTS: Mapping[InstrumentSet, frozenset[str]] = MappingProxyType(
    {
        "loop_state": _trailers(
            TransactionOperation.REBASELINE,
            TransactionOperation.BASELINE_POLICY,
            TransactionOperation.BAND_ADOPT,
        ),
        "golden_set": _trailers(
            TransactionOperation.GOLDEN_FREEZE, TransactionOperation.GOLDEN_REVIEW
        ),
        "canary": _trailers(
            TransactionOperation.CANARY_FREEZE,
            TransactionOperation.CANARY_RECORD,
            TransactionOperation.CANARY_NOISE_RECORD,
            TransactionOperation.BAND_ADOPT,
        ),
    }
)


# --- who made a commit -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Attended:
    """A commit whose complete, valid trailer block names a surface other than ``loop``."""

    kind: str
    surface: str
    operation: str


@dataclass(frozen=True, slots=True)
class Unattended:
    """A commit whose trailer block names the surface ``loop``."""

    kind: str


@dataclass(frozen=True, slots=True)
class Unattributed:
    """A commit with no complete, valid trailer block (an older build's, or a hand's)."""


type Author = Attended | Unattended | Unattributed


def author_of(trailers: str) -> Author:
    """Who made the commit whose message is ``trailers``; total, through the one trailer reader."""
    recorded = read_trailer_block(trailers)
    if recorded is None:
        return Unattributed()
    principal = recorded.principal
    if principal.surface == _UNATTENDED_SURFACE:
        return Unattended(principal.kind)
    return Attended(principal.kind, principal.surface, recorded.operation.trailer)


def instrument_set_of(path: str) -> InstrumentSet | None:
    """Which instrument set the vault-relative ``path`` belongs to, by its name alone."""
    try:
        record = machine_record_kind(path)
    except ValueError:
        return None
    return _SET_OF_RECORD.get(record) if record is not None else None


def is_persons_act_on(author: Author, which: InstrumentSet) -> bool:
    """Whether ``author`` is a person doing one of the acts that set ``which``."""
    return (
        isinstance(author, Attended)
        and author.kind == _HUMAN
        and author.operation in _PERSONS_ACTS[which]
    )


def is_persons_unattended_revert(author: Author) -> bool:
    """Whether ``author`` is a person's ``unattended-revert``, the act that answers flagged commits."""
    return (
        isinstance(author, Attended)
        and author.kind == _HUMAN
        and author.operation == _UNATTENDED_REVERT
    )


# --- the facts -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Mark:
    """A commit and its place in the history: a smaller ``position`` is newer."""

    sha: str
    position: int


@dataclass(frozen=True, slots=True)
class NoUpstream:
    """The default branch has no upstream, so it has no unpushed commit."""


@dataclass(frozen=True, slots=True)
class Upstream:
    """The commit the default branch's upstream points at."""

    sha: str


type UpstreamReading = NoUpstream | Upstream


@dataclass(frozen=True, slots=True)
class UnpushedCommit:
    """A commit on the default branch that its upstream does not have.

    ``switch`` is each touched topic's autonomy as it read in this commit's own tree, held for a
    loop commit and for no other: it is what judges a loop commit, and nothing else asks.
    """

    sha: str
    position: int
    parents: tuple[str, ...]
    author: Author
    topics: frozenset[str]
    switch: Mapping[str, AutonomyReading]

    def __post_init__(self) -> None:
        expected = self.topics if isinstance(self.author, Unattended) else frozenset()
        if set(self.switch) != expected:
            raise ValueError(
                f"commit {self.sha}: a loop commit holds the switch of each topic it touches and no"
                f" other commit holds one (expected {sorted(expected)}, got {sorted(self.switch)})"
            )


@dataclass(frozen=True, slots=True)
class Touch:
    """The newest commit that changed an instrument set of a topic, and who made it."""

    mark: Mark
    author: Author


@dataclass(frozen=True, slots=True)
class NoReference:
    """The topic has no reference loop state, or the record there cannot be read."""


@dataclass(frozen=True, slots=True)
class Reference:
    """The topic's loop state at its reference commit; ``None`` when no file was there."""

    state: LoopState | None


type ReferenceReading = NoReference | Reference


@dataclass(frozen=True, slots=True)
class TopicHistory:
    """What one topic's history holds that the predicates ask for.

    ``loop_state_act`` is the newest commit of a person's act on the topic's loop state (what
    :func:`is_persons_act_on` calls one, touching its ``loop-state.json``).
    """

    golden: Touch | None = None
    canary: Touch | None = None
    loop_state_act: Mark | None = None
    reference: ReferenceReading = field(default_factory=NoReference)


@dataclass(frozen=True, slots=True)
class VaultHistoryFacts:
    """One vault's history, read once.

    ``unpushed`` is newest first; ``oldest_attributed`` is the oldest commit of the default
    branch that carries a valid trailer block; ``latest_unattended_revert`` is the newest
    person's ``unattended-revert`` (the vault's mark, not a topic's).
    """

    upstream: UpstreamReading
    unpushed: tuple[UnpushedCommit, ...]
    oldest_attributed: Mark | None
    latest_unattended_revert: Mark | None
    topics: Mapping[str, TopicHistory]

    def __post_init__(self) -> None:
        if isinstance(self.upstream, NoUpstream) and self.unpushed:
            raise ValueError("a vault whose default branch has no upstream has no unpushed commit")

    def topic(self, name: str) -> TopicHistory:
        """The history of ``name``; a topic the reader did not list has none."""
        return self.topics.get(name, TopicHistory())


@dataclass(frozen=True, slots=True)
class LoopStateDrift:
    """The loop state differs from its reference in ``fields`` (at least one)."""

    fields: frozenset[LoopStateField]


@dataclass(frozen=True, slots=True)
class GoldenSetDrift:
    """The golden set was last changed by something other than a person's act."""


@dataclass(frozen=True, slots=True)
class CanaryDrift:
    """The canary folder was last changed by something other than a person's act."""


type DriftPart = LoopStateDrift | GoldenSetDrift | CanaryDrift
type InstrumentDrift = frozenset[DriftPart]


@dataclass(frozen=True, slots=True)
class TopicUnattended:
    """What the attention row takes from a topic: the parts that hold and its flagged commits."""

    drift_parts: int
    flagged: int


# --- the reference loop state ----------------------------------------------------------------


def parse_reference(text: str | None) -> ReferenceReading:
    """The reference a stored ``loop-state.json`` text gives (``None``: no file); never raises."""
    if text is None:
        return Reference(None)
    try:
        return Reference(LoopState.model_validate_json(text))
    except ValidationError:
        return NoReference()


def reference_mark(oldest_attributed: Mark | None, loop_state_act: Mark | None) -> Mark | None:
    """The newer of a person's last act on the loop state and the oldest attributed commit."""
    marks = [mark for mark in (oldest_attributed, loop_state_act) if mark is not None]
    return min(marks, key=lambda mark: mark.position, default=None)


def reference_commit(facts: VaultHistoryFacts, topic: str) -> Mark | None:
    """The commit whose loop state is ``topic``'s reference; ``None`` when there is none."""
    return reference_mark(facts.oldest_attributed, facts.topic(topic).loop_state_act)


# --- flagged commits -------------------------------------------------------------------------


def flagged_by_topic(facts: VaultHistoryFacts) -> Mapping[str, tuple[UnpushedCommit, ...]]:
    """Each topic's flagged commits, newest first; a topic with none is absent."""
    flagged: dict[str, list[UnpushedCommit]] = {}
    for commit in facts.unpushed:
        for topic in sorted(commit.topics):
            if _is_flagged(facts, commit, topic):
                flagged.setdefault(topic, []).append(commit)
    return {topic: tuple(commits) for topic, commits in flagged.items()}


def _is_flagged(facts: VaultHistoryFacts, commit: UnpushedCommit, topic: str) -> bool:
    revert = facts.latest_unattended_revert
    if revert is not None and revert.position < commit.position:
        return False
    match commit.author:
        case Unattributed():
            oldest = facts.oldest_attributed
            return oldest is not None and oldest.position > commit.position
        case Unattended():
            return not isinstance(commit.switch[topic], On)
        case _:
            return False


# --- the instrument's drift ------------------------------------------------------------------

_EMPTY_STATE = LoopState(topic="absent")
# Each pair is one thing the loop state holds: what its baseline was measured as, and how many
# runs (which measurements) it averages. Named by what they hold, not as the baseline's fields.
_MEASURED_AS = attrgetter(
    "baseline_scalar",
    "baseline_harness_version",
    "baseline_corpus_ref",
    "baseline_golden_manifest_sha",
)
_AVERAGED_OVER = attrgetter("baseline_runs", "baseline_measurements")


def instrument_drift(
    facts: VaultHistoryFacts, topic: str, head_state: LoopState | None
) -> InstrumentDrift:
    """The parts of the instrument's drift that hold for ``topic``; empty when none does.

    ``head_state`` is the loop state at the head (``None``: no file, read as the empty state).
    """
    history = facts.topic(topic)
    parts: set[DriftPart] = set()
    changed = _loop_state_changes(head_state, history.reference)
    if changed:
        parts.add(LoopStateDrift(changed))
    if _set_moved(history.golden, facts.oldest_attributed, "golden_set"):
        parts.add(GoldenSetDrift())
    if _set_moved(history.canary, facts.oldest_attributed, "canary"):
        parts.add(CanaryDrift())
    return frozenset(parts)


def _loop_state_changes(
    head_state: LoopState | None, reference: ReferenceReading
) -> frozenset[LoopStateField]:
    """The fields of part (a) that differ; the loop's own bookkeeping moves none of them.

    A run count or a measurement list that moves *with* the baseline's value, instrument, corpus
    or golden set is a first observation, a ``best`` raise or an instrument re-freeze: the loop's
    own act, which the record cannot tell from a hand's. It counts only when nothing else moved.
    """
    if isinstance(reference, NoReference):
        return frozenset()
    head = head_state or _EMPTY_STATE
    stored = reference.state or _EMPTY_STATE
    changed: set[LoopStateField] = set()
    if head.band != stored.band:
        changed.add("band")
    if head.baseline_policy != stored.baseline_policy:
        changed.add("policy")
    if _MEASURED_AS(head) == _MEASURED_AS(stored) and _AVERAGED_OVER(head) != _AVERAGED_OVER(
        stored
    ):
        changed.add("runs")
    return frozenset(changed)


def _set_moved(touch: Touch | None, oldest_attributed: Mark | None, which: InstrumentSet) -> bool:
    """Whether the set's newest change is newer than the attributed history and not a person's act."""
    if touch is None or oldest_attributed is None:
        return False
    return touch.mark.position < oldest_attributed.position and not is_persons_act_on(
        touch.author, which
    )


def topic_unattended(
    facts: VaultHistoryFacts, topic: str, head_state: LoopState | None
) -> TopicUnattended:
    """The two counts the attention row takes from ``topic``."""
    return TopicUnattended(
        drift_parts=len(instrument_drift(facts, topic, head_state)),
        flagged=len(flagged_by_topic(facts).get(topic, ())),
    )


# --- the tip run -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TipRun:
    """The unattended commits at the default branch's tip, newest first, and the commit they sit on.

    ``commits`` follows first parents only; ``base`` is the commit the walk stopped at: the newest
    attended commit, a merge that brings one in, or the upstream's side of the history.
    """

    base: str
    commits: tuple[UnpushedCommit, ...]


def tip_run(facts: VaultHistoryFacts) -> TipRun | None:
    """The tip run, or ``None`` when the tip is not an unattended unpushed commit.

    A run that would reach a commit with no parent has no base to return to and is no run.
    """
    by_sha = {commit.sha: commit for commit in facts.unpushed}
    run: list[UnpushedCommit] = []
    base: str | None = None
    cursor = facts.unpushed[0] if facts.unpushed else None
    while cursor is not None and _can_be_undone(cursor, by_sha):
        if not cursor.parents:
            return None
        run.append(cursor)
        base = cursor.parents[0]
        cursor = by_sha.get(base)
    if base is None:
        return None
    return TipRun(base, tuple(run))


def _can_be_undone(commit: UnpushedCommit, by_sha: Mapping[str, UnpushedCommit]) -> bool:
    """Whether the commit, and every commit it merges in, is unattended and unpushed.

    A side that reaches a pushed commit the first parent's side does not (another machine's work,
    fetched and merged by hand) is no run to undo: moving the branch back would drop it.
    """
    if isinstance(commit.author, Attended):
        return False
    if len(commit.parents) < 2:
        return True
    first, first_exits = _reachable(commit.parents[:1], by_sha)
    side, side_exits = _reachable(commit.parents[1:], by_sha)
    if side_exits - first_exits:
        return False
    return not any(isinstance(by_sha[sha].author, Attended) for sha in side - first)


def _reachable(
    starts: tuple[str, ...], by_sha: Mapping[str, UnpushedCommit]
) -> tuple[set[str], set[str]]:
    """The unpushed commits reachable from ``starts``, and the pushed commits the walk leaves at."""
    seen: set[str] = set()
    exits: set[str] = set()
    pending = list(starts)
    while pending:
        sha = pending.pop()
        if sha not in by_sha:
            exits.add(sha)
        elif sha not in seen:
            seen.add(sha)
            pending.extend(by_sha[sha].parents)
    return seen, exits
