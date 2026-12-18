"""Acceptance: the quick health check and the one recommended work item of ``begin``.

The health check answers twelve checks in a fixed order, each with whose act clears it and
its fix; checks 7 to 12 fail exactly when the attention rule raises their signal. The
recommendation follows the owner's order (an open claim, a check the caller may act on, a free
failing goal, a free open gap, nothing) and never asks a caller that is not a person for a
person's act.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from drivers import session_world as world
from drivers.entry_points import Declaration
from drivers.session_protocol import (
    PERSONS_CHECKS,
    Reply,
    begin,
    claimed,
    commit_on_claim,
    health,
    open_gaps,
    published,
    recommendation,
    refused_work,
)
from drivers.session_world import Gap

AN_AGENT = Declaration("agent", "coordinator")
A_PERSON = Declaration("human", "owner")
NOT_PEOPLE = [AN_AGENT, Declaration("gate", "a-gate"), Declaration("policy", "a-policy")]


def _answered(reply: Reply) -> Reply:
    assert not reply.refused, reply.text
    return reply


def _refused_work_of_the_topic(vault: Path) -> None:
    refused_work(vault, "refused-item")


#: Each check's place in the list, the builder that makes only it hold, and whose act clears it.
CONDITIONS: dict[int, tuple[Callable[[Path], None], str]] = {
    1: (world.checkout_elsewhere, "anyone"),
    2: (world.merge_in_progress, "anyone"),
    3: (world.uncommitted_topic_change, "anyone"),
    4: (world.floor_above_the_build, "person"),
    5: (world.journal_not_utf8, "anyone"),
    6: (_refused_work_of_the_topic, "anyone"),
    7: (world.refused_source_candidate, "anyone"),
    8: (world.arena_aborted, "anyone"),
    9: (world.baseline_unreachable, "person"),
    10: (world.instrument_changed, "person"),
    11: (world.canary_alarm, "person"),
    12: (world.unattended_commits, "person"),
}
SIGNAL_OF = {7: "refused_rework", 8: "arena_aborted", 9: "baseline_unreachable",
             10: "instrument_changed", 11: "canary_alarm", 12: "unattended_commits"}  # fmt: skip


# --- the health check ----------------------------------------------------------------------


def test_a_vault_with_no_condition_holding_shows_all_twelve_checks_ok(
    vault_config: Path, template_vault: Path
) -> None:
    checks = health(_answered(begin()))

    assert [check.ok for check in checks] == [True] * 12


@pytest.mark.parametrize("place", sorted(CONDITIONS))
def test_a_vault_where_only_one_condition_holds_fails_exactly_that_check_in_its_place(
    place: int, vault_config: Path, template_vault: Path
) -> None:
    build, _ = CONDITIONS[place]
    build(template_vault)

    checks = health(_answered(begin()))

    assert [n for n, check in enumerate(checks, start=1) if not check.ok] == [place]


@pytest.mark.parametrize("place", sorted(CONDITIONS))
def test_a_failing_check_says_whose_act_clears_it_and_gives_its_fix(
    place: int, vault_config: Path, template_vault: Path
) -> None:
    build, clearer = CONDITIONS[place]
    build(template_vault)

    failing = health(_answered(begin()))[place - 1]

    assert (failing.ok, failing.cleared_by) == (False, clearer)
    assert failing.fix.strip(), "a failing check must give its fix in words"


@pytest.mark.parametrize("place", sorted(SIGNAL_OF))
def test_checks_seven_to_twelve_fail_exactly_when_the_attention_rule_raises_their_signal(
    place: int, vault_config: Path, template_vault: Path
) -> None:
    CONDITIONS[place][0](template_vault)
    raised = world.signal_kinds()

    checks = health(_answered(begin()))

    assert {SIGNAL_OF[n] for n in SIGNAL_OF if not checks[n - 1].ok} == set(raised) & set(
        SIGNAL_OF.values()
    )


def test_a_vault_raising_no_signal_fails_none_of_checks_seven_to_twelve(
    vault_config: Path, template_vault: Path
) -> None:
    assert world.signal_kinds() == []

    checks = health(_answered(begin()))

    assert [check.ok for check in checks[6:]] == [True] * 6


# --- the recommendation, state by state --------------------------------------------------------


def _two_claims_and_everything_else(vault: Path) -> str:
    """Two open claims (``older`` newest-committed first), an uncommitted topic file, a failing
    goal and an open gap. The work-item name of the claim to recommend."""
    older = claimed("zz-older")
    commit_on_claim(vault, older, f"{world.TOPIC}/older.md", at=world.day(2))
    newer = claimed("aa-newer")
    commit_on_claim(vault, newer, f"{world.TOPIC}/newer.md", at=world.day(9))
    world.goals(1)
    world.gap_record(vault, [Gap("gap-a")])
    world.uncommitted_topic_change(vault)
    return "zz-older"


@pytest.mark.parametrize("declaration", [AN_AGENT, A_PERSON], ids=["agent", "person"])
def test_open_claims_come_first_the_one_with_the_older_newest_commit(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    expected = _two_claims_and_everything_else(template_vault)

    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert (chosen.kind, chosen.work_item) == ("claim", expected)


@pytest.mark.parametrize("declaration", [AN_AGENT, A_PERSON], ids=["agent", "person"])
def test_without_a_claim_an_uncommitted_topic_file_comes_before_goals_and_gaps(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    world.goals(1)
    world.gap_record(template_vault, [Gap("gap-a")])
    world.uncommitted_topic_change(template_vault)

    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert (chosen.kind, chosen.check) == ("check", 3)


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [(AN_AGENT, ("goal", "g-001", None)), (A_PERSON, ("check", None, 10))],
    ids=["agent", "person"],
)
def test_a_changed_instrument_is_recommended_to_a_person_and_the_failing_goal_to_an_agent(
    declaration: Declaration, expected: tuple, vault_config: Path, template_vault: Path
) -> None:
    world.goals(1)
    world.instrument_changed(template_vault)

    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert (chosen.kind, chosen.work_item, chosen.check) == expected


@pytest.mark.parametrize("declaration", [AN_AGENT, A_PERSON], ids=["agent", "person"])
def test_the_first_failing_goal_that_is_not_in_flight_is_recommended(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    first, second, _ = world.goals(3)
    published(template_vault, first)

    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert (chosen.kind, chosen.work_item) == ("goal", second)


@pytest.mark.parametrize("declaration", [AN_AGENT, A_PERSON], ids=["agent", "person"])
def test_with_only_open_gaps_the_first_gap_in_the_bearings_order_is_recommended(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    world.gap_record(template_vault, [Gap("gap-small", quality_delta=-0.1), Gap("gap-big")])
    reply = _answered(begin(declaration=declaration))

    chosen = recommendation(reply)

    assert (chosen.kind, chosen.work_item) == ("gap", open_gaps(reply).items[0].gap_id)


def test_a_gap_in_flight_is_passed_over_for_the_next_one_in_order(
    vault_config: Path, template_vault: Path
) -> None:
    world.gap_record(template_vault, [Gap("gap-small", quality_delta=-0.1), Gap("gap-big")])
    published(template_vault, "gap-big")

    chosen = recommendation(_answered(begin(declaration=AN_AGENT)))

    assert (chosen.kind, chosen.work_item) == ("gap", "gap-small")


@pytest.mark.parametrize("declaration", [AN_AGENT, A_PERSON], ids=["agent", "person"])
def test_with_nothing_to_do_the_answer_is_nothing_with_its_reason(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert (chosen.kind, chosen.work_item) == ("nothing", None)
    assert chosen.reason.strip()


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [(AN_AGENT, ("nothing", None)), (A_PERSON, ("check", 11))],
    ids=["agent", "person"],
)
def test_a_fired_canary_alarm_is_recommended_only_to_a_person_and_shown_to_everyone(
    declaration: Declaration, expected: tuple, vault_config: Path, template_vault: Path
) -> None:
    world.canary_alarm(template_vault)
    reply = _answered(begin(declaration=declaration))

    chosen = recommendation(reply)

    assert (chosen.kind, chosen.check) == expected
    assert health(reply)[10].ok is False


# --- what every recommendation names ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("declaration", "judged_for"),
    [(AN_AGENT, "agent"), (A_PERSON, "human"), (None, "human")],
    ids=["agent", "person", "undeclared"],
)
def test_a_recommendation_names_its_kind_its_item_one_line_of_reason_and_whom_it_was_judged_for(
    declaration: Declaration | None, judged_for: str, vault_config: Path, template_vault: Path
) -> None:
    (goal_id,) = world.goals(1)

    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert (chosen.kind, chosen.work_item, chosen.judged_for) == ("goal", goal_id, judged_for)
    assert chosen.reason.strip() and "\n" not in chosen.reason.strip()


@pytest.mark.parametrize("place", sorted(CONDITIONS))
@pytest.mark.parametrize("declaration", NOT_PEOPLE, ids=["agent", "gate", "policy"])
def test_a_caller_that_is_not_a_person_is_never_recommended_a_persons_check(
    place: int, declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    CONDITIONS[place][0](template_vault)

    chosen = recommendation(_answered(begin(declaration=declaration)))

    assert chosen.check not in PERSONS_CHECKS, chosen
