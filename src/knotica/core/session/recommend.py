"""The one work item a session is recommended, chosen from plain inputs.

``choose`` is a pure function: it reads no vault, no clock and no configuration, and imports
nothing from ``bearings``, so the assembler can call it without a cycle. The order is the
owner's: half-done work first (an open claim), then a failing check the caller may clear, then
the first failing goal and the first open gap that nobody holds, then nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from knotica.core.principal import PrincipalKind
from knotica.core.session.flight import OpenClaim
from knotica.core.session.work_item import CLEARED_BY, CheckId

__all__ = [
    "CheckRec",
    "GapPick",
    "GapRec",
    "GoalPick",
    "GoalRec",
    "NothingRec",
    "OpenClaimRec",
    "Recommendation",
    "choose",
    "may_clear",
]

#: The caller that clears the checks only a person's act clears.
_PERSON: PrincipalKind = "human"

_NOTHING_WHY = (
    "No open claim, no failing check you may clear, and no failing goal or open gap that is free."
)


@dataclass(frozen=True)
class GoalPick:
    """A failing goal as the recommendation needs it to start work, the sibling left out."""

    work_item: str
    question: str
    must_cite: tuple[str, ...]


@dataclass(frozen=True)
class GapPick:
    """An open gap as the recommendation needs it to start work."""

    work_item: str
    origin: str
    question: str


@dataclass(frozen=True, kw_only=True)
class _Rec:
    """What every recommendation names: whom it was judged for and one line of why."""

    judged_for: PrincipalKind
    why: str

    def __post_init__(self) -> None:
        if not self.why or "\n" in self.why:
            raise ValueError(
                f"a recommendation gives one non-empty line of reason; got {self.why!r}"
            )


@dataclass(frozen=True, kw_only=True)
class OpenClaimRec(_Rec):
    """Continue an open claim, on the branch that takes its writes."""

    work_item: str
    candidate: str


@dataclass(frozen=True, kw_only=True)
class CheckRec(_Rec):
    """Clear a failing check. Built only for a caller whose act clears it."""

    check: CheckId

    def __post_init__(self) -> None:
        super().__post_init__()
        if not may_clear(self.check, self.judged_for):
            raise ValueError(
                f"{self.check.value} is a person's act and cannot be recommended to {self.judged_for}"
            )


@dataclass(frozen=True, kw_only=True)
class GoalRec(_Rec):
    """Work the first failing goal that is not in flight."""

    work_item: str
    question: str
    must_cite: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class GapRec(_Rec):
    """Work the first open gap, in the bearing's order, that is not in flight."""

    work_item: str
    origin: str
    question: str


@dataclass(frozen=True, kw_only=True)
class NothingRec(_Rec):
    """Nothing to do for this caller, with the reason."""


type Recommendation = OpenClaimRec | CheckRec | GoalRec | GapRec | NothingRec


def may_clear(check: CheckId, kind: PrincipalKind) -> bool:
    """Whether a caller of this kind may take the check: anyone takes the open ones, a person all."""
    return CLEARED_BY[check] == "anyone" or kind == _PERSON


def choose(
    *,
    open_claims: Sequence[OpenClaim],
    failing_checks: Sequence[CheckId],
    goals: Iterable[GoalPick],
    gaps: Iterable[GapPick],
    in_flight: frozenset[str],
    judged_for: PrincipalKind,
) -> Recommendation:
    """The first of the owner's five answers that applies to a caller of this kind.

    ``open_claims`` come in the order ``flight.read_flight`` lists them (the claim whose newest
    commit is oldest first, ties by name), ``failing_checks`` in the health list's order,
    ``goals`` in the goal list's order and ``gaps`` in the gap bearing's order. ``in_flight``
    holds the case-folded names of the items someone already holds.
    """
    if open_claims:
        return _claim(open_claims[0], judged_for)
    for check in failing_checks:
        if may_clear(check, judged_for):
            return _check(check, judged_for)
    goal = next((pick for pick in goals if _is_free(pick.work_item, in_flight)), None)
    if goal is not None:
        return _goal(goal, judged_for)
    gap = next((pick for pick in gaps if _is_free(pick.work_item, in_flight)), None)
    if gap is not None:
        return _gap(gap, judged_for)
    return NothingRec(judged_for=judged_for, why=_NOTHING_WHY)


def _is_free(work_item: str, in_flight: frozenset[str]) -> bool:
    return work_item.casefold() not in in_flight


def _claim(claim: OpenClaim, judged_for: PrincipalKind) -> OpenClaimRec:
    why = (
        f"{claim.item} has an open claim, the oldest by its newest commit: "
        "continue it on its candidate, or end it."
    )
    return OpenClaimRec(
        judged_for=judged_for, why=why, work_item=claim.item, candidate=claim.branch
    )


def _check(check: CheckId, judged_for: PrincipalKind) -> CheckRec:
    if CLEARED_BY[check] == "human":
        why = f"{check.value} fails and clearing it is a person's act."
    else:
        why = f"{check.value} fails and you may clear it."
    return CheckRec(judged_for=judged_for, why=why, check=check)


def _goal(goal: GoalPick, judged_for: PrincipalKind) -> GoalRec:
    why = f"{goal.work_item} is the first failing goal in the goal list's order that is not in flight."
    return GoalRec(
        judged_for=judged_for,
        why=why,
        work_item=goal.work_item,
        question=goal.question,
        must_cite=goal.must_cite,
    )


def _gap(gap: GapPick, judged_for: PrincipalKind) -> GapRec:
    why = f"{gap.work_item} is the first open gap, in the bearing's order, that is not in flight."
    return GapRec(
        judged_for=judged_for,
        why=why,
        work_item=gap.work_item,
        origin=gap.origin,
        question=gap.question,
    )
