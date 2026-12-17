"""The one projection from the goals records to every shape that answers a caller.

Every unit that tells a caller about a goal, the charter or the pass rate goes through
this module, and no other module renders a goal for a wire. That is what keeps a goal's
``sibling`` sealed: it is a second question drafted before any improvement, and it must
stay unseen by every surface until its goal first closes. Only ``goal_item`` and
``golden_candidate`` read it, and both do so only for a ``Closed`` goal.

The module is pure and imports ``goals.record`` and the ``Principal`` type only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import assert_never

from knotica.core.goals.record import (
    Absent,
    Answered,
    Charter,
    CharterRead,
    Closed,
    Evidence,
    Goal,
    NeverClosed,
    NotAnswered,
    SiblingOutcome,
    Unreadable,
)
from knotica.core.principal import Principal

NOT_ANSWERED = "not_answered"


@dataclass(frozen=True)
class NoneApproved:
    """The charter is set and no goal is current."""


@dataclass(frozen=True)
class Counted:
    """The current goals whose last check passes, out of the current goals."""

    passing: int
    total: int


GoalsSummary = Absent | NoneApproved | Counted | Unreadable


def summary_dict(summary: GoalsSummary) -> dict[str, object]:
    match summary:
        case Absent():
            return {"state": "absent"}
        case NoneApproved():
            return {"state": "none_approved"}
        case Counted(passing=passing, total=total):
            return {"state": "counted", "passing": passing, "total": total}
        case Unreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case _:
            assert_never(summary)


def charter_dict(charter: CharterRead) -> dict[str, object]:
    match charter:
        case Absent():
            return {"state": "absent"}
        case Unreadable(reason=reason):
            return {"state": "unreadable", "reason": reason}
        case Charter():
            return _set_charter_dict(charter)
        case _:
            assert_never(charter)


def _set_charter_dict(charter: Charter) -> dict[str, object]:
    return {
        "state": "set",
        "summary": charter.summary,
        "covers": list(charter.covers),
        "leaves_out": list(charter.leaves_out),
        "owner_words": charter.owner_words,
        "approved_at": charter.approved_at,
        "approved_by": _principal_dict(charter.approved_by),
    }


def evidence_dict(evidence: Evidence) -> dict[str, object]:
    return {
        "at": evidence.at,
        "asked_at_commit": evidence.asked_at_commit,
        "requested_by": _principal_dict(evidence.requested_by),
        "model": evidence.model,
        "runner": evidence.runner,
        "verdict": evidence.verdict,
        "reasons": list(evidence.reasons),
        "cited": list(evidence.cited),
        "matched": list(evidence.matched),
        "unresolved": list(evidence.unresolved),
        "pages_used": list(evidence.pages_used),
        "answer": evidence.answer,
        "answer_truncated": evidence.answer_truncated,
    }


def goal_item(goal: Goal, rank: int) -> dict[str, object]:
    """A goal as ``goals.read`` answers it; the sibling appears only once the goal has closed."""
    check = goal.check
    item: dict[str, object] = {
        "id": goal.id,
        "rank": rank,
        "question": goal.question,
        "must_cite": list(goal.must_cite),
        "passes": check.passes,
        "closed_at": None,
        "checks_run": check.checks_run,
        "checks_passed": check.checks_passed,
        "last_check": None if check.last_check is None else evidence_dict(check.last_check),
    }
    match check.closure:
        case NeverClosed():
            pass
        case Closed():
            item.update(_closed_fields(goal, check.closure))
        case _:
            assert_never(check.closure)
    return item


def _closed_fields(goal: Goal, closure: Closed) -> dict[str, object]:
    return {
        "closed_at": closure.closed_at,
        "sibling": goal.sibling,
        "sibling_check": _sibling_check_dict(closure.sibling_check),
    }


def _sibling_check_dict(outcome: SiblingOutcome) -> dict[str, object] | str:
    match outcome:
        case NotAnswered():
            return NOT_ANSWERED
        case Answered(evidence=evidence):
            return evidence_dict(evidence)
        case _:
            assert_never(outcome)


def golden_candidate(goal: Goal) -> dict[str, object] | None:
    """A revealed sibling as the golden review's candidate; none while sealed or unanswered."""
    closure = goal.check.closure
    if not isinstance(closure, Closed) or not isinstance(closure.sibling_check, Answered):
        return None
    answered = closure.sibling_check.evidence
    return {
        "question": goal.sibling,
        "reference_answer": answered.answer,
        "citations": list(answered.cited),
        "pages_used": list(answered.pages_used),
        "goal_sibling_of": goal.id,
        "answer_truncated": answered.answer_truncated,
    }


def _principal_dict(principal: Principal) -> dict[str, str]:
    return {"kind": principal.kind, "id": principal.id, "surface": principal.surface}
