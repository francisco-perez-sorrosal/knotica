"""Read one vault's history into the detection facts, in a fixed number of git processes.

The facts (:class:`~knotica.core.unattended_facts.VaultHistoryFacts`) are built from reads whose
number does not depend on how many topics or commits the vault holds:

* the default branch's history, once (``history_rows``, shared when the caller already read it);
* the default branch's upstream, once, and the commits the upstream lacks, once;
* one batch of blobs: each topic's ``autonomy.json`` as it read in each unattended unpushed
  commit that touches the topic, and each topic's ``loop-state.json`` at its reference commit.

Everything else is read off the history's own paths and trailer blocks, so the canary folder
is only ever a path filter: no blob under it is requested. Nothing is written. A failure of
reading is an answer, :class:`HistoryUnavailable`, never an exception: a fact that could not be
read is absent, never defaulted to "nothing found" for a part that would fire.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from knotica.core.autonomy import AutonomyReading, autonomy_path, parse_autonomy
from knotica.core.loop_state import loop_state_path
from knotica.core.unattended_facts import (
    Author,
    InstrumentSet,
    Mark,
    NoReference,
    NoUpstream,
    ReferenceReading,
    TopicHistory,
    Touch,
    Unattended,
    UnpushedCommit,
    Unattributed,
    Upstream,
    UpstreamReading,
    VaultHistoryFacts,
    author_of,
    instrument_set_of,
    is_persons_act_on,
    is_persons_unattended_revert,
    parse_reference,
    reference_mark,
)
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import HistoryRow

__all__ = ["HistoryUnavailable", "read_vault_history"]

#: What a read turns into :class:`HistoryUnavailable`: a record the operating system or git could
#: not give, a text that does not decode, a git process past its timeout. The same set the
#: overview's guards use; named here because the overview imports this module.
_READ_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    GitError,
    UnicodeError,
    ValueError,
    subprocess.TimeoutExpired,
)

# `rev-parse --verify --quiet` answers 1 for a ref that does not resolve (no upstream
# configured); any other failure is git unable to answer.
_NOT_RESOLVED = 1


@dataclass(frozen=True, slots=True)
class HistoryUnavailable:
    """The vault's history could not be read; ``reason`` is for a log, never for a branch."""

    reason: str


@dataclass(frozen=True, slots=True)
class _Commit:
    """One history row read once: where it sits, who made it, and what it touched."""

    row: HistoryRow
    mark: Mark
    author: Author
    topics: frozenset[str]
    instruments: frozenset[tuple[str, InstrumentSet]]


def read_vault_history(
    vcs: VaultVcs, topic_names: Iterable[str], *, rows: Sequence[HistoryRow] | None = None
) -> VaultHistoryFacts | HistoryUnavailable:
    """The facts of ``vcs``'s default branch for ``topic_names``; ``rows`` is its history if read.

    A vault with no upstream has no unpushed commit but still answers for the instrument.
    """
    try:
        return _read(vcs, frozenset(topic_names), rows)
    except _READ_FAILURES as failure:
        return HistoryUnavailable(f"{type(failure).__name__}: {failure}")


def _read(
    vcs: VaultVcs, topics: frozenset[str], rows: Sequence[HistoryRow] | None
) -> VaultHistoryFacts:
    default = vcs.default_branch()
    history = rows if rows is not None else vcs.history_rows(default)
    commits = [_scan(row, position, topics) for position, row in enumerate(history)]
    upstream = _upstream_of(vcs, default)
    unpushed = _unpushed(commits, _unpushed_shas(vcs, default, upstream))
    touches, acts = _newest_touches(commits)
    oldest = _oldest_attributed(commits)
    reference_marks = {topic: reference_mark(oldest, acts.get(topic)) for topic in sorted(topics)}
    switches, references = _read_blobs(vcs, unpushed, reference_marks)
    return VaultHistoryFacts(
        upstream=upstream,
        unpushed=tuple(
            UnpushedCommit(
                commit.row.sha,
                commit.mark.position,
                commit.row.parents,
                commit.author,
                commit.topics,
                {topic: switches[commit.row.sha, topic] for topic in _switch_topics(commit)},
            )
            for commit in unpushed
        ),
        oldest_attributed=oldest,
        latest_unattended_revert=_latest_revert(commits),
        topics={
            topic: TopicHistory(
                golden=touches.get((topic, "golden_set")),
                canary=touches.get((topic, "canary")),
                loop_state_act=acts.get(topic),
                reference=references[topic],
            )
            for topic in reference_marks
        },
    )


# --- one row ---------------------------------------------------------------------------------


def _scan(row: HistoryRow, position: int, topics: Collection[str]) -> _Commit:
    touched: set[str] = set()
    instruments: set[tuple[str, InstrumentSet]] = set()
    for raw in row.paths:
        path = os.fsdecode(raw)
        topic, separator, _ = path.partition("/")
        if not separator or topic not in topics:
            continue
        touched.add(topic)
        which = instrument_set_of(path)
        if which is not None:
            instruments.add((topic, which))
    return _Commit(
        row,
        Mark(row.sha, position),
        author_of(row.trailers),
        frozenset(touched),
        frozenset(instruments),
    )


# --- marks over the whole history ------------------------------------------------------------


def _oldest_attributed(commits: Sequence[_Commit]) -> Mark | None:
    return next(
        (
            commit.mark
            for commit in reversed(commits)
            if not isinstance(commit.author, Unattributed)
        ),
        None,
    )


def _latest_revert(commits: Sequence[_Commit]) -> Mark | None:
    return next(
        (commit.mark for commit in commits if is_persons_unattended_revert(commit.author)), None
    )


def _newest_touches(
    commits: Sequence[_Commit],
) -> tuple[dict[tuple[str, InstrumentSet], Touch], dict[str, Mark]]:
    """Each topic's newest touch of each instrument set, and its newest person's act on the loop state."""
    touches: dict[tuple[str, InstrumentSet], Touch] = {}
    acts: dict[str, Mark] = {}
    for commit in commits:
        for key in commit.instruments:
            touches.setdefault(key, Touch(commit.mark, commit.author))
            topic, which = key
            if which == "loop_state" and is_persons_act_on(commit.author, which):
                acts.setdefault(topic, commit.mark)
    return touches, acts


# --- the unpushed commits --------------------------------------------------------------------


def _upstream_of(vcs: VaultVcs, default: str) -> UpstreamReading:
    # The mixin's `_run` is the one place git is spawned; no public query answers "upstream of
    # the default branch, or none" without raising on none.
    answer = vcs._run(  # noqa: SLF001
        ["rev-parse", "--verify", "--quiet", f"{default}@{{upstream}}"],
        check=False,
        optional_locks=False,
    )
    if answer.returncode == 0 and answer.stdout.strip():
        return Upstream(answer.stdout.strip())
    if answer.returncode == _NOT_RESOLVED:
        return NoUpstream()
    raise GitError(f"git could not resolve {default}'s upstream: {answer.stderr.strip()}")


def _unpushed_shas(vcs: VaultVcs, default: str, upstream: UpstreamReading) -> frozenset[str]:
    if isinstance(upstream, NoUpstream):
        return frozenset()
    result = vcs._run(  # noqa: SLF001
        ["rev-list", default, f"^{upstream.sha}", "--"], optional_locks=False
    )
    return frozenset(result.stdout.split())


def _unpushed(commits: Sequence[_Commit], shas: frozenset[str]) -> list[_Commit]:
    """The commits among ``commits`` the upstream lacks, newest first.

    ``commits`` and ``shas`` were read at different moments: a commit made between the two is in
    ``shas`` and not in ``commits``, and a history that does not hold it cannot judge it.
    """
    unpushed = [commit for commit in commits if commit.row.sha in shas]
    if len(unpushed) != len(shas):
        raise ValueError("a commit the upstream lacks is missing from the history read")
    return unpushed


# --- the blobs -------------------------------------------------------------------------------


def _switch_topics(commit: _Commit) -> list[str]:
    """The topics whose switch a commit holds: each one a loop commit touches, no other's."""
    return sorted(commit.topics) if isinstance(commit.author, Unattended) else []


def _read_blobs(
    vcs: VaultVcs, unpushed: Sequence[_Commit], reference_marks: Mapping[str, Mark | None]
) -> tuple[dict[tuple[str, str], AutonomyReading], dict[str, ReferenceReading]]:
    """One batch: each loop commit's switch per topic it touches, each topic's reference state."""
    switch_requests = {
        (commit.row.sha, topic): (commit.row.sha, autonomy_path(topic))
        for commit in unpushed
        for topic in _switch_topics(commit)
    }
    reference_requests = {
        topic: (mark.sha, loop_state_path(topic))
        for topic, mark in reference_marks.items()
        if mark is not None
    }
    texts = vcs.read_blobs_at([*switch_requests.values(), *reference_requests.values()])
    switch_texts, reference_texts = texts[: len(switch_requests)], texts[len(switch_requests) :]
    switches = {
        key: parse_autonomy(text) for key, text in zip(switch_requests, switch_texts, strict=True)
    }
    references: dict[str, ReferenceReading] = dict.fromkeys(reference_marks, NoReference())
    for topic, text in zip(reference_requests, reference_texts, strict=True):
        references[topic] = parse_reference(text)
    return switches, references
