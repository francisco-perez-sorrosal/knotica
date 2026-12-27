"""Which goals are pre-canary, from the topic's source history and the commit the owner names.

A goal is pre-canary when every key it must cite was first stored by the cut commit or by one
of its ancestors on the default branch's history. The rows are a pure reading of that history:
nothing is billed, written or named outside ``sources/<topic>/``.

A key counts under its exact stored name. A source renamed after the cut is first stored,
under its new name, by the rename, so a goal citing the new name counts after the cut.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from knotica.core.goals.source_names import SOURCE_SUFFIX, sources_folder
from knotica.core.vcs import VaultVcs

_COMMIT_ID = re.compile(r"[0-9a-f]{4,64}")


class NotOnHistory(ValueError):
    """The named cut is not a commit id on the default branch's history."""


@dataclass(frozen=True)
class KeyOrigin:
    """The commit that first stored a key's source on the default branch's history."""

    commit: str
    date: str


@dataclass(frozen=True)
class PreCanaryRows:
    """``cut`` is the full commit id; a key never stored has no origin."""

    cut: str
    origins: Mapping[str, KeyOrigin | None]
    pre_canary: Mapping[str, bool]


def pre_canary_rows(
    vcs: VaultVcs, topic: str, cut_commit: str, goals: Mapping[str, Sequence[str]]
) -> PreCanaryRows:
    """Each key's first commit and each goal's membership; ``goals`` maps a goal id to its keys.

    ``cut_commit`` is a hex commit id, whole or abbreviated, and must lie on the default
    branch's history (``NotOnHistory`` otherwise): the population is only as right as the
    commit the owner names, so a name that is not a commit there is refused, never guessed at.
    """
    tip = vcs.default_ref()
    cut = _resolve_cut(vcs, cut_commit, tip)
    folder = sources_folder(topic)
    stored = {
        record.path: KeyOrigin(record.commit, record.date)
        for record in vcs.records_added(tip, folder)
    }
    keys = dict.fromkeys(key for must_cite in goals.values() for key in must_cite)
    origins = {key: stored.get(f"{folder}/{key}{SOURCE_SUFFIX}") for key in keys}
    by_cut = {
        commit: _at_or_before(vcs, commit, cut)
        for commit in {origin.commit for origin in origins.values() if origin}
    }
    membership = {
        goal_id: bool(must_cite)
        and all((origin := origins[key]) is not None and by_cut[origin.commit] for key in must_cite)
        for goal_id, must_cite in goals.items()
    }
    return PreCanaryRows(cut, origins, membership)


def _resolve_cut(vcs: VaultVcs, cut_commit: str, tip: str) -> str:
    """The full id of ``cut_commit`` when it is the default branch's commit or an ancestor of it.

    The merge base of an ancestor with the tip is the ancestor itself, so one call both
    resolves the id and proves the ancestry. Only hex is passed to git, so the name can never
    be read as an option or a range.
    """
    if _COMMIT_ID.fullmatch(cut_commit):
        bases = vcs.merge_bases(cut_commit, tip)
        if len(bases) == 1 and bases[0].startswith(cut_commit):
            return bases[0]
    raise NotOnHistory(
        f"{cut_commit!r} is not a commit id on the history of the default branch"
        f" ({vcs.default_branch()})"
    )


def _at_or_before(vcs: VaultVcs, commit: str, cut: str) -> bool:
    return vcs.merge_bases(commit, cut) == [commit]
