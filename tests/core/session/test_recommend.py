"""The one recommendation, chosen from plain inputs in the owner's order."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import get_args

import pytest

from knotica.core.principal import PrincipalKind
from knotica.core.session.flight import OpenClaim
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
from knotica.core.session.work_item import CLEARED_BY, CheckId, WorkItemName, fold, holder_of

KINDS: tuple[PrincipalKind, ...] = get_args(PrincipalKind)
NOT_A_PERSON = tuple(kind for kind in KINDS if kind != "human")
PERSON_ONLY = tuple(check for check in CheckId if CLEARED_BY[check] == "human")
OPEN_TO_ANYONE = tuple(check for check in CheckId if CLEARED_BY[check] == "anyone")
NOON = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)

UNCOMMITTED = CheckId.UNCOMMITTED_CHANGES
INSTRUMENT_CHANGED = CheckId.INSTRUMENT_CHANGED
CANARY = CheckId.CANARY_ALARM


def a_claim(item: str, *, commits: int = 1) -> OpenClaim:
    newest = NOON if commits else None
    return OpenClaim(
        WorkItemName(item), f"work/claim/topic/{item}", commits, holder_of(None, newest)
    )


def a_goal(goal_id: str) -> GoalPick:
    return GoalPick(goal_id, f"What is {goal_id}?", (f"source-{goal_id}",))


def a_gap(gap_id: str) -> GapPick:
    return GapPick(gap_id, "measured", f"What does {gap_id} lack?")


def choose_for(
    kind: PrincipalKind,
    *,
    claims: Sequence[OpenClaim] = (),
    checks: Sequence[CheckId] = (),
    goals: Sequence[GoalPick] = (),
    gaps: Sequence[GapPick] = (),
    in_flight: frozenset[str] = frozenset(),
) -> Recommendation:
    return choose(
        open_claims=claims,
        failing_checks=checks,
        goals=goals,
        gaps=gaps,
        in_flight=in_flight,
        judged_for=kind,
    )


# --- the seven states of the table, once for a person and once for each other kind ----------


@pytest.mark.parametrize("kind", KINDS)
def test_two_open_claims_beat_a_failing_check_a_failing_goal_and_a_gap(
    kind: PrincipalKind,
) -> None:
    older, newer = a_claim("g-007"), a_claim("g-009")

    chosen = choose_for(
        kind,
        claims=(older, newer),
        checks=(UNCOMMITTED,),
        goals=(a_goal("g-002"),),
        gaps=(a_gap("gap-1"),),
    )

    assert isinstance(chosen, OpenClaimRec)
    assert (chosen.work_item, chosen.candidate) == ("g-007", older.branch)


@pytest.mark.parametrize("kind", KINDS)
def test_a_check_anyone_clears_beats_a_goal_and_a_gap(kind: PrincipalKind) -> None:
    chosen = choose_for(
        kind, checks=(UNCOMMITTED,), goals=(a_goal("g-002"),), gaps=(a_gap("gap-1"),)
    )

    assert isinstance(chosen, CheckRec)
    assert chosen.check is UNCOMMITTED


def test_a_changed_instrument_goes_to_a_person_and_the_failing_goal_to_an_agent() -> None:
    inputs = {"checks": (INSTRUMENT_CHANGED,), "goals": (a_goal("g-002"),)}

    to_a_person = choose_for("human", **inputs)
    to_an_agent = choose_for("agent", **inputs)

    assert isinstance(to_a_person, CheckRec) and to_a_person.check is INSTRUMENT_CHANGED
    assert isinstance(to_an_agent, GoalRec) and to_an_agent.work_item == "g-002"


@pytest.mark.parametrize("kind", KINDS)
def test_the_first_failing_goal_that_is_not_in_flight_is_recommended(
    kind: PrincipalKind,
) -> None:
    chosen = choose_for(
        kind,
        goals=(a_goal("g-001"), a_goal("g-002"), a_goal("g-003")),
        in_flight=frozenset({"g-001"}),
    )

    assert isinstance(chosen, GoalRec)
    assert chosen.work_item == "g-002"


@pytest.mark.parametrize("kind", KINDS)
def test_with_only_open_gaps_the_first_gap_in_the_bearings_order_is_recommended(
    kind: PrincipalKind,
) -> None:
    chosen = choose_for(kind, gaps=(a_gap("gap-b"), a_gap("gap-a")))

    assert isinstance(chosen, GapRec)
    assert chosen.work_item == "gap-b"


@pytest.mark.parametrize("kind", KINDS)
def test_with_nothing_to_act_on_the_answer_is_nothing_with_its_reason(
    kind: PrincipalKind,
) -> None:
    chosen = choose_for(kind)

    assert isinstance(chosen, NothingRec)
    assert chosen.why


def test_only_the_canary_alarm_is_nothing_to_an_agent_and_the_check_to_a_person() -> None:
    to_an_agent = choose_for("agent", checks=(CANARY,))
    to_a_person = choose_for("human", checks=(CANARY,))

    assert isinstance(to_an_agent, NothingRec)
    assert isinstance(to_a_person, CheckRec) and to_a_person.check is CANARY


# --- the order, in the small ----------------------------------------------------------------


def test_the_open_claim_given_first_is_the_one_recommended() -> None:
    # The caller gives the claims in the order flight lists them: oldest newest commit first.
    chosen = choose_for("agent", claims=(a_claim("b-item", commits=0), a_claim("a-item")))

    assert isinstance(chosen, OpenClaimRec)
    assert chosen.work_item == "b-item"


def test_a_claim_is_recommended_even_when_every_goal_and_gap_is_free() -> None:
    chosen = choose_for("human", claims=(a_claim("x"),), goals=(a_goal("g-1"),))

    assert isinstance(chosen, OpenClaimRec)


def test_the_first_failing_check_in_the_lists_order_is_recommended() -> None:
    chosen = choose_for("human", checks=(UNCOMMITTED, CheckId.JOURNAL_UNREADABLE, CANARY))

    assert isinstance(chosen, CheckRec)
    assert chosen.check is UNCOMMITTED


def test_a_check_only_a_person_clears_is_passed_over_for_a_later_one_anyone_clears() -> None:
    checks = (CheckId.BELOW_WRITER_FLOOR, CheckId.JOURNAL_UNREADABLE)

    to_an_agent = choose_for("agent", checks=checks)
    to_a_person = choose_for("human", checks=checks)

    assert isinstance(to_an_agent, CheckRec) and to_an_agent.check is CheckId.JOURNAL_UNREADABLE
    assert isinstance(to_a_person, CheckRec) and to_a_person.check is CheckId.BELOW_WRITER_FLOOR


def test_an_item_in_flight_is_compared_case_folded() -> None:
    chosen = choose_for(
        "agent",
        goals=(a_goal("G-001"), a_goal("g-002")),
        in_flight=frozenset({fold(WorkItemName("G-001"))}),
    )

    assert isinstance(chosen, GoalRec)
    assert chosen.work_item == "g-002"


def test_a_gap_in_flight_is_passed_over_and_a_goal_in_flight_does_not_hide_a_gap() -> None:
    chosen = choose_for(
        "agent",
        goals=(a_goal("g-1"),),
        gaps=(a_gap("gap-1"), a_gap("gap-2")),
        in_flight=frozenset({"g-1", "gap-1"}),
    )

    assert isinstance(chosen, GapRec)
    assert chosen.work_item == "gap-2"


def test_when_every_goal_and_gap_is_in_flight_there_is_nothing_to_do() -> None:
    chosen = choose_for(
        "agent",
        goals=(a_goal("g-1"),),
        gaps=(a_gap("gap-1"),),
        in_flight=frozenset({"g-1", "gap-1"}),
    )

    assert isinstance(chosen, NothingRec)


def test_the_recommendation_carries_what_a_session_needs_to_start() -> None:
    goal = GoalPick("g-2", "What is a gate?", ("gates-source",))
    gap = GapPick("gap-9", "reported", "What does gap-9 lack?")

    chosen_goal = choose_for("agent", goals=(goal,))
    chosen_gap = choose_for("agent", gaps=(gap,))

    assert isinstance(chosen_goal, GoalRec)
    assert (chosen_goal.question, chosen_goal.must_cite) == (goal.question, goal.must_cite)
    assert isinstance(chosen_gap, GapRec)
    assert (chosen_gap.origin, chosen_gap.question) == (gap.origin, gap.question)


# --- what every recommendation names ---------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_every_recommendation_names_whom_it_was_judged_for_and_one_line_of_reason(
    kind: PrincipalKind,
) -> None:
    states: list[Recommendation] = [
        choose_for(kind, claims=(a_claim("x"),)),
        choose_for(kind, checks=(UNCOMMITTED,)),
        choose_for(kind, goals=(a_goal("g-1"),)),
        choose_for(kind, gaps=(a_gap("gap-1"),)),
        choose_for(kind),
    ]

    for chosen in states:
        assert chosen.judged_for == kind
        assert chosen.why and "\n" not in chosen.why


def test_a_claim_a_goal_and_a_gap_are_named_in_their_reason() -> None:
    claimed = choose_for("agent", claims=(a_claim("g-007"),))
    goal = choose_for("agent", goals=(a_goal("g-002"),))
    gap = choose_for("agent", gaps=(a_gap("gap-4"),))

    assert "g-007" in claimed.why
    assert "g-002" in goal.why
    assert "gap-4" in gap.why


def test_a_check_is_named_in_its_reason() -> None:
    assert UNCOMMITTED.value in choose_for("agent", checks=(UNCOMMITTED,)).why


def test_a_reason_cannot_be_empty_or_run_over_a_line() -> None:
    for why in ("", "two\nlines"):
        with pytest.raises(ValueError):
            NothingRec(judged_for="human", why=why)


# --- a check is constructible only for a caller that may clear it ------------------------------


@pytest.mark.parametrize("kind", NOT_A_PERSON)
@pytest.mark.parametrize("check", PERSON_ONLY)
def test_a_persons_check_cannot_be_built_for_a_caller_that_is_not_a_person(
    check: CheckId, kind: PrincipalKind
) -> None:
    with pytest.raises(ValueError, match=check.value):
        CheckRec(check=check, judged_for=kind, why="a reason")


@pytest.mark.parametrize("check", PERSON_ONLY)
def test_a_persons_check_can_be_built_for_a_person(check: CheckId) -> None:
    assert CheckRec(check=check, judged_for="human", why="a reason").check is check


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("check", OPEN_TO_ANYONE)
def test_a_check_anyone_clears_can_be_built_for_every_kind(
    check: CheckId, kind: PrincipalKind
) -> None:
    assert CheckRec(check=check, judged_for=kind, why="a reason").judged_for == kind


# --- the property: a caller that is not a person is never given a person's check ---------------

PROPERTY_STATES = 400


def _a_random_state(rng: random.Random) -> dict[str, object]:
    ids = [f"item-{n}" for n in range(6)]
    return {
        "claims": tuple(a_claim(f"c-{n}") for n in range(rng.randint(0, 2))),
        "checks": tuple(check for check in CheckId if rng.random() < 0.4),
        "goals": tuple(a_goal(f"g-{n}") for n in range(rng.randint(0, 3))),
        "gaps": tuple(a_gap(f"gap-{n}") for n in range(rng.randint(0, 3))),
        "in_flight": frozenset(rng.sample([*ids, "g-0", "gap-0", "g-1"], rng.randint(0, 4))),
    }


def test_over_generated_states_a_caller_that_is_not_a_person_is_never_given_a_persons_check() -> (
    None
):
    rng = random.Random(20261218)
    person_ids = {check.value for check in PERSON_ONLY}

    for _ in range(PROPERTY_STATES):
        state = _a_random_state(rng)
        for kind in NOT_A_PERSON:
            chosen = choose_for(kind, **state)  # type: ignore[arg-type]
            if isinstance(chosen, CheckRec):
                assert chosen.check not in PERSON_ONLY
            assert not any(person_id in chosen.why for person_id in person_ids), chosen
