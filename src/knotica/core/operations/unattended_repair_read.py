"""What the repair reads of a vault: the facts its plan is taken from, and what the flagged commits changed.

:func:`read_facts` gathers one vault's history, its default branch's instrument records and its
work tree into :class:`~knotica.core.repair_plan.RepairFacts`; :func:`changes` says which paths
the flagged commits changed and which of them a person changed afterwards. Nothing here writes
or takes a lock. It is a module of its own so that ``unattended_repair``, which opens the one
transaction of the repair, spells no record's path: the loop state, the measurement records and
the golden set are named here, to be read at a ref.
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from knotica.core.autonomy import On, read_switches
from knotica.core.band import Band
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_heartbeat import read_runner_liveness
from knotica.core.loop_state import LoopState, empty_loop_state, loop_state_path
from knotica.core.records import NoiseMeasurement
from knotica.core.repair_plan import (
    ReferenceBand,
    ReferenceInstrument,
    RepairFacts,
    Standing,
    TopicRepair,
    WorkTree,
)
from knotica.core.topics import topic_directories
from knotica.core.transaction import LOG_PATH
from knotica.core.unattended_facts import (
    Attended,
    Reference,
    VaultHistoryFacts,
    author_of,
    flagged_by_topic,
    instrument_drift,
    tip_run,
)
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER, machine_record_kind
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import HistoryRow
from knotica.evals.golden import golden_manifest_path
from knotica.store import VaultStore

__all__ = [
    "Changes",
    "HistoryUnavailable",
    "blobs_at",
    "changes",
    "history_of",
    "is_never_restored",
    "read_facts",
    "read_vault_history",
]

#: What a git read turns into a refusal to plan: a record git or the system could not give.
_READ_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    GitError,
    UnicodeError,
    ValueError,
    subprocess.TimeoutExpired,
)

#: The records a revert never writes, each set only by its own act: the loop state by the band's
#: adoption and the baseline policy, the golden set and its review and the canary by their
#: freezes, the autonomy by the switch, the format record (which only rises) by the first write
#: of a newer build. Restoring one would make the revert a second writer of it.
_NEVER_RESTORED = frozenset(
    {"loop-state", "golden-set", "golden-review", "canary", "autonomy", "format"}
)


# --- the facts ------------------------------------------------------------------------------------


def read_facts(store: VaultStore, root: Path) -> RepairFacts:
    """Everything the plan reads, from the default branch and the work tree; nothing is written.

    The instrument is read from the branch's blobs (the tip and the tip run's base), not from the
    work tree, so a checked-out work branch cannot change what the plan sees.

    Raises:
        KnoticaError: ``GIT_ERROR`` when the vault's history or records cannot be read,
            ``RECORD_UNREADABLE`` when a topic's loop state cannot be.
    """
    vcs = VaultVcs(root)
    names = topic_directories(store)
    try:
        default = vcs.default_branch()
        head = vcs.ref_sha(default)
        rows = vcs.history_rows(default)
        history = read_vault_history(vcs, names, rows=rows)
        if isinstance(history, HistoryUnavailable):
            raise _unreadable(history.reason)
        run = tip_run(history)
        switches = read_switches(vcs, default, names)
        at_head = _standings(vcs, default, history, names)
        at_base = _standings(vcs, run.base, history, names) if run else {}
        work_tree = _work_tree(vcs)
    except _READ_FAILURES as failure:
        raise _unreadable(f"{type(failure).__name__}: {failure}") from failure
    kept = _kept_by_topic(rows, history, names)
    topics = {
        name: TopicRepair(
            switched_on=isinstance(switches[name], On),
            runner_alive=bool(read_runner_liveness(root, name)["alive"]),
            at_head=at_head[name],
            at_base=at_base.get(name),
            reference=_reference(history, name),
            kept_paths=kept.get(name, ()),
        )
        for name in names
    }
    return RepairFacts(head, history, work_tree, topics)


def history_of(vcs: VaultVcs, branch: str) -> list[HistoryRow]:
    """Every commit of ``branch``, newest first; a read that fails is a ``GIT_ERROR``."""
    try:
        return vcs.history_rows(branch)
    except _READ_FAILURES as failure:
        raise _unreadable(f"{type(failure).__name__}: {failure}") from failure


def blobs_at(vcs: VaultVcs, at: Mapping[str, str | None]) -> dict[str, str | None]:
    """Each path's text at the commit it maps to; none where it did not exist there or no commit was."""
    wanted = [(ref, path) for path, ref in at.items() if ref is not None]
    try:
        found = iter(vcs.read_blobs_at(wanted))
    except _READ_FAILURES as failure:
        raise _unreadable(f"{type(failure).__name__}: {failure}") from failure
    return {path: None if ref is None else next(found) for path, ref in at.items()}


def _unreadable(reason: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"Preparing the repair failed because the vault's history could not be read ({reason});"
        " nothing was written.",
    )


def _work_tree(vcs: VaultVcs) -> WorkTree:
    if vcs.is_merge_in_progress():
        return WorkTree.MERGING
    if any(entry["tracked"] for entry in vcs.list_dirty_entries()):
        return WorkTree.DIRTY_TRACKED
    return WorkTree.CLEAN


# --- what the flagged commits changed ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Changes:
    """What the flagged commits changed: the paths to put back, and the ones a person kept.

    ``restored`` maps each path to put back to the commit whose text it returns to: the parent
    of the oldest flagged commit that changed it (none: that commit had no parent, so the path
    did not exist). ``kept`` maps each path a person's change would be lost by that to the same
    flagged commit; those paths are not put back.
    """

    restored: Mapping[str, str | None]
    kept: Mapping[str, str]


def changes(rows: Sequence[HistoryRow], sources: Collection[str]) -> Changes:
    """The paths ``sources`` changed (the records no revert writes apart), and which a person kept.

    A path goes back to its text at the parent of the oldest source that changed it. It is kept
    instead when an attended commit that is not itself a source changed it and is not in that
    parent's history: a later commit, or one a merge brought in, which putting the path back
    would undo. ``rows`` are every commit of the branch, newest first.
    """
    parents = {row.sha: row.parents for row in rows}
    oldest: dict[str, HistoryRow] = {}
    persons: dict[str, list[str]] = {}
    for row in rows:
        if row.sha in sources:
            oldest |= dict.fromkeys(_paths_of(row), row)
        elif isinstance(author_of(row.trailers), Attended):
            for path in _paths_of(row):
                persons.setdefault(path, []).append(row.sha)

    @functools.cache
    def before(source: str) -> frozenset[str]:
        return _history_of(parents, parents[source][:1])

    restored: dict[str, str | None] = {}
    kept: dict[str, str] = {}
    for path, source in sorted(oldest.items()):
        if any(sha not in before(source.sha) for sha in persons.get(path, ())):
            kept[path] = source.sha
        else:
            restored[path] = source.parents[0] if source.parents else None
    return Changes(restored, kept)


def _history_of(parents: Mapping[str, tuple[str, ...]], starts: Sequence[str]) -> frozenset[str]:
    """The commits reachable from ``starts``, themselves included."""
    seen: set[str] = set()
    pending = list(starts)
    while pending:
        sha = pending.pop()
        if sha not in seen:
            seen.add(sha)
            pending.extend(parents.get(sha, ()))
    return frozenset(seen)


def _paths_of(row: HistoryRow) -> list[str]:
    return [path for path in map(os.fsdecode, row.paths) if not is_never_restored(path)]


def is_never_restored(path: str) -> bool:
    """Whether ``path`` is the log or a record only a person's own act sets."""
    if path == LOG_PATH:
        return True
    try:
        return machine_record_kind(path) in _NEVER_RESTORED
    except ValueError:
        return False


def _kept_by_topic(
    rows: Sequence[HistoryRow], history: VaultHistoryFacts, names: Collection[str]
) -> dict[str, tuple[str, ...]]:
    """Each topic's paths a person changed after a flagged commit; a path under no topic goes to
    the first topic of the flagged commit that changed it."""
    flagged = {commit.sha for commits in flagged_by_topic(history).values() for commit in commits}
    if not flagged:
        return {}
    topics_of = {commit.sha: commit.topics for commit in history.unpushed}
    kept: dict[str, list[str]] = {}
    for path, source in changes(rows, flagged).kept.items():
        topic = path.partition("/")[0]
        kept.setdefault(topic if topic in names else min(topics_of[source]), []).append(path)
    return {topic: tuple(paths) for topic, paths in kept.items()}


# --- the instrument, at a ref and in the reference -------------------------------------------------


def _reference(history: VaultHistoryFacts, topic: str) -> ReferenceInstrument | None:
    """What the topic's reference loop state holds of the instrument; none without a reference."""
    reading = history.topic(topic).reference
    if not isinstance(reading, Reference):
        return None
    state = reading.state or empty_loop_state(topic)
    band = state.band
    return ReferenceInstrument(
        None
        if band is None
        else ReferenceBand(
            band.measurement_ids, band.multiples.better, band.multiples.worse, band.multiples.alarm
        ),
        state.baseline_runs,
        state.baseline_policy,
    )


def _reference_band(history: VaultHistoryFacts, topic: str) -> Band | None:
    reading = history.topic(topic).reference
    return reading.state.band if isinstance(reading, Reference) and reading.state else None


def _standings(
    vcs: VaultVcs, ref: str, history: VaultHistoryFacts, topics: Sequence[str]
) -> dict[str, Standing]:
    """Each topic's instrument at ``ref``, from one batched read of the blobs it needs."""
    bands = {topic: _reference_band(history, topic) for topic in topics}
    wanted = {topic: _paths_read(topic, bands[topic]) for topic in topics}
    answers = iter(vcs.read_blobs_at([(ref, path) for paths in wanted.values() for path in paths]))
    return {
        topic: _standing(history, topic, bands[topic], [next(answers) for _ in wanted[topic]])
        for topic in topics
    }


def _paths_read(topic: str, band: Band | None) -> list[str]:
    """The loop state, and for a topic whose reference holds a band the golden set's manifest
    and each measurement record the band names."""
    paths = [loop_state_path(topic)]
    if band is not None:
        paths += [golden_manifest_path(topic)]
        paths += [f"{topic}/{NOISE_RECORDS_FOLDER}/{each}.json" for each in band.measurement_ids]
    return paths


def _standing(
    history: VaultHistoryFacts, topic: str, band: Band | None, texts: Sequence[str | None]
) -> Standing:
    drift = instrument_drift(history, topic, _loop_state(topic, texts[0]))
    if band is None:
        return Standing(drift)
    manifest, *records = texts[1:]
    return Standing(
        drift,
        records_present=all(
            _is_record(topic, each, text)
            for each, text in zip(band.measurement_ids, records, strict=True)
        ),
        golden_matches=_manifest_sha(manifest) == band.golden_manifest_sha,
    )


def _loop_state(topic: str, text: str | None) -> LoopState | None:
    if text is None:
        return None
    try:
        return LoopState.model_validate_json(text)
    except ValueError as invalid:
        path = loop_state_path(topic)
        raise KnoticaError(
            ErrorCode.RECORD_UNREADABLE,
            f"Preparing the repair failed because {path} cannot be read ({invalid}); nothing was"
            " written.",
            fix=f"Restore {path} from the vault's history, or remove it by hand, then preview again.",
        ) from invalid


def _is_record(topic: str, measurement_id: str, text: str | None) -> bool:
    """Whether ``text`` is the measurement ``measurement_id`` of ``topic``, as the band's adoption reads it."""
    if text is None:
        return False
    try:
        record = NoiseMeasurement.from_json(text)
    except ValueError:
        return False
    return (record.measurement_id, record.topic) == (measurement_id, topic)


def _manifest_sha(text: str | None) -> str | None:
    """The golden set's digest a manifest's text gives; none for an absent or malformed one."""
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    sha = data.get("sha256") if isinstance(data, dict) else None
    return sha if isinstance(sha, str) else None
