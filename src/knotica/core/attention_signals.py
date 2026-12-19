"""What needs a person's attention, decided from facts alone and kept as data.

A topic's needs form a closed set of signal kinds. Each kind's urgency and lane sit in one
table (``SIGNAL_RULES``), each kind's condition in one function (``_count``), and the rows a
topic raises are found by walking the enum, so the order the rows come in is the order the
kinds are declared in, never a second list. A later kind is added here and nowhere else: the
enum, a row in the table, one case in ``_count`` (a type checker refuses the case left out,
an import refuses the row left out).

The module reads nothing and imports nothing of ``knotica``: its input is the facts a caller
already read (``AttentionFacts``), so every surface that shows a signal shows the same
decision. The facts hold a fired canary alarm only as the fact of its presence; a row never
carries the alarm's words.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, assert_never

__all__ = [
    "ARENA_ABORTED",
    "SIGNAL_RULES",
    "AttentionCounts",
    "AttentionFacts",
    "Lane",
    "Signal",
    "SignalKind",
    "Urgency",
    "attention_counts",
    "render_signals",
    "signals_of",
]

#: The arena stage whose word raises a row; the stage's own enum lives in ``core.arena``,
#: which this module must not import, and a test holds the two words equal.
ARENA_ABORTED = "aborted"

Lane = Literal["fill", "improve", "tend"]


class SignalKind(StrEnum):
    """The closed set of kinds, in the order a topic's rows are given."""

    REFUSED_REWORK = "refused_rework"
    PENDING_SUGGESTIONS = "pending_suggestions"
    GAPS_AWAITING_DISCOVERY = "gaps_awaiting_discovery"
    GAPS_ANSWERED_IN_VAULT = "gaps_answered_in_vault"
    ARENA_ABORTED = "arena_aborted"
    BASELINE_UNREACHABLE = "baseline_unreachable"
    CANARY_ALARM = "canary_alarm"
    COMPILE_READY = "compile_ready"
    RUNNER_ACTIVE = "runner_active"
    INSTRUMENT_CHANGED = "instrument_changed"
    UNATTENDED_COMMITS = "unattended_commits"


class Urgency(StrEnum):
    BLOCKED = "blocked"
    WAITING = "waiting"
    RUNNING = "running"


#: Every kind's urgency and the lane a person goes to act on it.
SIGNAL_RULES: Mapping[SignalKind, tuple[Urgency, Lane]] = MappingProxyType(
    {
        SignalKind.REFUSED_REWORK: (Urgency.BLOCKED, "fill"),
        SignalKind.PENDING_SUGGESTIONS: (Urgency.WAITING, "fill"),
        SignalKind.GAPS_AWAITING_DISCOVERY: (Urgency.WAITING, "fill"),
        SignalKind.GAPS_ANSWERED_IN_VAULT: (Urgency.WAITING, "fill"),
        SignalKind.ARENA_ABORTED: (Urgency.BLOCKED, "improve"),
        SignalKind.BASELINE_UNREACHABLE: (Urgency.BLOCKED, "improve"),
        SignalKind.CANARY_ALARM: (Urgency.WAITING, "improve"),
        SignalKind.COMPILE_READY: (Urgency.WAITING, "improve"),
        SignalKind.RUNNER_ACTIVE: (Urgency.RUNNING, "improve"),
        SignalKind.INSTRUMENT_CHANGED: (Urgency.BLOCKED, "improve"),
        SignalKind.UNATTENDED_COMMITS: (Urgency.WAITING, "tend"),
    }
)


def _require_total(keys: Iterable[object]) -> None:
    """Refuse a table whose keys leave a kind out or name something that is not one."""
    declared: set[object] = set(SignalKind)
    present = set(keys)
    missing = declared - present
    unknown = present - declared
    if missing or unknown:
        named = sorted(str(item) for item in missing | unknown)
        raise RuntimeError(f"SIGNAL_RULES must hold exactly the signal kinds; off by {named}")


_require_total(SIGNAL_RULES)


@dataclass(frozen=True)
class Signal:
    """One row: a kind that holds of a topic and how many of it there are.

    The urgency and the lane are read from the table, so a row whose kind and urgency
    disagree cannot be built.
    """

    kind: SignalKind
    count: int

    def __post_init__(self) -> None:
        if self.count < 1:
            raise ValueError(f"a signal's count is at least 1, got {self.count} for {self.kind}")

    @property
    def urgency(self) -> Urgency:
        return SIGNAL_RULES[self.kind][0]

    @property
    def lane(self) -> Lane:
        return SIGNAL_RULES[self.kind][1]


@dataclass(frozen=True, kw_only=True)
class AttentionFacts:
    """What the rule is decided from, as one topic's reads gave it.

    Every field is required: a fact a caller forgets to read is a type error, not a quiet
    topic. ``canary_alarm`` is the alarm's object when the canary's alarm is fired and
    ``None`` otherwise. ``instrument_drift_parts`` is how many of the instrument's three
    parts moved without a person's act, and ``flagged_commits`` how many of the topic's
    unpushed commits no switch permitted: each a count the caller decided from the vault's
    history, which this module never sees.
    """

    refused_awaiting_rework: int
    pending: int
    suggestions_total: int
    open_gaps: int
    answered_in_vault: int
    arena_stage: str | None
    baseline_unreachable: bool
    canary_alarm: Mapping[str, object] | None
    compile_ready: bool
    runner_alive: bool
    instrument_drift_parts: int
    flagged_commits: int


def signals_of(facts: AttentionFacts) -> tuple[Signal, ...]:
    """The rows that hold of a topic, in the enum's order."""
    counted = ((kind, _count(kind, facts)) for kind in SignalKind)
    return tuple(Signal(kind, count) for kind, count in counted if count >= 1)


def _count(kind: SignalKind, facts: AttentionFacts) -> int:
    """How many of ``kind`` hold of the facts; below 1 means no row."""
    match kind:
        case SignalKind.REFUSED_REWORK:
            return facts.refused_awaiting_rework
        case SignalKind.PENDING_SUGGESTIONS:
            return facts.pending
        case SignalKind.GAPS_AWAITING_DISCOVERY:
            # Discovery has not run only while no suggestion was ever proposed; one old
            # suggestion beside open gaps hides them (the rule as the Home lane held it).
            return facts.open_gaps if facts.suggestions_total == 0 else 0
        case SignalKind.GAPS_ANSWERED_IN_VAULT:
            return facts.answered_in_vault
        case SignalKind.ARENA_ABORTED:
            return int(facts.arena_stage == ARENA_ABORTED)
        case SignalKind.BASELINE_UNREACHABLE:
            return int(facts.baseline_unreachable)
        case SignalKind.CANARY_ALARM:
            return int(facts.canary_alarm is not None)
        case SignalKind.COMPILE_READY:
            return int(facts.compile_ready)
        case SignalKind.RUNNER_ACTIVE:
            return int(facts.runner_alive)
        case SignalKind.INSTRUMENT_CHANGED:
            return facts.instrument_drift_parts
        case SignalKind.UNATTENDED_COMMITS:
            return facts.flagged_commits
        case _:
            assert_never(kind)


def render_signals(signals: Sequence[Signal]) -> list[dict[str, object]]:
    """The rows as plain values, the shape every surface answers."""
    return [
        {
            "kind": signal.kind.value,
            "urgency": signal.urgency.value,
            "lane": signal.lane,
            "count": signal.count,
        }
        for signal in signals
    ]


@dataclass(frozen=True)
class AttentionCounts:
    """How many rows of each urgency, counting rows and not their ``count``."""

    blocked: int
    waiting: int
    running: int


def attention_counts(signals: Iterable[Signal]) -> AttentionCounts:
    tally = Counter(signal.urgency for signal in signals)
    return AttentionCounts(
        blocked=tally[Urgency.BLOCKED],
        waiting=tally[Urgency.WAITING],
        running=tally[Urgency.RUNNING],
    )
