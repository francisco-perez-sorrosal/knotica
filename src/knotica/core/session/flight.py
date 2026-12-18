"""A topic's work in flight: its open claims, published work, and refused work kept for rework."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from knotica.core.branch_namespaces import (
    CANDIDATE_BRANCH_PREFIX,
    WORK_CLAIM_PREFIX,
    WORK_FAILED_PREFIX,
    WORK_LEAF_PREFIX,
    WORK_REFUSED_PREFIX,
    rework_item_from_leaf,
    work_item_from_leaf,
)
from knotica.core.errors import KnoticaError
from knotica.core.session.work_item import ClaimHolder, holder_of, parse_work_item
from knotica.core.vcs import GitError, VaultVcs

__all__ = [
    "LISTED_PER_KIND",
    "Flight",
    "Listed",
    "OpenClaim",
    "PublishedWork",
    "RefusedWork",
    "ReworkReason",
    "read_flight",
]

#: The most items of one kind a read lists; the kind's total still counts them all.
LISTED_PER_KIND = 20

#: Why work was kept for rework: the gate refused it, or its evaluation failed.
ReworkReason = Literal["refused", "evaluation_failed"]

#: The order of a kind: newest commit time, then work item, then branch (which is unique).
type _Order = tuple[datetime, str, str]

#: The roots that keep work for rework, each with the reason it names.
_REWORK_ROOTS: tuple[tuple[str, ReworkReason], ...] = (
    (WORK_REFUSED_PREFIX, "refused"),
    (WORK_FAILED_PREFIX, "evaluation_failed"),
)

#: A claim holding no commit has no newest time and sorts before every claim that has one.
_BEFORE_EVERY_COMMIT = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True)
class OpenClaim:
    """A claim on a work item: its branch, how many commits it holds and who holds it."""

    item: str
    branch: str
    commits: int
    holder: ClaimHolder

    def __post_init__(self) -> None:
        if (self.commits == 0) != (self.holder.newest_at is None):
            raise ValueError(
                f"a claim holds commits exactly when it has a newest commit time; got "
                f"{self.commits} commits and newest_at {self.holder.newest_at!r}"
            )

    @property
    def newest_at(self) -> datetime | None:
        return self.holder.newest_at


@dataclass(frozen=True)
class PublishedWork:
    """Work published to the gate and not yet judged."""

    item: str
    branch: str
    newest_at: datetime


@dataclass(frozen=True)
class RefusedWork:
    """Work the gate kept for rework, with the root it was kept under."""

    item: str
    branch: str
    newest_at: datetime
    reason: ReworkReason


@dataclass(frozen=True)
class Listed[Item]:
    """The first items of one kind, and how many of the kind there are in all."""

    items: tuple[Item, ...]
    total: int

    @property
    def has_more(self) -> bool:
        return self.total > len(self.items)


@dataclass(frozen=True)
class Flight:
    """Everything of a topic that is in flight, read from refs at one moment.

    ``refused`` holds every branch under the refused and the failed roots: whether the work
    still awaits rework is a judgment over these and the other two kinds.
    """

    open_claims: Listed[OpenClaim]
    awaiting_gate: Listed[PublishedWork]
    refused: Listed[RefusedWork]


def read_flight(vcs: VaultVcs, topic: str) -> Flight:
    """The topic's open claims, published work and kept work, each kind in its order.

    A branch whose name does not read as a work item is skipped. Read-only.

    Raises:
        GitError: a listed branch cannot be read.
    """
    return Flight(
        open_claims=_listed(_open_claims(vcs, topic), key=_claim_order),
        awaiting_gate=_listed(_published_work(vcs, topic), key=_oldest_first),
        refused=_listed(_refused_work(vcs, topic), key=_oldest_first),
    )


def _listed[Item](items: Iterable[Item], *, key: Callable[[Item], _Order]) -> Listed[Item]:
    ordered = sorted(items, key=key)
    return Listed(tuple(ordered[:LISTED_PER_KIND]), len(ordered))


def _claim_order(claim: OpenClaim) -> _Order:
    return (claim.newest_at or _BEFORE_EVERY_COMMIT, claim.item, claim.branch)


def _oldest_first(work: PublishedWork | RefusedWork) -> _Order:
    return (work.newest_at, work.item, work.branch)


def _open_claims(vcs: VaultVcs, topic: str) -> list[OpenClaim]:
    prefix = f"{WORK_CLAIM_PREFIX}{topic}/"
    claims: list[OpenClaim] = []
    for branch, _tip in vcs.list_branch_tips(prefix):
        item = _item_named(branch.removeprefix(prefix))
        if item is None:
            continue
        work = vcs.branch_work(branch)
        holder = holder_of(work.first_principal, work.newest_at)
        claims.append(OpenClaim(item, branch, work.commits, holder))
    return claims


def _published_work(vcs: VaultVcs, topic: str) -> list[PublishedWork]:
    prefix = f"{CANDIDATE_BRANCH_PREFIX}{topic}/"
    published: list[PublishedWork] = []
    for branch, _tip in vcs.list_branch_tips(f"{prefix}{WORK_LEAF_PREFIX}"):
        item = _item_of_leaf(work_item_from_leaf, branch.removeprefix(prefix))
        if item is not None:
            published.append(PublishedWork(item, branch, _newest_at(vcs, branch)))
    return published


def _refused_work(vcs: VaultVcs, topic: str) -> list[RefusedWork]:
    kept: list[RefusedWork] = []
    for root, reason in _REWORK_ROOTS:
        prefix = f"{root}{topic}/"
        for branch, _tip in vcs.list_branch_tips(prefix):
            item = _item_of_leaf(rework_item_from_leaf, branch.removeprefix(prefix))
            if item is not None:
                kept.append(RefusedWork(item, branch, _newest_at(vcs, branch), reason))
    return kept


def _item_of_leaf(read_leaf: Callable[[str], tuple[str, str]], leaf: str) -> str | None:
    try:
        item, _sha = read_leaf(leaf)
    except ValueError:
        return None
    return _item_named(item)


def _item_named(raw: str) -> str | None:
    """``raw`` when it is a work item's name, ``None`` when it is not."""
    try:
        return str(parse_work_item(raw))
    except KnoticaError:
        return None


def _newest_at(vcs: VaultVcs, branch: str) -> datetime:
    """The committer time of ``branch``'s tip, in UTC."""
    written = vcs.tip_committer_iso(branch)
    if written is None:
        raise GitError(f"the tip of branch {branch!r} cannot be read")
    return datetime.fromisoformat(written).astimezone(UTC)
