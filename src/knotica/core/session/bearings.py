"""The bearings a session reads at its start, each a sum type of its stated states.

A bearing is never a missing field: it is a value, or ``Absent``, or ``Unreadable`` with its
reason, so a record that cannot be read isolates its own bearing and leaves the others answered.
``assemble`` reads the eight bearings, asks ``recommend.choose`` for the one recommendation and
answers both as the plain mapping the tool and the command line print. The rest of the module
holds the sum types, the readers that need nothing but a store or a log (the commits, the
failing goals, the open gaps and the budget) and the projection of each to its wire form.

The goals bearing is built from the allow-list of ``GoalItem``, never from ``goal_item``'s
dict, which carries a goal's sibling question once the goal has closed. No type here has a
field that could hold it.
"""

from __future__ import annotations

import subprocess
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, assert_never

from knotica.core.gap_classifier import gaps_path
from knotica.core.goals.read import LIMIT_MAX, read_goals
from knotica.core.goals.record import UnreadableReason
from knotica.core.operations.hot_write import held_topic
from knotica.core.principal import Principal
from knotica.core.progress_journal import ENTRY_AT_FORMAT
from knotica.core.records import (
    GAP_ORIGIN_MEASURED,
    GAP_ORIGIN_REPORTED,
    GAP_ORIGIN_RETRACTED,
    GapRecord,
    RecordParseError,
)
from knotica.core.run_ceilings import MAX_TOTAL_TOKENS_PER_RUN, MAX_USD_PER_RUN
from knotica.core.session.flight import (
    Flight,
    Listed,
    OpenClaim,
    PublishedWork,
    RefusedWork,
    in_flight_items,
    read_flight,
)
from knotica.core.session.health import Failing, HealthChecked, HealthUnreadable, Ok, check_all
from knotica.core.session.layer_answers import hot_read_answer, progress_read_answer
from knotica.core.session.recommend import (
    CheckRec,
    GapPick,
    GapRec,
    GoalPick,
    GoalRec,
    NothingRec,
    OpenClaimRec,
    Recommendation,
    choose,
)
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_branches import TopicCommit
from knotica.store import VaultStore

__all__ = [
    "LISTED_COMMITS",
    "LISTED_ENTRIES",
    "LISTED_GAPS",
    "LISTED_GOALS",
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
    "assemble",
    "read_gaps",
]

#: The most items of a kind a bearing lists. The bearing holds the whole ranking so the
#: recommendation can pass over items in flight and still find the first free one.
LISTED_COMMITS = 10
LISTED_GOALS = 10
LISTED_GAPS = 10
LISTED_ENTRIES = 5

_APPROVAL_IS_A_PERSONS_ACT = "Approving one is a person's act, done through /knotica:charter."
_NO_BUDGET_TRACKED = (
    "No budget for a session or a day is tracked yet. The figures below are the most one "
    "evaluation run may spend, not an amount left."
)

#: The reason a bearing read from git states when git could not be read.
_READ_FAILED: UnreadableReason = "read_failed"

#: What a read of the log or the branches can fail with: git or the operating system gave no
#: answer, a commit could not be read, or a git process outlived its limit.
_GIT_READ_FAILURES: tuple[type[BaseException], ...] = (
    GitError,
    OSError,
    ValueError,
    subprocess.TimeoutExpired,
)

#: What a gap line that cannot be read raises; such a line is skipped, as the status counts do.
_GAP_LINE_FAILURES: tuple[type[BaseException], ...] = (ValueError, RecordParseError)


# --- the assembler -------------------------------------------------------------------------


def assemble(store: VaultStore, vcs: VaultVcs, topic: str, principal: Principal) -> dict[str, Any]:
    """The recommendation and the eight bearings of ``topic``, as the plain mapping surfaces print.

    Reads in the order the recommendation consults its sources (the work in flight, the health,
    the goals, the gaps) and then what a session needs to work (the hot layer, the last journal
    entries, the last commits, the budget). A source that cannot be read leaves its own bearing
    unreadable and every other one answered. Reads no clock and writes nothing.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND`` for a topic the vault does not hold.
    """
    name = held_topic(store, topic)
    flight, in_flight = _read_flight(vcs, name)
    health = check_all(store, vcs, name)
    goals = project_goals(read_goals(store, name, which="failing", limit=LIMIT_MAX, cursor=""))
    gaps = read_gaps(store, name)
    recommendation = _recommend(flight, health, goals, gaps, in_flight, principal)
    return {
        "topic": name,
        "recommendation": _wire_recommendation(recommendation),
        "bearings": {
            "work_in_flight": _wire_flight(flight),
            "health": _wire_health(health),
            "goals": _wire_goals(goals),
            "gaps": _wire_gaps(gaps),
            "hot": hot_read_answer(store, name),
            "progress": progress_read_answer(store, name, LISTED_ENTRIES, ""),
            "commits": _wire_commits(read_commits(vcs, name)),
            "budget": _wire_budget(budget_bearing()),
        },
    }


def _read_flight(vcs: VaultVcs, topic: str) -> tuple[FlightBearing, frozenset[str]]:
    """The work in flight to list, and every item held, uncapped, for the recommendation to pass over.

    When the branches cannot be read nothing is known to be held, so the second is empty.
    """
    try:
        return FlightPresent(read_flight(vcs, topic)), in_flight_items(vcs, topic)
    except _GIT_READ_FAILURES:
        return FlightUnreadable(_READ_FAILED), frozenset()


def _recommend(
    flight: FlightBearing,
    health: HealthChecked | HealthUnreadable,
    goals: GoalsBearing,
    gaps: GapsBearing,
    in_flight: frozenset[str],
    principal: Principal,
) -> Recommendation:
    """The one recommendation from the bearings that could be read; an unreadable one offers none."""
    return choose(
        open_claims=flight.flight.open_claims.items if isinstance(flight, FlightPresent) else (),
        failing_checks=tuple(failing.check for failing in health.failing)
        if isinstance(health, HealthChecked)
        else (),
        goals=tuple(GoalPick(g.id, g.question, g.must_cite) for g in goals.ranked)
        if isinstance(goals, GoalsCounted)
        else (),
        gaps=tuple(GapPick(g.gap_id, g.origin, g.question) for g in gaps.ranked)
        if isinstance(gaps, GapsPresent)
        else (),
        in_flight=in_flight,
        judged_for=principal.kind,
    )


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
    except _GIT_READ_FAILURES:
        return CommitsUnreadable(_READ_FAILED)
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


# --- the wire form of each part -------------------------------------------------------------
#
# Plain mappings, lists and scalars only, so a surface prints the answer as it is. Every state
# of a bearing is spelled here and nowhere else.


def _at(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(ENTRY_AT_FORMAT)


def _wire_principal(principal: Principal | None) -> dict[str, str] | None:
    return None if principal is None else {"kind": principal.kind, "id": principal.id}


def _wire_recommendation(recommendation: Recommendation) -> dict[str, Any]:
    head = {"judged_for": recommendation.judged_for, "why": recommendation.why}
    match recommendation:
        case OpenClaimRec(work_item=item, candidate=candidate):
            return {"kind": "open_claim", **head, "work_item": item, "candidate": candidate}
        case CheckRec(check=check):
            return {"kind": "check", **head, "check": check.value}
        case GoalRec(work_item=item, question=question, must_cite=cited):
            return {
                "kind": "goal",
                **head,
                "work_item": item,
                "question": question,
                "must_cite": list(cited),
            }
        case GapRec(work_item=item, origin=origin, question=question):
            return {
                "kind": "gap",
                **head,
                "work_item": item,
                "origin": origin,
                "question": question,
            }
        case NothingRec():
            return {"kind": "nothing", **head}
        case _:
            assert_never(recommendation)


def _wire_flight(bearing: FlightBearing) -> dict[str, Any]:
    match bearing:
        case FlightUnreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case FlightPresent(flight=flight):
            return {
                "state": "present",
                "open_claims": _wire_listed(flight.open_claims, _wire_claim),
                "awaiting_gate": _wire_listed(flight.awaiting_gate, _wire_published),
                "awaiting_rework": _wire_listed(flight.awaiting_rework, _wire_rework),
            }
        case _:
            assert_never(bearing)


def _wire_listed[Item](
    listed: Listed[Item], project: Callable[[Item], dict[str, Any]]
) -> dict[str, Any]:
    return {
        "total_count": listed.total,
        "has_more": listed.has_more,
        "items": [project(item) for item in listed.items],
    }


def _wire_claim(claim: OpenClaim) -> dict[str, Any]:
    newest = claim.newest_at
    return {
        "work_item": claim.item,
        "candidate": claim.branch,
        "commits": claim.commits,
        "holder": _wire_principal(claim.holder.principal),
        "last_commit_at": None if newest is None else _at(newest),
    }


def _wire_published(work: PublishedWork | RefusedWork) -> dict[str, Any]:
    return {"work_item": work.item, "branch": work.branch, "last_commit_at": _at(work.newest_at)}


def _wire_rework(work: RefusedWork) -> dict[str, Any]:
    return {**_wire_published(work), "reason": work.reason}


def _wire_health(health: HealthChecked | HealthUnreadable) -> dict[str, Any]:
    match health:
        case HealthUnreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case HealthChecked(results=results):
            return {
                "state": "checked",
                "failing": len(health.failing),
                "checks": [_wire_check(result) for result in results],
            }
        case _:
            assert_never(health)


def _wire_check(result: Ok | Failing) -> dict[str, Any]:
    match result:
        case Ok(check=check):
            return {"check": check.value, "state": "ok"}
        case Failing():
            wire: dict[str, Any] = {
                "check": result.check.value,
                "state": "failing",
                "cleared_by": result.cleared_by,
                "message": result.message,
                "fix": result.fix,
            }
            if result.count is not None:
                wire["count"] = result.count
            if result.paths:
                wire["paths"] = list(result.paths)
            return wire
        case _:
            assert_never(result)


def _wire_goals(bearing: GoalsBearing) -> dict[str, Any]:
    match bearing:
        case GoalsAbsent():
            return {"state": "absent", "note": bearing.note}
        case GoalsNoneApproved():
            return {"state": "none_approved", "note": bearing.note}
        case GoalsUnreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case GoalsCounted():
            return {
                "state": "counted",
                "passing": bearing.passing,
                "total": bearing.total,
                "failing": bearing.failing,
                "items": [_wire_goal(item) for item in bearing.items],
                "has_more": bearing.has_more,
            }
        case _:
            assert_never(bearing)


def _wire_goal(item: GoalItem) -> dict[str, Any]:
    last = item.last_check
    return {
        "id": item.id,
        "rank": item.rank,
        "question": item.question,
        "checks_run": item.checks_run,
        "last_check": None if last is None else {"verdict": last.verdict, "at": last.at},
    }


def _wire_gaps(bearing: GapsBearing) -> dict[str, Any]:
    match bearing:
        case GapsAbsent():
            return {
                "state": "absent",
                "measured": 0,
                "reported": 0,
                "retracted": 0,
                "open_total": 0,
                "answered_in_vault": 0,
                "items": [],
                "has_more": False,
            }
        case GapsUnreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case GapsPresent():
            return {
                "state": "present",
                "measured": bearing.measured,
                "reported": bearing.reported,
                "retracted": bearing.retracted,
                "open_total": bearing.open_total,
                "answered_in_vault": bearing.answered_in_vault,
                "items": [
                    {
                        "gap_id": item.gap_id,
                        "origin": item.origin,
                        "question": item.question,
                        "detected_at": item.detected_at,
                    }
                    for item in bearing.items
                ],
                "has_more": bearing.has_more,
            }
        case _:
            assert_never(bearing)


def _wire_commits(bearing: CommitsBearing) -> dict[str, Any]:
    match bearing:
        case CommitsUnreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case CommitsPresent(items=items, has_more=has_more):
            return {
                "state": "present",
                "has_more": has_more,
                "items": [
                    {
                        "commit": commit.sha,
                        "at": _at(commit.committed_at),
                        "subject": commit.subject,
                        "principal": _wire_principal(commit.principal),
                    }
                    for commit in items
                ],
            }
        case _:
            assert_never(bearing)


def _wire_budget(bearing: BudgetNotTracked) -> dict[str, Any]:
    return {
        "state": "not_tracked",
        "note": bearing.note,
        "ceilings": [
            {
                "scope": "evaluation_run",
                "max_tokens": bearing.run_max_tokens,
                "max_usd": bearing.run_max_usd,
            }
        ],
    }
