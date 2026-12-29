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
import hashlib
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
from knotica.core.scrub import scrub
from knotica.core.topics import topic_directories
from knotica.core.transaction import LOG_PATH
from knotica.core.unattended_facts import (
    Attended,
    Reference,
    TipRun,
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
    "Restoration",
    "changes",
    "history_of",
    "is_never_restored",
    "read_facts",
    "read_vault_history",
    "restoration",
]

#: What a git read turns into a refusal to plan: a record git or the system could not give.
_READ_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    GitError,
    UnicodeError,
    ValueError,
    subprocess.TimeoutExpired,
)

#: The length of an object name in a repository that names its objects by SHA-256.
_SHA256_HEX_LENGTH = 64

#: The records a revert never writes, each set only by its own act: the loop state by the band's
#: adoption and the baseline policy, the golden set and its review and the canary by their
#: freezes, the autonomy and the floors' switch each by a person's own act, the format record
#: (which only rises) by the first write of a newer build, a verdict on a candidate by the gate.
#: Restoring one would make the revert a second writer of it.
_NEVER_RESTORED = frozenset(
    {
        "loop-state",
        "golden-set",
        "golden-review",
        "canary",
        "autonomy",
        "format",
        "verdict",
        "floors-switch",
    }
)


# --- the facts ------------------------------------------------------------------------------------


def read_facts(store: VaultStore, root: Path) -> RepairFacts:
    """Everything the plan reads, from the default branch and the work tree; nothing is written.

    The instrument is read from the branch's blobs (the tip and the tip run's base), not from the
    work tree, so a checked-out work branch cannot change what the plan sees. The work tree must
    be on the default branch, because both acts of the repair land on whatever is checked out.

    Raises:
        KnoticaError: ``GIT_ERROR`` when the vault's history or records cannot be read,
            ``RECORD_UNREADABLE`` when a topic's loop state cannot be.
    """
    vcs = VaultVcs(root)
    names = topic_directories(store)
    try:
        default = vcs.default_ref()
        head = vcs.ref_sha(default)
        rows = vcs.history_rows(default)
        history = read_vault_history(vcs, names, rows=rows)
        if isinstance(history, HistoryUnavailable):
            raise _unreadable(history.reason)
        run = tip_run(history)
        switches = read_switches(vcs, default, names)
        at_head = _standings(vcs, default, history, names)
        at_base = _standings(vcs, run.base, history, names) if run else {}
        work_tree = _work_tree(vcs, _paths_written(rows, history, run))
        kept, unrestorable = _kept_by_topic(vcs, rows, history, names)
    except _READ_FAILURES as failure:
        raise _unreadable(f"{type(failure).__name__}: {failure}") from failure
    topics = {
        name: TopicRepair(
            switched_on=isinstance(switches[name], On),
            runner_alive=bool(read_runner_liveness(root, name)["alive"]),
            at_head=at_head[name],
            at_base=at_base.get(name),
            reference=_reference(history, name),
            kept_paths=kept.get(name, ()),
            unrestorable_paths=unrestorable.get(name, ()),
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


def _unreadable(reason: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"Preparing the repair failed because the vault's history could not be read ({reason});"
        " nothing was written.",
    )


def _work_tree(vcs: VaultVcs, written: Collection[str]) -> WorkTree:
    """Whether the repair can act on the work tree, which it changes where it stands.

    A work tree off the default branch (another branch, a detached head) would take the revert's
    commit and lose its own files to the undo, and the move refuses it. A tracked change would be
    overwritten, and an untracked file at a path the repair writes would be overwritten or stop
    the move. Each is answered as its own state, so the plan names it in its own words.
    """
    if vcs.is_merge_in_progress():
        return WorkTree.MERGING
    if vcs.current_branch() != vcs.default_branch():
        return WorkTree.OFF_DEFAULT_BRANCH
    entries = vcs.list_dirty_entries()
    if any(entry["tracked"] for entry in entries):
        return WorkTree.DIRTY_TRACKED
    if any(_is_in_the_way(str(entry["path"]), written) for entry in entries):
        return WorkTree.UNTRACKED_IN_THE_WAY
    return WorkTree.CLEAN


def _is_in_the_way(untracked: str, written: Collection[str]) -> bool:
    """Whether an untracked file, or a folder of them, sits at a path the repair writes."""
    entry = untracked.rstrip("/")
    return any(path == entry or path.startswith(entry + "/") for path in written)


def _paths_written(
    rows: Sequence[HistoryRow], history: VaultHistoryFacts, run: TipRun | None
) -> frozenset[str]:
    """The paths the flagged commits and the tip run changed: those an undo brings back and a revert writes."""
    flagged = _flagged_shas(history)
    if not flagged:
        return frozenset()
    shas = flagged | {commit.sha for commit in run.commits} if run else flagged
    return frozenset(os.fsdecode(path) for row in rows if row.sha in shas for path in row.paths)


def _flagged_shas(history: VaultHistoryFacts) -> frozenset[str]:
    return frozenset(
        commit.sha for commits in flagged_by_topic(history).values() for commit in commits
    )


# --- what the flagged commits changed ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Changes:
    """What the flagged commits changed: the paths to put back, and the ones a person kept.

    ``restored`` maps each path to put back to the commit whose text it returns to: the parent
    of the oldest flagged commit that changed it (none: that commit had no parent, so the path
    did not exist). ``kept`` maps each path that putting back would lose a person's or another
    machine's change to, to that same flagged commit; those paths are not put back. ``source_of``
    gives, for every path of either, the oldest flagged commit that changed it.
    """

    restored: Mapping[str, str | None]
    kept: Mapping[str, str]
    source_of: Mapping[str, str]


def changes(
    rows: Sequence[HistoryRow], sources: Collection[str], unpushed: Collection[str]
) -> Changes:
    """The paths ``sources`` changed (the records no revert writes apart), and which are kept.

    A path goes back to its text at the parent of the oldest source that changed it. It is kept
    instead when a commit that is not itself a source and that a person or another machine made
    (an attended commit, or any commit outside ``unpushed``) changed it and is not in that
    parent's history: a later commit, or one a merge brought in, which putting the path back
    would undo. ``rows`` are every commit of the branch, newest first; ``unpushed`` the shas of
    those the upstream does not have.
    """
    parents = {row.sha: row.parents for row in rows}
    oldest: dict[str, HistoryRow] = {}
    others: dict[str, list[str]] = {}
    for row in rows:
        if row.sha in sources:
            oldest |= dict.fromkeys(_paths_of(row), row)
        elif row.sha not in unpushed or isinstance(author_of(row.trailers), Attended):
            for path in _paths_of(row):
                others.setdefault(path, []).append(row.sha)

    @functools.cache
    def before(source: str) -> frozenset[str]:
        return _history_of(parents, parents[source][:1])

    restored: dict[str, str | None] = {}
    kept: dict[str, str] = {}
    for path, source in sorted(oldest.items()):
        if any(sha not in before(source.sha) for sha in others.get(path, ())):
            kept[path] = source.sha
        else:
            restored[path] = source.parents[0] if source.parents else None
    return Changes(restored, kept, {path: source.sha for path, source in oldest.items()})


@dataclass(frozen=True, slots=True)
class Restoration:
    """What a revert writes: each path's text where a text write reproduces it exactly, and the rest left.

    ``texts`` maps a path to its text at the commit it goes back to (none: it did not exist
    there, so it is removed). ``kept`` maps each path left as it stands for a later change (see
    :class:`Changes`), and ``unrestorable`` each path left because its text cannot be written back
    byte for byte, each to the flagged commit that changed it.
    """

    texts: Mapping[str, str | None]
    kept: Mapping[str, str]
    unrestorable: Mapping[str, str]


def restoration(
    vcs: VaultVcs, rows: Sequence[HistoryRow], sources: Collection[str], unpushed: Collection[str]
) -> Restoration:
    """The revert of ``sources``: :func:`changes`, with each restored path's text read and checked.

    A text is written back only when the vault stores it back as it is: a file that is not UTF-8
    text, one whose line endings the read folds, and one the secret scrub would alter are left,
    so a restored path is never anything but its content at the parent.
    """
    found = changes(rows, sources, unpushed)
    texts: dict[str, str | None] = {}
    unrestorable: dict[str, str] = {}
    try:
        for path, ref in found.restored.items():
            try:
                texts[path] = _exact_text(vcs, ref, path)
            except ValueError:
                unrestorable[path] = found.source_of[path]
    except _READ_FAILURES as failure:
        raise _unreadable(f"{type(failure).__name__}: {failure}") from failure
    return Restoration(texts, found.kept, unrestorable)


def _exact_text(vcs: VaultVcs, ref: str | None, path: str) -> str | None:
    """The text of ``path`` at ``ref``, none where it did not exist there.

    Raises:
        ValueError: when writing the text back would not reproduce the blob byte for byte.
    """
    if ref is None:
        return None
    (text,) = vcs.read_blobs_at([(ref, path)])
    if text is None:
        return None
    try:
        blob = vcs.ref_sha(f"{ref}:{path}")
    except GitError as unnamed:
        raise ValueError(f"{path} cannot be named at {ref}") from unnamed
    if _blob_id(text, len(blob)) != blob or scrub(text)[0] != text:
        raise ValueError(f"{path} is not stored as the text it reads as")
    return text


def _blob_id(text: str, id_length: int) -> str:
    """The object name git gives a blob holding ``text`` (SHA-256 for a long name, else SHA-1)."""
    data = text.encode("utf-8")
    algorithm = "sha256" if id_length == _SHA256_HEX_LENGTH else "sha1"
    return hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest()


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
    """Whether ``path`` is the log or a record that only its own act sets."""
    if path == LOG_PATH:
        return True
    try:
        return machine_record_kind(path) in _NEVER_RESTORED
    except ValueError:
        return False


def _kept_by_topic(
    vcs: VaultVcs, rows: Sequence[HistoryRow], history: VaultHistoryFacts, names: Collection[str]
) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """Each topic's paths a revert leaves as they stand for a later change, and those it cannot
    put back as text; a path under no topic goes to the first topic of the flagged commit that
    changed it."""
    flagged = _flagged_shas(history)
    if not flagged:
        return {}, {}
    topics_of = {commit.sha: commit.topics for commit in history.unpushed}
    left = restoration(vcs, rows, flagged, frozenset(topics_of))
    return (
        _by_topic(left.kept, topics_of, names),
        _by_topic(left.unrestorable, topics_of, names),
    )


def _by_topic(
    sources: Mapping[str, str], topics_of: Mapping[str, Collection[str]], names: Collection[str]
) -> dict[str, tuple[str, ...]]:
    """``sources`` (path to the flagged commit that changed it) grouped by the topic each path is under."""
    grouped: dict[str, list[str]] = {}
    for path, source in sorted(sources.items()):
        topic = path.partition("/")[0]
        grouped.setdefault(topic if topic in names else min(topics_of[source]), []).append(path)
    return {topic: tuple(paths) for topic, paths in grouped.items()}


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
