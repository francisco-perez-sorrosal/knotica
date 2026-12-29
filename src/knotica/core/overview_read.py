"""The overview's reader: it gathers what the answer is built from, guarded, and nothing else.

``read_overview`` reads the configured vaults once and each vault by itself. A vault
with a problem is a hole and nothing of it is read. Otherwise three guards, each over
``READ_FAILURES``, decide what a failure of reading costs: the vault's listing (the vault is a
hole), the vault's history (its times, and its topics', and the two unattended kinds are
unavailable, every topic reads ``off``, and the rest is read) and each topic (the topic is a
hole). A vault that cannot be read hides no other.

A vault's history is read once for all its topics: one log gives their times and the two
unattended kinds, and one batch of blobs gives their autonomy, so the git processes a vault
costs do not grow with its topics. The floors' switches and recorded verdicts are read for all
topics at once too, each guarded alone, so neither costs a topic anything else. A topic reads
``on`` only when the default branch's record
says so; a vault whose history cannot be read has every topic ``off``. The work in flight of
every topic is read once beside the history, from the vault's branches: when they cannot be
read, the three numbers are not known and nothing else about a topic changes.

A topic is read in two halves. The gathering reads its loop state (strictly: one this build
cannot read makes the topic a hole, never an empty state) and the golden set in force once
each, the metrics window (paged back only when the newest window holds fewer than two
evaluation records), the dataset digest of the two newest evaluations' manifests, and the
attention row, which pays the canary's report once; the pure half then builds the score, the
band, the trend and the topic's activity from those values alone.

The topic's guard wraps the gathering and nothing else. What the guards catch is ``READ_FAILURES``, a failure
of reading a record (the operating system, git, a text that does not decode, a record a reader
refuses): the topic is then a hole with a reason and nothing else, so no path or error text can
reach the answer, and the failure goes to the server's log. Any other exception, and any raised
by the pure half, fails the call, because there it is a defect and not the vault's content.

Nothing is written, locked or kept between calls, and no process is started here: the history
is read by ``VaultVcs`` and ``read_vault_history``, which own their git reads.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from knotica.core.attention_signals import Signal
from knotica.core.autonomy import AutonomyReading, Off, On, read_switches
from knotica.core.band import render_band
from knotica.core.catalog.stamp import Stamp
from knotica.core.catalog.state import (
    CatalogRead,
    CatalogUnreadable,
    Connection,
    NoCatalog,
    Standalone,
    StandaloneReason,
    connection_of,
    read_catalog,
)
from knotica.core.config import (
    ConfiguredVault,
    ConfigProblem,
    VaultProblem,
    configured_vaults,
)
from knotica.core.floors import switch as floors_switch
from knotica.core.floors.recorded import SwitchState, TopicVerdicts, floors_shown, read_verdicts
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.goals.project import GoalsSummary
from knotica.core.goals.read import goals_summary, read_goals_files
from knotica.core.goals.record import Absent as CharterAbsent
from knotica.core.goals.record import Unreadable as CharterUnreadable
from knotica.core.kept_whole import Absent, Unreadable, read_for_rewrite
from knotica.core.last_activity import ActivityRead, ActivityUnavailable, fold_activity
from knotica.core.loop_state import LoopState, loop_state_path
from knotica.core.metrics import MAX_METRICS_LIMIT, read_metrics_window
from knotica.core.overview import (
    Activity,
    Autonomy,
    CatalogHole,
    CatalogRow,
    FlightUnavailable,
    Managed,
    Overview,
    TopicEntry,
    TopicHole,
    TopicRead,
    VaultEntry,
    VaultHole,
    VaultRead,
    WorkInFlight,
    evaluations_newest_first,
    score_of,
)
from knotica.core.records import MetricsRecord
from knotica.core.session.flight import counts_by_topic
from knotica.core.status_attention import attention_row
from knotica.core.status_noise import band_status_of
from knotica.core.topic_trend import TrendInputs, decide_trend
from knotica.core.topics import Unlistable, topic_listing
from knotica.core.unattended_facts import VaultHistoryFacts
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.vault_charter import CHARTER_PATH, VaultCharterRead, parse
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_content import TextAbsent, TextUnreadable
from knotica.core.vcs_history import ActivityRow, HistoryRow
from knotica.store import LocalFSStore, VaultStore

__all__ = [
    "READ_FAILURES",
    "VaultReads",
    "autonomy_of",
    "floors_at_the_tip",
    "read_overview",
    "read_topic",
]

_LOGGER = logging.getLogger(__name__)

#: What a guard turns into a hole: a record the operating system or git could not give, a text
#: that does not decode, a record a reader refuses, a git process past its timeout. Declared once
#: and widened by no guard: a ``TypeError`` or any other exception is a defect and fails the call.
READ_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    GitError,
    UnicodeError,
    ValueError,
    subprocess.TimeoutExpired,
)

#: The trend compares the newest evaluation with the one before it.
_EVALUATIONS_COMPARED = 2

#: Where each generation's evaluation leaves its manifest, and the digest of the golden set it
#: names (the layout the harness writes, ``evals/harness/paths.py``).
_EVAL_RUNS = ".knotica/eval-runs"
_MANIFEST = "manifest.json"
_DATASET_DIGEST = "dataset_sha256"

#: A manifest's own read also takes a nesting deeper than the parser reads: it is a manifest
#: that cannot say its digest, never a hole.
_MANIFEST_READ_FAILURES: tuple[type[BaseException], ...] = (*READ_FAILURES, RecursionError)


def read_overview(config_path: str | os.PathLike[str] | None = None) -> Overview | ConfigProblem:
    """Every configured vault, read; the configuration's own problem when it cannot be read.

    The configuration is read fresh each call, and the default is the vault it names. The catalog
    is read once for the whole call and is one entry of the answer, never read as a vault.
    """
    vaults = configured_vaults(config_path)
    if isinstance(vaults, ConfigProblem):
        return vaults
    catalog = read_catalog(vaults)
    against = catalog.stamp if isinstance(catalog, CatalogRead) else catalog
    knowledge = {entry.name for entry in vaults.knowledge}
    return Overview(
        tuple(
            _catalog_entry(entry, default, catalog)
            if entry.name == vaults.catalog_name
            else _read_vault(entry, default, against)
            for entry in vaults.entries
            if entry.name in knowledge or entry.name == vaults.catalog_name
            for default in (entry.name == vaults.default_name,)
        )
    )


def _catalog_entry(
    entry: ConfiguredVault, default: bool, catalog: CatalogRead | NoCatalog | CatalogUnreadable
) -> CatalogRow | CatalogHole:
    if isinstance(catalog, CatalogRead):
        return CatalogRow(
            entry.name,
            default,
            catalog.state,
            catalog.built_at,
            catalog.built_commit,
            catalog.vaults_listed,
        )
    reason = catalog.reason if isinstance(catalog, CatalogUnreadable) else VaultProblem.NO_PATH
    return CatalogHole(entry.name, default, reason)


def _read_vault(
    entry: ConfiguredVault, default: bool, catalog: Stamp | NoCatalog | CatalogUnreadable
) -> VaultEntry:
    # A configured vault has a root exactly when the entry has no path problem.
    if entry.root is None or entry.problem is not None:
        reason = entry.problem or VaultProblem.NO_PATH
        return VaultHole(entry.name, default, Managed.STANDALONE, reason)
    root = entry.root
    try:
        store = LocalFSStore(root)
        listing = topic_listing(store)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: vault %r could not be read: %r", entry.name, failure, exc_info=failure
        )
        return VaultHole(entry.name, default, Managed.STANDALONE, VaultProblem.UNREADABLE)
    names = [name for name in listing if not isinstance(name, Unlistable)]
    reads = _read_vault_history(root, entry.name, names, catalog)
    topics = tuple(
        _unlistable_hole(entry.name, item)
        if isinstance(item, Unlistable)
        else read_topic(store, root, entry.name, item, reads)
        for item in listing
    )
    return VaultRead(entry.name, default, reads.connection, _vault_activity(reads.activity), topics)


def autonomy_of(reading: AutonomyReading) -> Autonomy:
    """The word a surface shows for a reading: ``on`` for ``On`` and ``off`` for every cause."""
    return "on" if isinstance(reading, On) else "off"


def floors_at_the_tip(
    vcs: VaultVcs, vault_name: str, topic_names: list[str]
) -> dict[str, tuple[SwitchState, TopicVerdicts | None]]:
    """Each topic's floors' switch and recorded verdicts, read once however many the topics.

    A switch that cannot be read is off, and verdicts that cannot are ``None``: unknown, never
    none. Each is guarded alone, so the one does not hide the other.
    """
    switches = _or_nothing(
        lambda: floors_switch.read_switches(vcs, topic_names), vault_name, "floors' switches"
    )
    found = _or_nothing(lambda: read_verdicts(vcs, topic_names), vault_name, "floors' verdicts")
    return {
        name: (
            floors_switch.state_of(switches[name]) if name in switches else "off",
            found.get(name),
        )
        for name in topic_names
    }


def _or_nothing[Found](
    read: Callable[[], Mapping[str, Found]], vault_name: str, what: str
) -> Mapping[str, Found]:
    try:
        return read()
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: %s of vault %r could not be read: %r",
            what,
            vault_name,
            failure,
            exc_info=failure,
        )
        return {}


@dataclass(frozen=True)
class VaultReads:
    """What a vault's git gives for all its topics, read once: their times, the two unattended
    kinds' facts, each topic's autonomy and floors at the default branch's tip, and each topic's
    work in flight, which is not known for any topic when the vault's branches could not be read.
    Its connection to the catalog is one more fact of the same git: a vault whose git cannot be
    read has a charter nothing can rely on."""

    activity: ActivityRead | ActivityUnavailable
    history: VaultHistoryFacts | HistoryUnavailable
    switches: Mapping[str, AutonomyReading]
    work_in_flight: Mapping[str, WorkInFlight] | FlightUnavailable = FlightUnavailable()
    connection: Connection = Standalone(StandaloneReason.CHARTER_UNREADABLE)
    floors: Mapping[str, Mapping[str, object]] = field(default_factory=dict)


def _read_vault_history(
    root: Path,
    vault_name: str,
    topic_names: list[str],
    catalog: Stamp | NoCatalog | CatalogUnreadable,
) -> VaultReads:
    """The vault's reads, one history log among them; a failure of reading leaves nothing known.

    Nothing known is the safe answer: no times, neither kind decided, and every topic ``off``,
    so a vault whose git cannot be read never shows a topic the loop may work on.
    """
    try:
        vcs = VaultVcs(root)
        default = vcs.default_ref()
        rows = vcs.history_rows(default)
        switches = read_switches(vcs, default, topic_names)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: history of vault %r could not be read: %r",
            vault_name,
            failure,
            exc_info=failure,
        )
        return VaultReads(
            ActivityUnavailable(),
            HistoryUnavailable(type(failure).__name__),
            {name: Off("unreadable") for name in topic_names},
        )
    history = read_vault_history(vcs, topic_names, rows=rows)
    if isinstance(history, HistoryUnavailable):
        _LOGGER.warning(
            "overview: unattended history of vault %r could not be read: %s",
            vault_name,
            history.reason,
        )
    return VaultReads(
        fold_activity(_activity_rows(rows), topic_names),
        history,
        switches,
        _read_work_in_flight(vcs, vault_name, topic_names),
        _connection_in(vcs, vault_name, catalog),
        {
            name: floors_shown(*shown)
            for name, shown in floors_at_the_tip(vcs, vault_name, topic_names).items()
        },
    )


def _connection_in(
    vcs: VaultVcs, vault_name: str, catalog: Stamp | NoCatalog | CatalogUnreadable
) -> Connection:
    """The vault's connection to the catalog, from its charter and tip at the default branch.

    Two reads, constant in the vault's topics. A failure of reading leaves a charter nothing can
    rely on, and the vault reads on its own for that.
    """
    try:
        tip = vcs.default_tip()
        charter = _charter_at(vcs, tip)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: charter of vault %r could not be read: %r",
            vault_name,
            failure,
            exc_info=failure,
        )
        tip, charter = None, CharterUnreadable("read_failed", type(failure).__name__)
    return connection_of(charter, catalog, vault_name, tip)


def _charter_at(vcs: VaultVcs, tip: str | None) -> VaultCharterRead:
    """The charter at ``tip``, never the working tree's; a vault with no commit has none."""
    text = None if tip is None else vcs.text_at(tip, CHARTER_PATH)
    if text is None or isinstance(text, TextAbsent):
        return CharterAbsent()
    if isinstance(text, TextUnreadable):
        return CharterUnreadable(text.reason)
    return parse(text)


def _read_work_in_flight(
    vcs: VaultVcs, vault_name: str, topic_names: list[str]
) -> Mapping[str, WorkInFlight] | FlightUnavailable:
    """Every topic's work in flight from the vault's branches, one read; unavailable when they fail.

    A failure here costs this field alone: the history is already read and each topic still is.
    """
    try:
        found = counts_by_topic(vcs, topic_names)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: work in flight of vault %r could not be read: %r",
            vault_name,
            failure,
            exc_info=failure,
        )
        return FlightUnavailable()
    return {
        topic: WorkInFlight(counts.open_claims, counts.awaiting_gate, counts.awaiting_rework)
        for topic, counts in found.items()
    }


def _activity_rows(rows: Sequence[HistoryRow]) -> list[ActivityRow]:
    """The history's rows cut to the top-level names each touched, as ``activity_rows`` cuts them."""
    return [
        ActivityRow(
            row.sha,
            row.committed_at,
            row.trailers,
            frozenset(path.split(b"/", 1)[0] for path in row.paths),
        )
        for row in rows
    ]


def _vault_activity(activity: ActivityRead | ActivityUnavailable) -> Activity:
    return activity if isinstance(activity, ActivityUnavailable) else activity.vault


def _unlistable_hole(vault_name: str, folder: Unlistable) -> TopicHole:
    _LOGGER.warning("overview: topic %r of vault %r could not be listed", folder.name, vault_name)
    return TopicHole(folder.name)


def read_topic(
    store: VaultStore,
    vault_root: Path,
    vault_name: str,
    topic: str,
    reads: VaultReads,
) -> TopicEntry:
    """One topic of the vault at ``vault_root``, read, or a hole when a record cannot be read.

    ``reads`` is the vault's git, read once by the caller for every topic; the topic's own times,
    unattended facts and autonomy are taken from it. ``vault_name`` names the vault in the log,
    never in the answer.
    """
    try:
        gathered = _gather(store, vault_root, topic, reads.history)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: topic %r of vault %r could not be read: %r",
            topic,
            vault_name,
            failure,
            exc_info=failure,
        )
        return TopicHole(topic)
    return _topic_read(
        topic,
        gathered,
        _activity_of(topic, reads.activity),
        autonomy_of(reads.switches[topic]),
        _flight_of(topic, reads.work_in_flight),
        reads.floors.get(topic) or floors_shown("off", None),
    )


@dataclass(frozen=True, kw_only=True)
class _Gathered:
    """Everything one topic's entry is built from, as read."""

    loop_state: LoopState | None
    golden_in_force: str | None
    newest: MetricsRecord | None
    previous: MetricsRecord | None
    newest_digest: str | None
    previous_digest: str | None
    signals: tuple[Signal, ...]
    goals: GoalsSummary


def _gather(
    store: VaultStore, vault_root: Path, topic: str, history: VaultHistoryFacts | HistoryUnavailable
) -> _Gathered:
    loop_state = _read_loop_state_strictly(store, topic)
    golden_in_force = read_golden_manifest_sha(store, topic)
    newest, previous = _two_newest_evaluations(store, topic)
    newest_digest, previous_digest = _digests(store, topic, newest, previous)
    attention = attention_row(
        store,
        vault_root,
        topic,
        loop_state=loop_state,
        golden_in_force=golden_in_force,
        history=history,
    )
    return _Gathered(
        loop_state=loop_state,
        golden_in_force=golden_in_force,
        newest=newest,
        previous=previous,
        newest_digest=newest_digest,
        previous_digest=previous_digest,
        signals=attention.signals,
        goals=goals_summary(read_goals_files(store, topic)),
    )


def _read_loop_state_strictly(store: VaultStore, topic: str) -> LoopState | None:
    """The topic's loop state, ``None`` only when there is none; one this build cannot read raises.

    The lenient reader gives ``None`` for both, and an empty state read in place of a record the
    build cannot parse would show a band the topic does not have, so the topic is a hole.
    """
    stored = read_for_rewrite(store, loop_state_path(topic), LoopState)
    if isinstance(stored, Unreadable):
        raise ValueError(f"the loop state cannot be read: {stored.reason}")
    return None if isinstance(stored, Absent) else stored.value


def _topic_read(
    topic: str,
    gathered: _Gathered,
    activity: Activity,
    autonomy: Autonomy,
    work_in_flight: WorkInFlight | FlightUnavailable,
    floors: Mapping[str, object],
) -> TopicRead:
    band = band_status_of(gathered.loop_state, gathered.golden_in_force)
    trend = decide_trend(
        TrendInputs(
            newest=gathered.newest,
            previous=gathered.previous,
            newest_digest=gathered.newest_digest,
            previous_digest=gathered.previous_digest,
            band=band,
        )
    )
    return TopicRead(
        name=topic,
        score=None if gathered.newest is None else score_of(gathered.newest),
        band=render_band(band),
        trend=trend,
        last_activity=activity,
        signals=gathered.signals,
        autonomy=autonomy,
        goals=gathered.goals,
        work_in_flight=work_in_flight,
        floors=floors,
    )


def _flight_of(
    topic: str, work_in_flight: Mapping[str, WorkInFlight] | FlightUnavailable
) -> WorkInFlight | FlightUnavailable:
    """The topic's counts from the vault's, or unavailable with them."""
    return (
        work_in_flight if isinstance(work_in_flight, FlightUnavailable) else work_in_flight[topic]
    )


def _activity_of(topic: str, activity: ActivityRead | ActivityUnavailable) -> Activity:
    """The topic's times from the vault's history, or unavailable with it."""
    if isinstance(activity, ActivityUnavailable):
        return activity
    return activity.topics[topic]


def _two_newest_evaluations(
    store: VaultStore, topic: str
) -> tuple[MetricsRecord | None, MetricsRecord | None]:
    """The newest evaluation record and the one before it, each ``None`` when there is none.

    The newest window is usually enough; it is paged back only while it holds fewer than two
    evaluation records and has older ones, since a run of baseline probes can fill a window.
    """
    found: list[MetricsRecord] = []
    before: int | None = None
    while True:
        window = read_metrics_window(
            store, topic, limit=MAX_METRICS_LIMIT, before_generation=before
        )
        found.extend(evaluations_newest_first(window["records"]))
        if len(found) >= _EVALUATIONS_COMPARED or not window["has_more"]:
            break
        before = window["next_before_generation"]
    newest = found[0] if found else None
    previous = found[1] if len(found) > 1 else None
    return newest, previous


def _digests(
    store: VaultStore,
    topic: str,
    newest: MetricsRecord | None,
    previous: MetricsRecord | None,
) -> tuple[str | None, str | None]:
    """Each generation's golden-set digest, read only when the two records could be compared."""
    if newest is None or previous is None or newest.harness_version != previous.harness_version:
        return None, None
    return (
        _dataset_digest(store, topic, newest.generation),
        _dataset_digest(store, topic, previous.generation),
    )


def _dataset_digest(store: VaultStore, topic: str, generation: int) -> str | None:
    """The digest a generation's manifest names, or ``None`` for one that cannot say.

    A manifest that is missing, unreadable, malformed, nested past the parser's depth, or
    reached through a link is ``None``, so the trend reads ``not_comparable``: a bad manifest
    is a trend that cannot be told, never a topic that cannot be read.
    """
    path = f"{topic}/{_EVAL_RUNS}/gen-{generation}/{_MANIFEST}"
    try:
        if store.is_linked(path):
            return None
        manifest = json.loads(store.read_text(path))
    except _MANIFEST_READ_FAILURES:
        return None
    digest = manifest.get(_DATASET_DIGEST) if isinstance(manifest, dict) else None
    return digest if isinstance(digest, str) and digest else None
