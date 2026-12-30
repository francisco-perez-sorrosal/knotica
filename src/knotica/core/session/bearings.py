"""The one answer a session reads at its start: the recommendation and the eight bearings.

``assemble`` reads the eight bearings (each a sum type of ``bearings_parts``), asks
``recommend.choose`` for the one recommendation and answers both as the plain mapping the tool
and the command line print. The rest of the module is the projection of each part to its wire
form, where every state of every bearing is spelled and nowhere else.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, assert_never

from knotica.core.gate_inputs import REFUSAL_REASON_KEY
from knotica.core.goals.read import LIMIT_MAX, read_goals
from knotica.core.operations.hot_write import held_topic
from knotica.core.principal import Principal
from knotica.core.progress_journal import ENTRY_AT_FORMAT
from knotica.core.session.bearings_parts import (
    GIT_READ_FAILURES,
    READ_FAILED,
    BudgetNotTracked,
    CommitsBearing,
    CommitsPresent,
    CommitsUnreadable,
    FlightBearing,
    FlightPresent,
    FlightUnreadable,
    GapsAbsent,
    GapsBearing,
    GapsPresent,
    GapsUnreadable,
    GoalItem,
    GoalsAbsent,
    GoalsBearing,
    GoalsCounted,
    GoalsNoneApproved,
    GoalsUnreadable,
    budget_bearing,
    project_goals,
    read_commits,
    read_gaps,
)
from knotica.core.session.flight import (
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
from knotica.core.vcs import VaultVcs
from knotica.core.verdict_shown import FLOORS_VERDICT_KEY, shown
from knotica.store import VaultStore

__all__ = ["LISTED_ENTRIES", "assemble"]

#: The journal entries the progress bearing lists.
LISTED_ENTRIES = 5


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
    except GIT_READ_FAILURES:
        return FlightUnreadable(READ_FAILED), frozenset()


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
                "awaiting_gate": _wire_listed(flight.awaiting_gate, _wire_at_the_gate),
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


def _wire_at_the_gate(work: PublishedWork) -> dict[str, Any]:
    """Work not yet refused names its verdict and what it came to, and no failed floor."""
    verdict = shown(work.record)
    brief = None if verdict is None else {"id": verdict["id"], "outcome": verdict["outcome"]}
    return {**_wire_published(work), FLOORS_VERDICT_KEY: brief}


def _wire_rework(work: RefusedWork) -> dict[str, Any]:
    return {
        **_wire_published(work),
        "reason": work.reason,
        REFUSAL_REASON_KEY: work.refusal_reason,
        FLOORS_VERDICT_KEY: shown(work.record),
    }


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
