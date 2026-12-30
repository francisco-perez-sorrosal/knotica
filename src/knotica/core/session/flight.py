"""A topic's work in flight: its open claims, published work, and refused work awaiting rework.

Which work there is comes from the branches alone. :func:`read_flight` puts beside each listed
published or refused item the record of the floors' verdict on it, which the gate keeps.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cache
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
from knotica.core.floors.recorded import (
    ComparedRefusal,
    UncomparedRefusal,
    VerdictRecord,
    verdict_record_path,
    verdict_rows,
)
from knotica.core.floors.switch import read_switches, state_of
from knotica.core.loop_state import loop_state_path
from knotica.core.session.work_item import (
    ClaimHolder,
    ClaimName,
    WorkItemName,
    fold,
    holder_of,
    parse_work_item,
)
from knotica.core.trial_merge import wiki_digest
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.verdict_shown import verdicts_of
from knotica.core.work_gate import refused_title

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
    "counts_by_topic",
    "in_flight_items",
    "item_awaiting_rework",
    "open_claim_names",
    "read_flight",
]

#: The most items of one kind a read lists; the kind's total still counts them all.
LISTED_PER_KIND = 20

#: The newest commits looked through for the refusal given last of work refused more than once.
_ENDINGS_READ = 1000

#: Why work was kept for rework: the gate refused it, or its evaluation failed.
ReworkReason = Literal["refused", "evaluation_failed"]

#: The order of a kind: newest commit time, then work item, then branch (which is unique).
type _Order = tuple[datetime, str, str]

#: The roots that keep work for rework, each with the reason it names.
_REWORK_ROOTS: dict[str, ReworkReason] = {
    WORK_REFUSED_PREFIX: "refused",
    WORK_FAILED_PREFIX: "evaluation_failed",
}

#: Every root a topic's work branch can sit under; the leaf's shape tells the kinds of
#: ``loop/c/`` apart. Each is followed by the topic and a ``/``.
_ROOTS: tuple[str, ...] = (WORK_CLAIM_PREFIX, CANDIDATE_BRANCH_PREFIX, *_REWORK_ROOTS)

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
    """Work published to the gate and not yet merged or refused."""

    item: WorkItemName
    branch: str
    newest_at: datetime
    #: The record of the verdict that stands for it; ``None`` before the floors judged it.
    record: VerdictRecord | None = None


@dataclass(frozen=True)
class RefusedWork:
    """Work the gate kept for rework, with the root it was kept under."""

    item: WorkItemName
    branch: str
    newest_at: datetime
    reason: ReworkReason
    #: The record that says this refusal; ``None`` for work refused with no verdict on record.
    record: VerdictRecord | None = None

    @property
    def refusal_reason(self) -> str | None:
        match None if self.record is None else self.record.fate:
            case ComparedRefusal(refusal_reason=reason) | UncomparedRefusal(refusal_reason=reason):
                return reason
            case _:
                return None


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


class _Kept(NamedTuple):
    """A branch kept under a rework root, with the reason that root names."""

    branch: str
    item: WorkItemName
    reason: ReworkReason


class _Names(NamedTuple):
    """The topic's work branches read by name alone: no commit has been read."""

    claims: list[ClaimName]
    published: list[ClaimName]
    kept: list[_Kept]

    def held(self) -> frozenset[str]:
        """The folded items with an open claim or published work, whose kept work is not awaited."""
        return frozenset(fold(work.item) for work in (*self.claims, *self.published))


def read_flight(vcs: VaultVcs, topic: str) -> Flight:
    """The topic's open claims, published work and refused work awaiting rework, each in its order.

    A branch whose name does not read as a work item is skipped. Each listed published or
    refused item carries the record of its verdict, where one can be read. Read-only.

    Raises:
        GitError: a listed branch cannot be read.
    """
    names = _read_names(vcs, topic)
    flight = Flight(
        open_claims=_listed([_open_claim(vcs, claim) for claim in names.claims], key=_claim_order),
        awaiting_gate=_listed(
            [
                PublishedWork(work.item, work.branch, _newest_at(vcs, work.branch))
                for work in names.published
            ],
            key=_oldest_first,
        ),
        awaiting_rework=_listed(_awaiting_rework_of(vcs, names), key=_oldest_first),
    )
    return _with_records(vcs, topic, flight)


def counts(vcs: VaultVcs, topic: str) -> FlightCounts:
    """The totals ``read_flight`` would list, without reading any claim's commits.

    Raises:
        GitError: the branches cannot be read.
    """
    return counts_by_topic(vcs, (topic,))[topic]


def counts_by_topic(vcs: VaultVcs, topics: Iterable[str]) -> Mapping[str, FlightCounts]:
    """The totals ``read_flight`` would list for each of ``topics``, read once for them all.

    Every topic asked for is a key, with three zeros when it has nothing in flight; a branch of
    any other topic is not counted. Git is started a fixed number of times (the heads of the
    four roots with their tip times, the default branch's name, and the kept heads it holds), so
    the cost does not grow with the topics or the branches. The default branch is resolved only
    when kept work remains to be judged. A topic's name is one path segment.

    Raises:
        GitError: the branches cannot be read.
    """
    tips = vcs.timed_branch_tips(_ROOTS)
    newest = {tip.name: tip.committed_at for tip in tips}

    @cache
    def merged() -> frozenset[str]:
        return vcs.merged_branches(tuple(_REWORK_ROOTS), vcs.default_ref())

    named = _names_by_topic((tip.name for tip in tips), frozenset(topics))
    return {
        topic: FlightCounts(
            open_claims=len(names.claims),
            awaiting_gate=len(names.published),
            awaiting_rework=len(
                _awaiting_rework(names, newest.__getitem__, lambda branch: branch in merged())
            ),
        )
        for topic, names in named.items()
    }


def in_flight_items(vcs: VaultVcs, topic: str) -> frozenset[str]:
    """The items a recommendation passes over, as ``fold`` keys: every one, not only the listed.

    An item is in flight when it has an open claim, published work awaiting the gate, or refused
    work awaiting rework. Compare an item with ``fold`` before looking it up here.

    Raises:
        GitError: a listed branch cannot be read.
    """
    names = _read_names(vcs, topic)
    return names.held() | {fold(work.item) for work in _awaiting_rework_of(vcs, names)}


def open_claim_names(vcs: VaultVcs, topic: str) -> list[ClaimName]:
    """Every open claim of ``topic``, by name alone: no cap, and no commit is read.

    A branch whose name does not read as a work item is skipped.

    Raises:
        GitError: the branches cannot be read.
    """
    return _read_names(vcs, topic, (WORK_CLAIM_PREFIX,)).claims


def item_awaiting_rework(vcs: VaultVcs, topic: str, item: WorkItemName) -> RefusedWork | None:
    """The newest kept work of ``item`` when the item awaits rework, else ``None``.

    The rule is the one ``read_flight`` lists by, asked of one item and so never capped; only the
    kept work of ``item`` has its tip read.

    Raises:
        GitError: a listed branch cannot be read.
    """
    names = _read_names(vcs, topic)
    wanted = fold(item)
    asked = names._replace(kept=[kept for kept in names.kept if fold(kept.item) == wanted])
    return next(iter(_awaiting_rework_of(vcs, asked)), None)


def _with_records(vcs: VaultVcs, topic: str, flight: Flight) -> Flight:
    """``flight`` with its verdict's record beside each listed published or refused item.

    The records only add to the read: what git cannot give of them is left out, never a failure.
    """
    published, kept = flight.awaiting_gate, flight.awaiting_rework
    if not (published.items or kept.items):
        return flight
    records = verdicts_of(vcs.root, topic)
    if not records:
        return flight
    standing = _standing_at_the_gate(vcs, topic, records, published.items)
    at_the_gate = tuple(replace(work, record=standing.get(work.branch)) for work in published.items)
    given_last = _refusals_given_last(vcs, topic, records, kept.items)
    refused = tuple(replace(work, record=given_last.get(work.branch)) for work in kept.items)
    return replace(
        flight,
        awaiting_gate=replace(published, items=at_the_gate),
        awaiting_rework=replace(kept, items=refused),
    )


def _standing_at_the_gate(
    vcs: VaultVcs, topic: str, records: Iterable[VerdictRecord], published: Iterable[PublishedWork]
) -> Mapping[str, VerdictRecord]:
    """By branch, the record that stands for each published candidate that has one.

    It is the one the verdicts' read calls standing under today's switch and wiki, which is
    not always the newest of the commit.
    """
    try:
        tips = {work.branch: vcs.ref_sha(work.branch) for work in published}
        its = [one for one in records if one.verdict.commit in tips.values()]
        if not its:
            return {}
        switch = state_of(read_switches(vcs, [topic])[topic])
        wiki = wiki_digest(vcs, vcs.ref_sha(vcs.default_ref()))
    except GitError:
        return {}
    standing = {
        row["id"] for row in verdict_rows(its, switch, wiki) if row["superseded_by"] is None
    }
    by_commit = {one.verdict.commit: one for one in its if one.id in standing}
    return {branch: by_commit[sha] for branch, sha in tips.items() if sha in by_commit}


def _refusals_given_last(
    vcs: VaultVcs, topic: str, records: Iterable[VerdictRecord], kept: Iterable[RefusedWork]
) -> Mapping[str, VerdictRecord]:
    """By branch, the record of the refusal given last of each kept item that has one.

    The name holds the work item and the commit, so a record that names it is that work's own,
    whatever the switch and the wiki have done since. Several do when the commit was refused more
    than once, or when a refusal fell away before it was finished; the history then tells which
    was given last, and it is read for those alone.
    """
    refusals: dict[str, list[VerdictRecord]] = {work.branch: [] for work in kept}
    for one in records:
        if (
            isinstance(one.fate, ComparedRefusal | UncomparedRefusal)
            and one.fate.kept_at in refusals
        ):
            refusals[one.fate.kept_at].append(one)
    in_doubt = [one for its in refusals.values() if len(its) > 1 for one in its]
    titles = _titles_of_endings(vcs, topic, in_doubt) if in_doubt else ()
    return {branch: _given_last(its, titles) for branch, its in refusals.items() if its}


def _titles_of_endings(
    vcs: VaultVcs, topic: str, records: Iterable[VerdictRecord]
) -> Sequence[str]:
    """The titles, newest first, of what the loop and the writer of ``records`` have committed."""
    paths = [loop_state_path(topic), *(verdict_record_path(topic, one.id) for one in records)]
    try:
        return [commit.subject for commit in vcs.topic_log(paths, _ENDINGS_READ)]
    except GitError:
        return ()


def _given_last(its: Sequence[VerdictRecord], titles: Iterable[str]) -> VerdictRecord:
    """Of the refusals ``its`` of one commit, newest first, the one that ``titles`` name last.

    A pass commits the verdict's record, which the title names by its id, and then the loop's,
    which gives the reason. The first is missing when the record says so already, and the second
    when the pass died. Two refusals of one reason that are both on record already are not told
    apart: the one written last is taken.
    """
    for title in titles:
        if len(its) == 1:
            break
        its = [one for one in its if _is_named_in(title, one)] or its
    return its[0]


def _is_named_in(title: str, record: VerdictRecord) -> bool:
    fate = record.fate
    return record.id in title or (
        isinstance(fate, ComparedRefusal | UncomparedRefusal)
        and refused_title(fate.refusal_reason, record.branch) in title
    )


def _listed[Item](items: Iterable[Item], *, key: Callable[[Item], _Order]) -> Listed[Item]:
    ordered = sorted(items, key=key)
    return Listed(tuple(ordered[:LISTED_PER_KIND]), len(ordered))


def _claim_order(claim: OpenClaim) -> _Order:
    return (claim.newest_at or _BEFORE_EVERY_COMMIT, claim.item, claim.branch)


def _oldest_first(work: PublishedWork | RefusedWork) -> _Order:
    return (work.newest_at, work.item, work.branch)


def _read_names(vcs: VaultVcs, topic: str, roots: tuple[str, ...] = _ROOTS) -> _Names:
    branches = (
        branch for root in roots for branch, _tip in vcs.list_branch_tips(f"{root}{topic}/")
    )
    return _names_by_topic(branches, frozenset((topic,)))[topic]


def _names_by_topic(branches: Iterable[str], topics: frozenset[str]) -> dict[str, _Names]:
    """Sort ``branches`` under the roots into each of ``topics``; a name that is no item is skipped."""
    found = {topic: _Names(claims=[], published=[], kept=[]) for topic in topics}
    for branch in branches:
        root = next((root for root in _ROOTS if branch.startswith(root)), None)
        if root is None:
            continue
        topic, _, leaf = branch.removeprefix(root).partition("/")
        if topic in found:
            _place(found[topic], root, branch, leaf)
    return found


def _place(names: _Names, root: str, branch: str, leaf: str) -> None:
    """File ``branch``, whose name under ``root`` and the topic is ``leaf``, as the kind it is."""
    if root == WORK_CLAIM_PREFIX:
        item = _item_named(leaf)
        if item is not None:
            names.claims.append(ClaimName(item, branch))
    elif root == CANDIDATE_BRANCH_PREFIX:
        # Source and prompt candidates share this root; only a ``work-`` leaf is session work.
        item = (
            _item_of_leaf(work_item_from_leaf, leaf) if leaf.startswith(WORK_LEAF_PREFIX) else None
        )
        if item is not None:
            names.published.append(ClaimName(item, branch))
    else:
        item = _item_of_leaf(rework_item_from_leaf, leaf)
        if item is not None:
            names.kept.append(_Kept(branch, item, _REWORK_ROOTS[root]))


def _open_claim(vcs: VaultVcs, claim: ClaimName) -> OpenClaim:
    work = vcs.branch_work(claim.branch)
    holder = holder_of(work.first_principal, work.newest_at)
    return OpenClaim(claim.item, claim.branch, work.commits, holder)


def _awaiting_rework_of(vcs: VaultVcs, names: _Names) -> list[RefusedWork]:
    """``_awaiting_rework`` with each branch's time and each merge read from ``vcs`` on its own."""

    @cache
    def default() -> str:
        return vcs.default_ref()

    return _awaiting_rework(
        names,
        lambda branch: _newest_at(vcs, branch),
        lambda branch: vcs.is_ancestor(branch, default()),
    )


def _awaiting_rework(
    names: _Names, newest_at: Callable[[str], datetime], is_merged: Callable[[str], bool]
) -> list[RefusedWork]:
    """The newest kept work of each item that has no open claim and no published work.

    Kept work whose tip the default branch already holds was reworked and merged: it awaits
    nothing, and ``is_merged`` is asked only of the newest work of an item that could await it.
    Letter case is folded, so ``G-1`` and ``g-1`` are one item.
    """
    held = names.held()
    newest: dict[str, RefusedWork] = {}
    for kept in names.kept:
        key = fold(kept.item)
        if key in held:
            continue
        work = RefusedWork(kept.item, kept.branch, newest_at(kept.branch), kept.reason)
        if key not in newest or _oldest_first(work) > _oldest_first(newest[key]):
            newest[key] = work
    return [work for work in newest.values() if not is_merged(work.branch)]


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
