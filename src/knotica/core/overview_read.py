"""The overview's reader: it gathers what the answer is built from, guarded, and nothing else.

``read_overview`` reads the catalog of configured vaults once and each vault by itself. A vault
with a problem is a hole and nothing of it is read. Otherwise three guards, each over
``READ_FAILURES``, decide what a failure of reading costs: the vault's listing (the vault is a
hole), the vault's history (its times, and its topics', are unavailable and the rest is read) and
each topic (the topic is a hole). A vault that cannot be read hides no other.

A topic is read in two halves. The gathering reads its loop state and the golden set in force
once each, the metrics window (paged back only when the newest window holds fewer than two
evaluation records), the dataset digest of the two newest evaluations' manifests, and the
attention row, which pays the canary's report once; the pure half then builds the score, the
band, the trend and the topic's activity from those values alone.

The topic's guard wraps the gathering and nothing else. What the guards catch is ``READ_FAILURES``, a failure
of reading a record (the operating system, git, a text that does not decode, a record a reader
refuses): the topic is then a hole with a reason and nothing else, so no path or error text can
reach the answer, and the failure goes to the server's log. Any other exception, and any raised
by the pure half, fails the call, because there it is a defect and not the vault's content.

Nothing is written, locked or kept between calls, and no process is started: the history is read
by ``last_activity``, which owns its git read.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from knotica.core.attention_signals import Signal
from knotica.core.band import render_band
from knotica.core.config import (
    CatalogEntry,
    ConfigProblem,
    VaultProblem,
    vault_catalog,
)
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.last_activity import ActivityRead, ActivityUnavailable, read_last_activity
from knotica.core.loop_state import LoopState, read_loop_state
from knotica.core.metrics import MAX_METRICS_LIMIT, read_metrics_window
from knotica.core.overview import (
    Activity,
    Overview,
    TopicEntry,
    TopicHole,
    TopicRead,
    VaultEntry,
    VaultHole,
    VaultRead,
    evaluations_newest_first,
    managed_of,
    score_of,
)
from knotica.core.records import MetricsRecord
from knotica.core.status_attention import attention_row
from knotica.core.status_noise import band_status_of
from knotica.core.topic_trend import TrendInputs, decide_trend
from knotica.core.topics import Unlistable, topic_listing
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore, VaultStore

__all__ = ["READ_FAILURES", "read_overview", "read_topic"]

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

    The configuration is read fresh each call, and the default is the vault it names.
    """
    catalog = vault_catalog(config_path)
    if isinstance(catalog, ConfigProblem):
        return catalog
    return Overview(
        tuple(_read_vault(entry, entry.name == catalog.default_name) for entry in catalog.entries)
    )


def _read_vault(entry: CatalogEntry, default: bool) -> VaultEntry:
    managed = managed_of(entry)
    # The catalog gives a root exactly when the entry has no path problem.
    if entry.root is None or entry.problem is not None:
        reason = entry.problem or VaultProblem.NO_PATH
        return VaultHole(entry.name, default, managed, reason)
    root = entry.root
    try:
        store = LocalFSStore(root)
        listing = topic_listing(store)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: vault %r could not be read: %r", entry.name, failure, exc_info=failure
        )
        return VaultHole(entry.name, default, managed, VaultProblem.UNREADABLE)
    names = [name for name in listing if not isinstance(name, Unlistable)]
    activity = _read_activity(root, entry.name, names)
    topics = tuple(
        _unlistable_hole(entry.name, item)
        if isinstance(item, Unlistable)
        else read_topic(store, root, entry.name, item, activity)
        for item in listing
    )
    return VaultRead(entry.name, default, managed, _vault_activity(activity), topics)


def _read_activity(
    root: Path, vault_name: str, topic_names: list[str]
) -> ActivityRead | ActivityUnavailable:
    """The vault's history, read once; any failure of reading leaves its times unavailable."""
    try:
        return read_last_activity(VaultVcs(root), topic_names)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: history of vault %r could not be read: %r",
            vault_name,
            failure,
            exc_info=failure,
        )
        return ActivityUnavailable()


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
    activity: ActivityRead | ActivityUnavailable,
) -> TopicEntry:
    """One topic of the vault at ``vault_root``, read, or a hole when a record cannot be read.

    ``activity`` is the vault's history, read once by the caller for every topic; the topic's
    own times are taken from it. ``vault_name`` names the vault in the log, never in the answer.
    """
    try:
        gathered = _gather(store, vault_root, topic)
    except READ_FAILURES as failure:
        _LOGGER.warning(
            "overview: topic %r of vault %r could not be read: %r",
            topic,
            vault_name,
            failure,
            exc_info=failure,
        )
        return TopicHole(topic)
    return _topic_read(topic, gathered, _activity_of(topic, activity))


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


def _gather(store: VaultStore, vault_root: Path, topic: str) -> _Gathered:
    loop_state = read_loop_state(store, topic)
    golden_in_force = read_golden_manifest_sha(store, topic)
    newest, previous = _two_newest_evaluations(store, topic)
    newest_digest, previous_digest = _digests(store, topic, newest, previous)
    attention = attention_row(
        store, vault_root, topic, loop_state=loop_state, golden_in_force=golden_in_force
    )
    return _Gathered(
        loop_state=loop_state,
        golden_in_force=golden_in_force,
        newest=newest,
        previous=previous,
        newest_digest=newest_digest,
        previous_digest=previous_digest,
        signals=attention.signals,
    )


def _topic_read(topic: str, gathered: _Gathered, activity: Activity) -> TopicRead:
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
