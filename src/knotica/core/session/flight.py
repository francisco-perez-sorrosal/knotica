"""A topic's work in flight: its open claims, published work, and refused work awaiting rework."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Literal, NamedTuple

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
from knotica.core.session.work_item import (
    ClaimHolder,
    WorkItemName,
    fold,
    holder_of,
    parse_work_item,
)
from knotica.core.vcs import GitError, VaultVcs

__all__ = [
    "LISTED_PER_KIND",
    "Flight",
    "FlightCounts",
    "Listed",
    "OpenClaim",
    "PublishedWork",
    "RefusedWork",
    "ReworkReason",
    "counts",
    "in_flight_items",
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

    item: WorkItemName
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

    item: WorkItemName
    branch: str
    newest_at: datetime


@dataclass(frozen=True)
class RefusedWork:
    """Work the gate kept for rework, with the root it was kept under."""

    item: WorkItemName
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
    """Everything of a topic that is in flight, read from refs at one moment."""

    open_claims: Listed[OpenClaim]
    awaiting_gate: Listed[PublishedWork]
    awaiting_rework: Listed[RefusedWork]


@dataclass(frozen=True)
class FlightCounts:
    """How many items of each kind a topic has in flight, all of them and not only the listed."""

    open_claims: int
    awaiting_gate: int
    awaiting_rework: int


class _Named(NamedTuple):
    """A branch of the topic's work and the item its name reads as."""

    branch: str
    item: WorkItemName


class _Kept(NamedTuple):
    """A branch kept under a rework root, with the reason that root names."""

    branch: str
    item: WorkItemName
    reason: ReworkReason


class _Names(NamedTuple):
    """The topic's work branches read by name alone: no commit has been read."""

    claims: list[_Named]
    published: list[_Named]
    kept: list[_Kept]

    def held(self) -> frozenset[str]:
        """The folded items with an open claim or published work, whose kept work is not awaited."""
        return frozenset(fold(work.item) for work in (*self.claims, *self.published))


def read_flight(vcs: VaultVcs, topic: str) -> Flight:
    """The topic's open claims, published work and refused work awaiting rework, each in its order.

    A branch whose name does not read as a work item is skipped. Read-only.

    Raises:
        GitError: a listed branch cannot be read.
    """
    names = _read_names(vcs, topic)
    return Flight(
        open_claims=_listed([_open_claim(vcs, claim) for claim in names.claims], key=_claim_order),
        awaiting_gate=_listed(
            [
                PublishedWork(work.item, work.branch, _newest_at(vcs, work.branch))
                for work in names.published
            ],
            key=_oldest_first,
        ),
        awaiting_rework=_listed(_awaiting_rework(vcs, names), key=_oldest_first),
    )


def counts(vcs: VaultVcs, topic: str) -> FlightCounts:
    """The totals ``read_flight`` would list, without reading any claim's commits.

    Raises:
        GitError: a listed branch cannot be read.
    """
    names = _read_names(vcs, topic)
    return FlightCounts(
        open_claims=len(names.claims),
        awaiting_gate=len(names.published),
        awaiting_rework=len(_awaiting_rework(vcs, names)),
    )


def in_flight_items(vcs: VaultVcs, topic: str) -> frozenset[str]:
    """The items a recommendation passes over, as ``fold`` keys: every one, not only the listed.

    An item is in flight when it has an open claim, published work awaiting the gate, or refused
    work awaiting rework. Compare an item with ``fold`` before looking it up here.

    Raises:
        GitError: a listed branch cannot be read.
    """
    names = _read_names(vcs, topic)
    return names.held() | {fold(work.item) for work in _awaiting_rework(vcs, names)}


def _listed[Item](items: Iterable[Item], *, key: Callable[[Item], _Order]) -> Listed[Item]:
    ordered = sorted(items, key=key)
    return Listed(tuple(ordered[:LISTED_PER_KIND]), len(ordered))


def _claim_order(claim: OpenClaim) -> _Order:
    return (claim.newest_at or _BEFORE_EVERY_COMMIT, claim.item, claim.branch)


def _oldest_first(work: PublishedWork | RefusedWork) -> _Order:
    return (work.newest_at, work.item, work.branch)


def _read_names(vcs: VaultVcs, topic: str) -> _Names:
    claim_prefix = f"{WORK_CLAIM_PREFIX}{topic}/"
    published_prefix = f"{CANDIDATE_BRANCH_PREFIX}{topic}/"
    kept: list[_Kept] = []
    for root, reason in _REWORK_ROOTS:
        prefix = f"{root}{topic}/"
        named = _named(vcs, prefix, prefix, partial(_item_of_leaf, rework_item_from_leaf))
        kept.extend(_Kept(work.branch, work.item, reason) for work in named)
    return _Names(
        claims=_named(vcs, claim_prefix, claim_prefix, _item_named),
        published=_named(
            vcs,
            f"{published_prefix}{WORK_LEAF_PREFIX}",
            published_prefix,
            partial(_item_of_leaf, work_item_from_leaf),
        ),
        kept=kept,
    )


def _named(
    vcs: VaultVcs, listed: str, strip: str, read_item: Callable[[str], WorkItemName | None]
) -> list[_Named]:
    """The branches under ``listed`` whose name, less ``strip``, ``read_item`` reads as an item."""
    named: list[_Named] = []
    for branch, _tip in vcs.list_branch_tips(listed):
        item = read_item(branch.removeprefix(strip))
        if item is not None:
            named.append(_Named(branch, item))
    return named


def _open_claim(vcs: VaultVcs, claim: _Named) -> OpenClaim:
    work = vcs.branch_work(claim.branch)
    holder = holder_of(work.first_principal, work.newest_at)
    return OpenClaim(claim.item, claim.branch, work.commits, holder)


def _awaiting_rework(vcs: VaultVcs, names: _Names) -> list[RefusedWork]:
    """The newest kept work of each item that has no open claim and no published work.

    Kept work whose tip the default branch already holds was reworked and merged: it awaits
    nothing. Letter case is folded, so ``G-1`` and ``g-1`` are one item.
    """
    held = names.held()
    newest: dict[str, RefusedWork] = {}
    for kept in names.kept:
        key = fold(kept.item)
        if key in held:
            continue
        work = RefusedWork(kept.item, kept.branch, _newest_at(vcs, kept.branch), kept.reason)
        if key not in newest or _oldest_first(work) > _oldest_first(newest[key]):
            newest[key] = work
    if not newest:
        return []
    default = vcs.default_branch()
    return [work for work in newest.values() if not vcs.is_ancestor(work.branch, default)]


def _item_of_leaf(read_leaf: Callable[[str], tuple[str, str]], leaf: str) -> WorkItemName | None:
    try:
        item, _sha = read_leaf(leaf)
    except ValueError:
        return None
    return _item_named(item)


def _item_named(raw: str) -> WorkItemName | None:
    """``raw`` as a work item's name, ``None`` when it is not one."""
    try:
        return parse_work_item(raw)
    except KnoticaError:
        return None


def _newest_at(vcs: VaultVcs, branch: str) -> datetime:
    """The committer time of ``branch``'s tip, in UTC."""
    written = vcs.tip_committer_iso(branch)
    if written is None:
        raise GitError(f"the tip of branch {branch!r} cannot be read")
    return datetime.fromisoformat(written).astimezone(UTC)
