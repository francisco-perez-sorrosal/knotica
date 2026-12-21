"""The overview's answer as a value, and the one renderer both surfaces print.

An overview lists every configured vault. A vault is read or it is a hole, and so is each of
its topics, so a hole is its own type: a topic that could not be read has a name and a reason
and nothing else, and cannot be handed a score or an autonomy. A vault's ``attention`` is computed
from its topics' signals each time it is asked for and is never stored, so it cannot disagree
with them.

A score is the newest *evaluation* record's, and an evaluation record is one a person can read
as the topic's own: not a baseline probe's fixed zero, with examples behind it, and a finite
scalar. ``Score`` is built by ``score_of`` alone, which refuses any other record.

``render_overview`` is the only place the answer becomes plain values. Nothing here holds a
path or the text of an error, so none can reach the answer; the reasons are closed sets. The
module reads no file and no clock: the reader gathers, this module decides and renders.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from knotica.core.attention_signals import (
    AttentionCounts,
    Signal,
    attention_counts,
    render_signals,
)
from knotica.core.config import ConfiguredVault, VaultProblem
from knotica.core.goals.project import GoalsSummary, summary_dict
from knotica.core.last_activity import ActivityUnavailable, Times
from knotica.core.metrics import (
    BASELINE_PROBE_HARNESS_VERSION,
    LEGACY_BASELINE_PROBE_HARNESS_VERSIONS,
)
from knotica.core.records import MetricsRecord
from knotica.core.topic_trend import Trend, render_trend

__all__ = [
    "Activity",
    "Autonomy",
    "FlightUnavailable",
    "Managed",
    "Overview",
    "Score",
    "TopicEntry",
    "TopicHole",
    "TopicRead",
    "VaultEntry",
    "VaultHole",
    "VaultRead",
    "WorkInFlight",
    "evaluations_newest_first",
    "is_evaluation",
    "managed_of",
    "render_overview",
    "score_of",
]

#: Harness versions of a baseline probe, whose record is a fixed zero and never a score.
_PROBE_HARNESS_VERSIONS = frozenset(
    {BASELINE_PROBE_HARNESS_VERSION, *LEGACY_BASELINE_PROBE_HARNESS_VERSIONS}
)

#: When and by whom a vault or a topic was last touched, or that the history could not be read.
Activity = Times | ActivityUnavailable


#: Whether the loop may work on a topic: ``on`` only when its person switched it on.
Autonomy = Literal["on", "off"]


class Managed(StrEnum):
    """How a vault relates to the catalog; a later member is added for a vault it manages."""

    STANDALONE = "standalone"


def managed_of(entry: ConfiguredVault) -> Managed:
    """How a configured vault is managed: derived here for every entry, never configured."""
    return Managed.STANDALONE


@dataclass(frozen=True)
class Score:
    """A topic's newest evaluation record's scalar, with where it came from."""

    scalar: float
    generation: int
    timestamp: str
    harness_version: str


def is_evaluation(record: MetricsRecord) -> bool:
    """Whether a record is an evaluation: no probe's harness, examples behind it, a finite scalar."""
    return (
        record.harness_version not in _PROBE_HARNESS_VERSIONS
        and record.n_examples > 0
        and math.isfinite(record.scalar)
    )


def score_of(record: MetricsRecord) -> Score:
    """The one way a ``Score`` is built; a record that is not an evaluation is refused."""
    if not is_evaluation(record):
        raise ValueError(
            f"generation {record.generation} ({record.harness_version}) is not an evaluation record"
        )
    return Score(record.scalar, record.generation, record.timestamp, record.harness_version)


def evaluations_newest_first(records: Iterable[MetricsRecord]) -> list[MetricsRecord]:
    """The evaluation records among ``records``, the highest generation first."""
    return sorted(
        filter(is_evaluation, records), key=lambda record: record.generation, reverse=True
    )


@dataclass(frozen=True)
class WorkInFlight:
    """How many items of a topic are in flight: open claims, work at the gate, work to rework."""

    open_claims: int
    awaiting_gate: int
    awaiting_rework: int


@dataclass(frozen=True)
class FlightUnavailable:
    """The vault's branches could not be read, so a topic's work in flight is not known."""


@dataclass(frozen=True)
class TopicRead:
    """A topic that was read. ``band`` is the rendered mapping ``metrics_read`` answers, kept as
    it is so the two cannot differ."""

    name: str
    score: Score | None
    band: Mapping[str, object]
    trend: Trend
    last_activity: Activity
    signals: tuple[Signal, ...]
    autonomy: Autonomy
    goals: GoalsSummary
    work_in_flight: WorkInFlight | FlightUnavailable


@dataclass(frozen=True)
class TopicHole:
    """A topic that could not be read: its name and why, and no other field."""

    name: str
    reason: Literal["unreadable"] = "unreadable"


TopicEntry = TopicRead | TopicHole


@dataclass(frozen=True)
class VaultRead:
    """A vault that was read, with its topics in the order knotica lists them."""

    name: str
    default: bool
    managed: Managed
    last_activity: Activity
    topics: tuple[TopicEntry, ...]

    @property
    def attention(self) -> AttentionCounts:
        """Its topics' signal rows counted by urgency, computed and never stored."""
        return attention_counts(
            signal
            for topic in self.topics
            if isinstance(topic, TopicRead)
            for signal in topic.signals
        )


@dataclass(frozen=True)
class VaultHole:
    """A vault that could not be read: why, from a closed set, and nothing else."""

    name: str
    default: bool
    managed: Managed
    reason: VaultProblem


VaultEntry = VaultRead | VaultHole


@dataclass(frozen=True)
class Overview:
    """Every configured vault, in the order the listing gives them."""

    vaults: tuple[VaultEntry, ...]


def render_overview(overview: Overview) -> dict[str, object]:
    """The answer as plain values; the one rendering every surface prints."""
    return {"vaults": [_render_vault(vault) for vault in overview.vaults]}


def _render_vault(vault: VaultEntry) -> dict[str, object]:
    identity: dict[str, object] = {
        "name": vault.name,
        "default": vault.default,
        "managed": vault.managed.value,
    }
    if isinstance(vault, VaultHole):
        return {**identity, "status": "unavailable", "reason": vault.reason.value}
    attention = vault.attention
    return {
        **identity,
        "status": "read",
        "last_activity": _render_activity(vault.last_activity),
        "attention": {
            "blocked": attention.blocked,
            "waiting": attention.waiting,
            "running": attention.running,
        },
        "topics": [_render_topic(topic) for topic in vault.topics],
    }


def _render_topic(topic: TopicEntry) -> dict[str, object]:
    if isinstance(topic, TopicHole):
        return {"name": topic.name, "status": "unavailable", "reason": topic.reason}
    return {
        "name": topic.name,
        "status": "read",
        "score": None if topic.score is None else _render_score(topic.score),
        "band": dict(topic.band),
        "trend": render_trend(topic.trend),
        "last_activity": _render_activity(topic.last_activity),
        "signals": render_signals(topic.signals),
        "autonomy": topic.autonomy,
        "goals": summary_dict(topic.goals),
        "work_in_flight": _render_flight(topic.work_in_flight),
    }


def _render_flight(flight: WorkInFlight | FlightUnavailable) -> dict[str, int] | None:
    if isinstance(flight, FlightUnavailable):
        return None
    return {
        "open_claims": flight.open_claims,
        "awaiting_gate": flight.awaiting_gate,
        "awaiting_rework": flight.awaiting_rework,
    }


def _render_score(score: Score) -> dict[str, object]:
    return {
        "scalar": score.scalar,
        "generation": score.generation,
        "timestamp": score.timestamp,
        "harness_version": score.harness_version,
    }


def _render_activity(activity: Activity) -> dict[str, object]:
    if isinstance(activity, ActivityUnavailable):
        return {"status": "unavailable"}
    times = {str(kind): moment for kind, moment in activity.rendered().items()}
    return {"status": "read", **times}
