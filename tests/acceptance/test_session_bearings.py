"""Acceptance: a session's bearings, read in one call of ``begin``.

``begin`` answers eight bearings and one recommendation on the tool surface and on the command
line. Each bearing is a value or a stated state, never a missing field; a record that cannot be
read leaves every other bearing answered; and asking writes nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from drivers import session_world as world
from drivers.entry_points import Declaration
from drivers.goals_world import answer, call
from drivers.session_protocol import (
    BEARINGS,
    CLI,
    MCP,
    Reply,
    begin,
    bearings_answered,
    budget,
    claimed,
    commit_on_claim,
    failing_goals,
    hot_bearing,
    in_flight,
    open_gaps,
    progress_tail,
    published,
    recent_commits,
    recommendation,
    REFUSED_BY_THE_GATE,
    refusal_causes,
    refused_work,
)
from drivers.session_world import Gap, written_state
from drivers.vault_history import principal

A_PERSON = principal("human", "owner", "cli", "write-page")


def _answered(reply: Reply) -> Reply:
    assert not reply.refused, reply.text
    return reply


def _without_lane_hint(read: dict[str, Any]) -> dict[str, Any]:
    """A read's answer without the lane's routing hint, which is the lane's, not the read's."""
    return {key: value for key, value in read.items() if key != "next_stage"}


# --- every bearing, in one call -----------------------------------------------------------


@pytest.mark.parametrize("surface", [MCP, CLI])
def test_a_topic_holding_every_record_answers_all_eight_bearings_and_one_recommendation(
    surface: str, vault_config: Path, template_vault: Path
) -> None:
    world.journal(2)
    world.goals(2)
    world.hot_layer("Keep the bearings short.\n")
    world.gap_record(template_vault, [Gap("gap-a")])
    branch = claimed("free-item")
    commit_on_claim(template_vault, branch, f"{world.TOPIC}/held.md", at=world.day(3))

    reply = _answered(begin(surface=surface))

    assert bearings_answered(reply) == set(BEARINGS)
    assert recommendation(reply).kind in {"claim", "check", "goal", "gap", "nothing"}


def test_a_topic_with_no_records_answers_every_bearing_in_its_empty_state(
    vault_config: Path, template_vault: Path
) -> None:
    reply = _answered(begin())

    assert bearings_answered(reply) == set(BEARINGS)
    assert progress_tail(reply)["state"] == "absent"
    assert failing_goals(reply).state == "absent"
    assert hot_bearing(reply)["state"] == "absent"
    assert (open_gaps(reply).open_total, open_gaps(reply).items) == (0, [])
    assert budget(reply).state == "not tracked"
    flight = in_flight(reply)
    assert (flight.open_claims, flight.published, flight.refused) == ([], [], [])


def _journal_unreadable(vault: Path) -> None:
    world.journal_not_utf8(vault)


def _goal_list_unreadable(vault: Path) -> None:
    world.goal_list_malformed(vault)


@pytest.mark.parametrize(
    ("damage", "bearing"),
    [
        pytest.param(_journal_unreadable, "progress", id="journal-not-utf8"),
        pytest.param(_goal_list_unreadable, "goals", id="goal-list-malformed"),
    ],
)
def test_an_unreadable_record_reads_unreadable_with_its_reason_and_leaves_the_others_as_they_were(
    damage: Any, bearing: str, vault_config: Path, template_vault: Path
) -> None:
    world.hot_layer("A layer.\n")
    world.gap_record(template_vault, [Gap("gap-a")])
    readable = _answered(begin())

    damage(template_vault)
    damaged = _answered(begin())

    states = {"progress": progress_tail(damaged)["state"], "goals": failing_goals(damaged).state}
    assert states[bearing] == "unreadable"
    assert (progress_tail(damaged).get("reason"), failing_goals(damaged).reason) != (None, None)
    assert hot_bearing(damaged) == hot_bearing(readable)
    assert open_gaps(damaged) == open_gaps(readable)
    assert budget(damaged) == budget(readable)


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda vault: None, id="template"),
        pytest.param(lambda vault: world.journal(6), id="journal"),
        pytest.param(world.journal_not_utf8, id="journal-unreadable"),
        pytest.param(world.uncommitted_topic_change, id="uncommitted-change"),
        pytest.param(world.ignored_file_in_the_topic, id="ignored-file"),
        pytest.param(world.checkout_elsewhere, id="checkout-elsewhere"),
        pytest.param(world.merge_in_progress, id="merge-in-progress"),
        pytest.param(world.floor_above_the_build, id="floor-above"),
        pytest.param(world.arena_aborted, id="arena-aborted"),
    ],
)
def test_begin_writes_nothing(build: Any, vault_config: Path, template_vault: Path) -> None:
    build(template_vault)
    before = written_state(template_vault)

    begin()

    assert written_state(template_vault) == before


def test_an_unknown_topic_is_refused_topic_not_found_writing_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = written_state(template_vault)

    reply = begin(topic="no-such-topic")

    assert (reply.refused, reply.code) == (True, "TOPIC_NOT_FOUND")
    assert written_state(template_vault) == before


def test_an_installation_with_no_vault_configured_is_refused_not_configured(
    unconfigured_env: Path,
) -> None:
    reply = begin()

    assert (reply.refused, reply.code) == (True, "NOT_CONFIGURED")


@pytest.mark.parametrize(
    "declaration",
    [Declaration("human", "owner"), Declaration("agent", "coordinator"),
     Declaration("gate", "a-gate"), Declaration("policy", "a-policy")],
    ids=["human", "agent", "gate", "policy"],
)  # fmt: skip
def test_every_principal_kind_gets_the_bearings(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    assert not begin(declaration=declaration).refused


def test_a_principal_under_a_policy_granting_only_read_gets_the_bearings(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import policy_granting_only_read

    with policy_granting_only_read():
        assert not begin(declaration=Declaration("agent", "reader")).refused


# --- the progress tail and the hot layer, as their reads answer them ---------------------------


@pytest.mark.parametrize("state", ["absent", "present", "unreadable"])
def test_the_progress_tail_is_what_progress_read_answers_at_its_default_limit(
    state: str, vault_config: Path, template_vault: Path
) -> None:
    world.journal(6) if state != "absent" else None
    world.journal_not_utf8(template_vault) if state == "unreadable" else None
    read = answer(call("progress", "read"))
    assert read["state"] == state

    assert progress_tail(_answered(begin())) == _without_lane_hint(read)


def _hot_present(vault: Path) -> None:
    world.hot_layer("A layer for every session.\n")


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda vault: None, id="absent"),
        pytest.param(_hot_present, id="present"),
        pytest.param(world.hot_layer_over_the_cap, id="stored-over-the-cap"),
        pytest.param(world.hot_layer_not_utf8, id="unreadable"),
    ],
)
def test_the_hot_layer_is_what_hot_read_answers(
    build: Any, vault_config: Path, template_vault: Path
) -> None:
    build(template_vault)
    read = answer(call("hot", "read"))

    assert hot_bearing(_answered(begin())) == _without_lane_hint(read)


# --- recent commits --------------------------------------------------------------------------


def test_the_recent_commits_are_the_ten_newest_of_the_topic_newest_first(
    vault_config: Path, template_vault: Path
) -> None:
    topic_commits = world.mixed_history(template_vault)  # 15 of the topic, newest first

    commits = recent_commits(_answered(begin()))

    assert commits.state == "present"
    assert [line.sha for line in commits.items] == topic_commits[:10]


def test_a_commit_shows_its_principal_only_when_it_carries_a_principal_block(
    vault_config: Path, template_vault: Path
) -> None:
    world.mixed_history(template_vault)  # odd topic commits carry a person's block

    lines = recent_commits(_answered(begin())).items

    assert [(line.subject, line.principal) for line in lines[:2]] == [
        ("topic 15", ("human", "owner")),
        ("topic 14", None),
    ]
    assert lines[0].at.startswith("2026-11-15")


# --- failing goals -----------------------------------------------------------------------------


def test_twelve_goals_with_one_passing_read_counted_one_of_twelve_and_list_ten_failing_in_order(
    vault_config: Path, template_vault: Path
) -> None:
    ids = world.goals(12)
    world.goal_checked(ids[0], passes=True)
    for failed in (ids[3], ids[5], ids[7]):
        world.goal_checked(failed, passes=False)

    goals = failing_goals(_answered(begin()))

    assert (goals.state, goals.passing, goals.total, goals.failing) == ("counted", 1, 12, 11)
    assert [line.goal_id for line in goals.items] == ids[1:11]
    assert [line.rank for line in goals.items] == list(range(2, 12))


def test_a_listed_goal_shows_its_question_checks_run_and_last_verdict_when_it_has_one(
    vault_config: Path, template_vault: Path
) -> None:
    ids = world.goals(2)
    world.goal_checked(ids[0], passes=False)

    first, never = failing_goals(_answered(begin())).items

    assert (first.goal_id, first.checks_run, first.last_verdict is not None) == (ids[0], 1, True)
    assert first.question.startswith("What does the stored source say about workflow item 1")
    assert (never.checks_run, never.last_verdict, never.last_at) == (0, None, None)


@pytest.mark.parametrize("state", ["absent", "none_approved"])
def test_a_topic_without_approved_goals_says_approving_a_goal_list_is_a_persons_act(
    state: str, vault_config: Path, template_vault: Path
) -> None:
    world.none_approved() if state == "none_approved" else None

    goals = failing_goals(_answered(begin()))

    assert goals.state == state
    assert "person" in goals.words.lower() and "/knotica:charter" in goals.words


# --- open gaps ----------------------------------------------------------------------------------


GAPS = [
    Gap("gap-m1", quality_delta=-0.3),
    Gap("gap-m2", quality_delta=-0.1),
    Gap("gap-m0", quality_delta=-0.3),
    Gap("gap-rep", origin="reported", quality_delta=0.0, detected_at="2026-11-10T00:00:00Z"),
    Gap("gap-ret", origin="retracted", quality_delta=0.0, detected_at="2026-11-12T00:00:00Z"),
    Gap("gap-done", status="resolved"),
    Gap("gap-no", status="dismissed"),
]


def test_open_gaps_are_counted_by_origin_leaving_out_resolved_and_dismissed_ones(
    vault_config: Path, template_vault: Path
) -> None:
    world.gap_record(template_vault, GAPS, unreadable_lines=1)

    gaps = open_gaps(_answered(begin()))

    assert gaps.open_by_origin == {"measured": 3, "reported": 1, "retracted": 1}
    assert gaps.open_total == 5


def test_open_gaps_list_measured_by_size_then_unmeasured_newest_first_ties_by_id(
    vault_config: Path, template_vault: Path
) -> None:
    world.gap_record(template_vault, GAPS, unreadable_lines=1)

    listed = [line.gap_id for line in open_gaps(_answered(begin())).items]

    assert listed == ["gap-m0", "gap-m1", "gap-m2", "gap-ret", "gap-rep"]


# --- the budget -----------------------------------------------------------------------------------

AMOUNT_WORDS = ("remaining", "left", "spent", "balance")


def test_the_budget_is_not_tracked_and_gives_one_runs_ceilings_as_facts(
    vault_config: Path, template_vault: Path
) -> None:
    stated = budget(_answered(begin()))

    assert stated.state == "not tracked"
    assert stated.ceilings == {"tokens": 5_000_000, "usd": 10}
    assert all("run" in label.lower() for label in stated.labels.values()), stated.labels


def test_no_field_of_the_answer_is_named_as_an_amount_remaining_left_spent_or_a_balance(
    vault_config: Path, template_vault: Path
) -> None:
    keys = _keys(_answered(begin()).answer)

    assert [key for key in keys if any(word in key.lower() for word in AMOUNT_WORDS)] == []


def test_the_budget_is_the_same_on_the_lean_installation(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.session_protocol import begin_on_the_lean_installation

    lean, loaded = begin_on_the_lean_installation()

    assert loaded == []
    assert budget(_answered(lean)) == budget(_answered(begin(surface=CLI)))


def _keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [k for key, item in value.items() for k in [str(key), *_keys(item)]]
    if isinstance(value, list):
        return [k for item in value for k in _keys(item)]
    return []


# --- the work in flight ----------------------------------------------------------------------------


@pytest.fixture
def work_in_flight(vault_config: Path, template_vault: Path) -> dict[str, str]:
    """Two open claims (one holding two commits), one published item, one refused item."""
    holding = claimed("holding")
    commit_on_claim(
        template_vault, holding, f"{world.TOPIC}/h1.md", at=world.day(4), trailers=A_PERSON
    )
    commit_on_claim(template_vault, holding, f"{world.TOPIC}/h2.md", at=world.day(6))
    empty = claimed("empty")
    refused = refused_work(template_vault, "refused-item")
    waiting = published(template_vault, "waiting-item")
    return {"holding": holding, "empty": empty, "refused-item": refused, "waiting-item": waiting}


def test_the_work_in_flight_lists_each_item_under_its_state_with_its_branch(
    work_in_flight: dict[str, str],
) -> None:
    flight = in_flight(_answered(begin()))

    assert {(line.work_item, line.branch) for line in flight.open_claims} == {
        ("holding", work_in_flight["holding"]),
        ("empty", work_in_flight["empty"]),
    }
    assert [(line.work_item, line.branch) for line in flight.published] == [
        ("waiting-item", work_in_flight["waiting-item"])
    ]
    assert [(line.work_item, line.branch) for line in flight.refused] == [
        ("refused-item", work_in_flight["refused-item"])
    ]
    assert flight.totals == {"open": 2, "published": 1, "refused": 1}
    assert refusal_causes(_answered(begin())) == {"refused-item": REFUSED_BY_THE_GATE}  # fmt: skip


def test_a_claim_holding_commits_shows_its_count_its_first_principal_and_its_newest_time(
    work_in_flight: dict[str, str],
) -> None:
    by_item = {line.work_item: line for line in in_flight(_answered(begin())).open_claims}

    holding = by_item["holding"]
    assert (holding.commits, holding.first_principal) == (2, ("human", "owner"))
    assert holding.newest_at is not None and holding.newest_at.startswith("2026-11-06")
    assert by_item["empty"].commits == 0


def test_refused_work_claimed_again_no_longer_awaits_rework(
    work_in_flight: dict[str, str],
) -> None:
    claimed("refused-item")

    flight = in_flight(_answered(begin()))

    assert [line.work_item for line in flight.refused] == []
    assert "refused-item" in {line.work_item for line in flight.open_claims}
