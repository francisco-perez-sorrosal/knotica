"""When a vault and each of its topics were last touched, told apart by the kind of author.

A commit's trailer block names who acted, and the four principal kinds do not mean the same
thing: a person's or an agent's commit is activity, a gate's or the loop's is the system
keeping itself in order. So the newest commit time is kept per kind, and a commit whose trailer
block is not complete (history written before commits carried one) is a kind of its own,
``unattributed``, never read as anyone.

One history read of the default branch gives every commit with the top-level names it touched
(``VaultVcs.activity_rows``); ``fold_activity`` is the pure walk over those rows, and
``read_last_activity`` pairs the read with it. A history that cannot be read gives
``ActivityUnavailable`` and never an exception, so an overview can always render the rest of a
vault's entry. A topic counts only the commits that touch its folder, matched on the bytes git
stored so a name that is not UTF-8 cannot fail the read.

The module imports only the standard library and knotica's own history and trailer readers.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Literal, get_args

from knotica.core.operation_classes import read_trailer_block
from knotica.core.principal import PrincipalKind
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_history import ActivityRow

__all__ = [
    "AUTHOR_KINDS",
    "ActivityRead",
    "ActivityUnavailable",
    "AuthorKind",
    "Times",
    "fold_activity",
    "read_last_activity",
]

#: The four principal kinds, and the kind of a commit with no complete trailer block.
AuthorKind = Literal["human", "agent", "gate", "policy", "unattributed"]
_UNATTRIBUTED: AuthorKind = "unattributed"
#: Derived from ``PrincipalKind`` so a kind added there reaches here; a test holds the
#: literal above equal to it.
AUTHOR_KINDS: tuple[AuthorKind, ...] = (*get_args(PrincipalKind), _UNATTRIBUTED)

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Times:
    """The newest commit time of each kind of author; ``None`` for a kind with no commit.

    Total over ``AuthorKind``: ``of`` fills every absent kind, and a mapping that misses one is
    refused at construction, so a reader never meets a kind that is neither a time nor ``None``.
    """

    by_kind: Mapping[AuthorKind, datetime | None]

    def __post_init__(self) -> None:
        if set(self.by_kind) != set(AUTHOR_KINDS):
            raise ValueError(f"times must cover exactly {AUTHOR_KINDS}, got {tuple(self.by_kind)}")
        frozen = {kind: self.by_kind[kind] for kind in AUTHOR_KINDS}
        object.__setattr__(self, "by_kind", MappingProxyType(frozen))

    @classmethod
    def of(cls, newest: Mapping[AuthorKind, datetime]) -> Times:
        """Build from the kinds that have a commit; the rest read ``None``."""
        return cls({kind: newest.get(kind) for kind in AUTHOR_KINDS})

    def rendered(self) -> dict[AuthorKind, str | None]:
        """Each kind's time as ``YYYY-MM-DDTHH:MM:SSZ`` in UTC, or ``None``, in kind order."""
        return {
            kind: None if moment is None else moment.strftime(_TIME_FORMAT)
            for kind, moment in self.by_kind.items()
        }


@dataclass(frozen=True)
class ActivityRead:
    """The vault's times, and each asked-for topic's, which a topic with no commit still holds."""

    vault: Times
    topics: Mapping[str, Times]


@dataclass(frozen=True)
class ActivityUnavailable:
    """The history could not be read, so neither the vault nor any topic has a time."""


def read_last_activity(
    vcs: VaultVcs, topic_names: Sequence[str]
) -> ActivityRead | ActivityUnavailable:
    """Read the default branch's history once and fold it; unreadable history is unavailable."""
    try:
        rows = vcs.activity_rows(vcs.default_branch())
    except (GitError, OSError, ValueError, subprocess.TimeoutExpired):
        return ActivityUnavailable()
    return fold_activity(rows, topic_names)


def fold_activity(rows: Sequence[ActivityRow], topic_names: Sequence[str]) -> ActivityRead:
    """Keep each kind's greatest commit time over all rows and over each topic's rows.

    "Newest" is the greatest committer date, whatever order the rows come in. A topic is
    matched on ``os.fsencode(name)`` against the first path segment a commit touched.
    """
    by_segment = {os.fsencode(name): name for name in topic_names}
    vault: dict[AuthorKind, int] = {}
    topics: dict[str, dict[AuthorKind, int]] = {name: {} for name in topic_names}
    for row in rows:
        kind = _kind_of(row.trailers)
        _keep_newest(vault, kind, row.committed_at)
        for segment in row.touched:
            name = by_segment.get(segment)
            if name is not None:
                _keep_newest(topics[name], kind, row.committed_at)
    return ActivityRead(
        vault=_times(vault),
        topics=MappingProxyType({name: _times(newest) for name, newest in topics.items()}),
    )


def _kind_of(trailers: str) -> AuthorKind:
    recorded = read_trailer_block(trailers)
    return _UNATTRIBUTED if recorded is None else recorded.principal.kind


def _keep_newest(newest: dict[AuthorKind, int], kind: AuthorKind, seconds: int) -> None:
    if seconds > newest.get(kind, seconds - 1):
        newest[kind] = seconds


def _times(newest: Mapping[AuthorKind, int]) -> Times:
    return Times.of({kind: datetime.fromtimestamp(s, tz=UTC) for kind, s in newest.items()})
