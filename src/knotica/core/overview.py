"""The overview's answer as a value, and the one renderer both surfaces print.

An overview lists every configured vault. A vault is read or it is a hole, and so is each of
its topics, so a hole is its own type: a topic that could not be read has a name and a reason
and nothing else, and cannot be handed a score or an autonomy. A vault's ``attention`` is computed
from its topics' signals each time it is asked for and is never stored, so it cannot disagree
with them.

A vault read carries its connection to the catalog (``Connection``), and ``managed`` and
``managed_reason`` are worded from it alone. The catalog is one more row of the list, never a
vault with topics: a ``CatalogRow``, or a ``CatalogHole`` when it cannot be read.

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
from knotica.core.catalog.state import (
    CatalogProblem,
    CatalogState,
    Connected,
    Connection,
    Stale,
    Standalone,
    StandaloneReason,
)
from knotica.core.config import VaultProblem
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
    "CatalogHole",
    "CatalogRow",
    "FlightUnavailable",
    "Managed",
    "Overview",
    "OverviewEntry",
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
    """How a vault stands with the catalog; ``catalog`` is the catalog's own word for itself."""

    STANDALONE = "standalone"
    CONNECTED = "connected"
    STALE = "stale"
    CATALOG = "catalog"


def _managed_by(connection: Connection) -> Managed:
    match connection:
        case Connected():
            return Managed.CONNECTED
        case Stale():
            return Managed.STALE
        case Standalone():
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
    """A topic that was read. ``band`` is the rendered mapping ``metrics_read`` answers and
    ``floors`` the one ``wiki_status`` answers without its newest verdict, each kept as it is so
    the two cannot differ."""

    name: str
    score: Score | None
    band: Mapping[str, object]
    trend: Trend
    last_activity: Activity
    signals: tuple[Signal, ...]
    autonomy: Autonomy
    goals: GoalsSummary
    work_in_flight: WorkInFlight | FlightUnavailable
    floors: Mapping[str, object]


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
    connection: Connection
    last_activity: Activity
    topics: tuple[TopicEntry, ...]

    @property
    def managed(self) -> Managed:
        return _managed_by(self.connection)

    @property
    def managed_reason(self) -> StandaloneReason | None:
        """Why the vault is on its own; ``None`` for a vault that is not."""
        return self.connection.reason if isinstance(self.connection, Standalone) else None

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
class CatalogRow:
    """The registered catalog as it stands: its state, its newest build and how many vaults it lists.

    It holds no topics and no attention counts, so it cannot be read as a knowledge vault.
    """

    name: str
    default: bool
    state: CatalogState
    built_at: str | None
    built_commit: str | None
    vaults_listed: int


@dataclass(frozen=True)
class CatalogHole:
    """A registered catalog that cannot be read: why, from a closed set, and nothing else."""

    name: str
    default: bool
    reason: VaultProblem | CatalogProblem


OverviewEntry = VaultEntry | CatalogRow | CatalogHole


@dataclass(frozen=True)
class Overview:
    """Every configured vault, the catalog among them, in the order the listing gives them."""

    vaults: tuple[OverviewEntry, ...]


def render_overview(overview: Overview) -> dict[str, object]:
    """The answer as plain values; the one rendering every surface prints."""
    return {"vaults": [_render_entry(entry) for entry in overview.vaults]}


def _render_entry(entry: OverviewEntry) -> dict[str, object]:
    match entry:
        case CatalogRow():
            return _render_catalog(entry)
        case CatalogHole():
            return {
                **_identity(entry.name, entry.default, Managed.CATALOG),
                "status": "unavailable",
                "reason": entry.reason.value,
            }
        case VaultHole():
            return {
                **_identity(entry.name, entry.default, entry.managed),
                "status": "unavailable",
                "reason": entry.reason.value,
            }
        case VaultRead():
            return _render_vault(entry)


def _identity(name: str, default: bool, managed: Managed) -> dict[str, object]:
    return {"name": name, "default": default, "managed": managed.value}


def _render_catalog(catalog: CatalogRow) -> dict[str, object]:
    return {
        **_identity(catalog.name, catalog.default, Managed.CATALOG),
        "status": "catalog",
        "catalog_state": catalog.state.value,
        "built_at": catalog.built_at,
        "built_commit": catalog.built_commit,
        "vaults_listed": catalog.vaults_listed,
    }


def _render_vault(vault: VaultRead) -> dict[str, object]:
    identity = _identity(vault.name, vault.default, vault.managed)
    reason = vault.managed_reason
    if reason is not None:
        identity["managed_reason"] = reason.value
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
        "floors": dict(topic.floors),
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
