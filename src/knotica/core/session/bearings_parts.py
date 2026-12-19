"""The bearings' sum types and the readers of the parts that need nothing but a store or a log.

A bearing is never a missing field: it is a value, or ``Absent``, or ``Unreadable`` with its
reason, so a record that cannot be read isolates its own bearing and leaves the others answered.
This module holds each bearing's states (the work in flight, the commits, the failing goals, the
open gaps and the budget) and the readers of the commits, the goals, the gaps and the budget;
``bearings`` assembles them into the one answer and spells it on the wire.

The goals bearing is built from the allow-list of ``GoalItem``, never from ``goal_item``'s
dict, which carries a goal's sibling question once the goal has closed. No type here has a
field that could hold it.
"""

from __future__ import annotations

import subprocess
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from knotica.core.gap_classifier import gaps_path
from knotica.core.goals.record import UnreadableReason
from knotica.core.records import (
    GAP_ORIGIN_MEASURED,
    GAP_ORIGIN_REPORTED,
    GAP_ORIGIN_RETRACTED,
    GapRecord,
    RecordParseError,
)
from knotica.core.run_ceilings import MAX_TOTAL_TOKENS_PER_RUN, MAX_USD_PER_RUN
from knotica.core.session.flight import Flight
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_branches import TopicCommit
from knotica.store import VaultStore

__all__ = [
    "GIT_READ_FAILURES",
    "LISTED_COMMITS",
    "LISTED_GAPS",
    "LISTED_GOALS",
    "READ_FAILED",
    "BudgetNotTracked",
    "CommitsBearing",
    "CommitsPresent",
    "CommitsUnreadable",
    "FlightBearing",
    "FlightPresent",
    "FlightUnreadable",
    "GapItem",
    "GapsAbsent",
    "GapsBearing",
    "GapsPresent",
    "GapsUnreadable",
    "GoalItem",
    "GoalsAbsent",
    "GoalsBearing",
    "GoalsCounted",
    "GoalsNoneApproved",
    "GoalsUnreadable",
    "LastCheck",
    "budget_bearing",
    "project_goals",
    "read_commits",
    "read_gaps",
]

#: The most items of a kind a bearing lists. The bearing holds the whole ranking so the
#: recommendation can pass over items in flight and still find the first free one.
LISTED_COMMITS = 10
LISTED_GOALS = 10
LISTED_GAPS = 10

_APPROVAL_IS_A_PERSONS_ACT = "Approving one is a person's act, done through /knotica:charter."
_NO_BUDGET_TRACKED = (
    "No budget for a session or a day is tracked yet. The figures below are the most one "
    "evaluation run may spend, not an amount left."
)

#: The reason a bearing read from git states when git could not be read.
READ_FAILED: UnreadableReason = "read_failed"

#: What a read of the log or the branches can fail with: git or the operating system gave no
#: answer, a commit could not be read, or a git process outlived its limit.
GIT_READ_FAILURES: tuple[type[BaseException], ...] = (
    GitError,
    OSError,
    ValueError,
    subprocess.TimeoutExpired,
)

#: What a gap line that cannot be read raises; such a line is skipped, as the status counts do.
_GAP_LINE_FAILURES: tuple[type[BaseException], ...] = (ValueError, RecordParseError)


# --- the work in flight (read by the assembler) ---------------------------------------------


@dataclass(frozen=True)
class FlightPresent:
    """The topic's open claims, published work and refused work awaiting rework."""

    flight: Flight


@dataclass(frozen=True)
class FlightUnreadable:
    """A branch of the topic's work could not be read; ``reason`` says which read failed."""

    reason: str

    def __post_init__(self) -> None:
        if not self.reason:
            raise ValueError("an unreadable bearing states its reason")


type FlightBearing = FlightPresent | FlightUnreadable


# --- the commits ----------------------------------------------------------------------------


@dataclass(frozen=True)
class CommitsPresent:
    """The newest commits that change a file of the topic, newest first."""

    items: tuple[TopicCommit, ...]
    has_more: bool


@dataclass(frozen=True)
class CommitsUnreadable:
    """The history could not be read."""

    reason: UnreadableReason


type CommitsBearing = CommitsPresent | CommitsUnreadable


def read_commits(vcs: VaultVcs, topic: str) -> CommitsBearing:
    """The ten newest commits on the default branch that change a page, source or record of the topic.

    A commit that changes only another topic's files or only the vault's own is left out. One
    commit more than is listed is read, to know whether there are more.
    """
    paths = (f"{topic}/", f"sources/{topic}/")
    try:
        log = vcs.topic_log(paths, LISTED_COMMITS + 1)
    except GIT_READ_FAILURES:
        return CommitsUnreadable(READ_FAILED)
    return CommitsPresent(tuple(log[:LISTED_COMMITS]), has_more=len(log) > LISTED_COMMITS)


# --- the failing goals ----------------------------------------------------------------------


@dataclass(frozen=True)
class LastCheck:
    """The verdict of a goal's last check and the time it was made."""

    verdict: str
    at: str


@dataclass(frozen=True)
class GoalItem:
    """A failing goal as a session needs it: the allow-list, with no field for a sibling."""

    id: str
    rank: int
    question: str
    must_cite: tuple[str, ...]
    checks_run: int
    last_check: LastCheck | None


@dataclass(frozen=True)
class GoalsAbsent:
    """The topic has no goal list."""

    @property
    def note(self) -> str:
        return f"No goal list. {_APPROVAL_IS_A_PERSONS_ACT}"


@dataclass(frozen=True)
class GoalsNoneApproved:
    """The topic has a charter and no current goal."""

    @property
    def note(self) -> str:
        return f"No approved goal. {_APPROVAL_IS_A_PERSONS_ACT}"


@dataclass(frozen=True)
class GoalsUnreadable:
    """The goal list could not be read."""

    reason: UnreadableReason


@dataclass(frozen=True)
class GoalsCounted:
    """How many current goals pass, and the failing ones in the goal list's order.

    ``ranked`` is every failing goal the read listed; ``items`` is the first ten of them.
    """

    passing: int
    total: int
    ranked: tuple[GoalItem, ...]

    @property
    def failing(self) -> int:
        return self.total - self.passing

    @property
    def items(self) -> tuple[GoalItem, ...]:
        return self.ranked[:LISTED_GOALS]

    @property
    def has_more(self) -> bool:
        return self.failing > len(self.items)


type GoalsBearing = GoalsAbsent | GoalsNoneApproved | GoalsUnreadable | GoalsCounted


def project_goals(answer: Mapping[str, Any]) -> GoalsBearing:
    """The goals bearing from the answer ``read_goals`` gives, keeping only the allow-listed fields.

    The answer's items may carry a closed goal's sibling question; nothing but the fields of
    ``GoalItem`` is read from them.
    """
    summary = answer["goals"]
    match summary["state"]:
        case "absent":
            return GoalsAbsent()
        case "none_approved":
            return GoalsNoneApproved()
        case "unreadable":
            return GoalsUnreadable(summary["reason"])
        case "counted":
            items = tuple(_goal_item(item) for item in answer["items"])
            return GoalsCounted(summary["passing"], summary["total"], items)
        case state:
            raise ValueError(
                f"the goals read answered a state this projection does not know: {state!r}"
            )


def _goal_item(item: Mapping[str, Any]) -> GoalItem:
    last = item["last_check"]
    return GoalItem(
        id=item["id"],
        rank=item["rank"],
        question=item["question"],
        must_cite=tuple(item["must_cite"]),
        checks_run=item["checks_run"],
        last_check=None if last is None else LastCheck(last["verdict"], last["at"]),
    )


# --- the open gaps --------------------------------------------------------------------------


@dataclass(frozen=True)
class GapItem:
    """An open gap as a session needs it: what it asks and when it was detected."""

    gap_id: str
    origin: str
    question: str
    detected_at: str


@dataclass(frozen=True)
class GapsAbsent:
    """The topic has no gap record: zero counts and nothing listed."""


@dataclass(frozen=True)
class GapsUnreadable:
    """The gap record could not be read."""

    reason: UnreadableReason


@dataclass(frozen=True)
class GapsPresent:
    """The topic's open gaps counted by origin, and ranked in the bearing's order.

    ``ranked`` holds every open gap; ``items`` is the first ten of them.
    """

    measured: int
    reported: int
    retracted: int
    answered_in_vault: int
    ranked: tuple[GapItem, ...]

    @property
    def open_total(self) -> int:
        return len(self.ranked)

    @property
    def items(self) -> tuple[GapItem, ...]:
        return self.ranked[:LISTED_GAPS]

    @property
    def has_more(self) -> bool:
        return self.open_total > len(self.items)


type GapsBearing = GapsAbsent | GapsUnreadable | GapsPresent


def read_gaps(store: VaultStore, topic: str) -> GapsBearing:
    """The topic's open gaps from its gap record, resolved and dismissed ones left out.

    Measured gaps come first, the largest change in quality first; then the gaps without a
    measured change, the most recently detected first. Ties are broken by id. A line that
    cannot be read is skipped.
    """
    path = gaps_path(topic)
    if not store.exists(path):
        return GapsAbsent()
    try:
        text = store.read_text(path)
    except UnicodeDecodeError:
        return GapsUnreadable("malformed")
    except OSError:
        return GapsUnreadable("read_failed")
    opened = _open_records(text)
    by_origin = Counter(record.origin for record in opened)
    return GapsPresent(
        measured=by_origin[GAP_ORIGIN_MEASURED],
        reported=by_origin[GAP_ORIGIN_REPORTED],
        retracted=by_origin[GAP_ORIGIN_RETRACTED],
        answered_in_vault=sum(record.answered_in_vault_at is not None for record in opened),
        ranked=tuple(_gap_item(record) for record in _in_bearing_order(opened)),
    )


def _open_records(text: str) -> list[GapRecord]:
    records: list[GapRecord] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            record = GapRecord.from_json_line(line)
        except _GAP_LINE_FAILURES:
            continue
        if record.status == "open":
            records.append(record)
    return records


def _in_bearing_order(opened: list[GapRecord]) -> list[GapRecord]:
    measured = [record for record in opened if record.origin == GAP_ORIGIN_MEASURED]
    unmeasured = [record for record in opened if record.origin != GAP_ORIGIN_MEASURED]
    measured.sort(key=lambda record: (-abs(record.evidence.quality_delta), record.gap_id))
    # Two stable passes: newest first, and within one time by id. The times are the fixed-width
    # UTC text the writers emit, which sorts as time does.
    unmeasured.sort(key=lambda record: record.gap_id)
    unmeasured.sort(key=lambda record: record.detected_at, reverse=True)
    return [*measured, *unmeasured]


def _gap_item(record: GapRecord) -> GapItem:
    return GapItem(record.gap_id, record.origin, record.question, record.detected_at)


# --- the budget -----------------------------------------------------------------------------


@dataclass(frozen=True)
class BudgetNotTracked:
    """No session or daily budget is tracked: only the ceilings of one evaluation run, as facts."""

    run_max_tokens: int
    run_max_usd: float

    @property
    def note(self) -> str:
        return _NO_BUDGET_TRACKED


def budget_bearing() -> BudgetNotTracked:
    """The budget, the same on the lean installation as on the full one."""
    return BudgetNotTracked(MAX_TOTAL_TOKENS_PER_RUN, MAX_USD_PER_RUN)
