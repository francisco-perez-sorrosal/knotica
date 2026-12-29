"""Acceptance: only a person lets a floor refuse work, with the topic's own figures in view.

The floors' switch of a topic previews by default and writes nothing until it is applied; an
apply is one commit recorded as the person's decision, and none when the topic already reads as
asked. Every other principal is refused in both modes. A topic reads on only when its record on
the default branch says so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.access_calls import vault_lock_held
from drivers.control_center import footprint
from drivers.entry_points import WIKI_STATUS_SUMMARY, Declaration, read_surface
from drivers.floors_answers import QUOTATIONS, TRACEABILITY
from drivers.floors_gate import evaluations, gate_only_run, work_candidate
from drivers.floors_shown import (
    AUDITS,
    FALSIFIER,
    INSTALLS,
    MET,
    NOT_CHECKED,
    NOT_MET,
    NOT_STATED,
    OFF,
    ON,
    PERSON,
    PLANTED_FAULTS,
    a_state_no_build_knows,
    floors_on_status,
    read_switch,
    records_of,
    switch,
    switch_path,
    switch_with_no_mode_given,
    switched,
    the_record_of,
)
from drivers.floors_world import (
    SHARED,
    adds_claim,
    adds_prose,
    head,
    plant,
    quotes,
    sound_vault,
    together,
    writes,
)
from drivers.metric_readout import MetricReading, read_metric
from drivers.session_protocol import APPLY, CLI, DRY_RUN, MCP, NOT_WORSE
from drivers.session_world import TOPIC, written_state
from drivers.unattended import autonomy_in_topic_status, build_at_format_level
from drivers.unattended import switched as loop_switched
from drivers.vault_history import principal_trailers
from support.vault import run_git
from drivers import UnboundDriverError

# Part two of the floors is not built yet, so the drivers these scenarios reach are unbound.
# Until the step that binds them, a scenario here may fail for that one cause and no other:
# any other failure is still a failure, and the guards that pass today keep running. The
# marker is removed by the step that binds the drivers.
pytestmark = pytest.mark.xfail(
    raises=UnboundDriverError,
    strict=False,
    reason="waits for part two of the floors, which binds this scenario's driver",
)

BOTH_SURFACES = pytest.mark.parametrize("surface", [MCP, CLI])
UNCITED = adds_claim("Nobody ever measured this at all.")
TWO_FAULTS = together(UNCITED, quotes('"The agent kept 24 notes in its store"'))
#: A writer floor no build of today reaches.
FAR_ABOVE = '{"writer_floor": 4000}'


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def changed_by(vault: Path, commit: str) -> set[str]:
    return set(run_git(vault, "show", "--name-only", "--format=", commit).split())


def human_touches() -> int:
    reading = read_metric(WIKI_STATUS_SUMMARY, read_surface(WIKI_STATUS_SUMMARY))
    assert isinstance(reading, MetricReading), reading
    return reading.human_touches


# --- the preview ----------------------------------------------------------------------------------


@BOTH_SURFACES
def test_the_preview_is_the_default_and_writes_nothing(vault: Path, surface: str) -> None:
    before = (written_state(vault), footprint(vault))

    answered = read_switch(switch_with_no_mode_given(ON, surface=surface))

    assert (answered.now, answered.asked, answered.committed) == (OFF, ON, False)
    assert (written_state(vault), footprint(vault)) == before


def test_the_preview_shows_the_topics_failed_verdicts_in_all_and_for_each_floor(
    vault: Path,
) -> None:
    for item, edit in {"a": TWO_FAULTS, "b": UNCITED, "c": adds_prose(SHARED)}.items():
        work_candidate(vault, item, edit)
    with evaluations(vault, NOT_WORSE):
        for _ in range(3):
            gate_only_run(vault)

    answered = read_switch(switch(ON))

    failed = {floor: count for floor, count in answered.failed_by_floor.items() if count}
    assert (answered.failed_in_all, failed) == (2, {TRACEABILITY: 2, QUOTATIONS: 1})


def test_the_preview_states_the_condition_for_turning_the_switch_on(vault: Path) -> None:
    condition = read_switch(switch(ON)).condition.lower()

    assert [word for word in ("replay", "audit", "fired") if word not in condition] == []


def test_the_preview_says_every_install_must_know_the_floors_before_a_switch_is_on(
    vault: Path,
) -> None:
    condition = read_switch(switch(ON)).condition.lower()

    assert "install" in condition, condition


@BOTH_SURFACES
def test_the_preview_shows_each_condition_and_whether_it_is_met(vault: Path, surface: str) -> None:
    answered = read_switch(switch(ON, surface=surface))

    assert {name: found.state for name, found in answered.conditions.items()} == {
        PLANTED_FAULTS: NOT_CHECKED,
        AUDITS: NOT_STATED,
        FALSIFIER: NOT_CHECKED,
        INSTALLS: NOT_CHECKED,
    }
    assert all(found.says for found in answered.conditions.values())
    assert "improve floors replay" in answered.conditions[AUDITS].says
    assert (answered.rules_version != "", answered.build != "") == (True, True)


@pytest.fixture
def two_failed_candidates(vault: Path) -> None:
    """Three judged candidates, two of which failed; the switch is still off."""
    for item, edit in {"a": TWO_FAULTS, "b": UNCITED, "c": adds_prose(SHARED)}.items():
        work_candidate(vault, item, edit)
    with evaluations(vault, NOT_WORSE):
        for _ in range(3):
            gate_only_run(vault)


@BOTH_SURFACES
@pytest.mark.parametrize(
    ("audited", "wrong", "state"),
    [
        pytest.param(2, 0, MET, id="all-audited-none-wrong"),
        pytest.param(1, 0, NOT_MET, id="one-not-audited"),
        pytest.param(2, 1, NOT_MET, id="one-wrong"),
    ],
)
def test_the_preview_shows_how_many_failed_verdicts_were_audited(
    vault: Path, two_failed_candidates: None, audited: int, wrong: int, state: str, surface: str
) -> None:
    before = written_state(vault)

    answered = read_switch(switch(ON, audited=audited, wrong=wrong, surface=surface))

    audits = answered.conditions[AUDITS]
    assert (audits.failed, audits.audited, audits.wrong) == (2, audited, wrong)
    assert audits.state == state
    assert written_state(vault) == before


def test_a_candidate_judged_twice_counts_once_among_the_failed(vault: Path) -> None:
    candidate = work_candidate(vault, "the-item", TWO_FAULTS)
    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)
        switched(ON)
        gate_only_run(vault)
    assert len(records_of(candidate)) == 2

    answered = read_switch(switch(OFF, audited=1, wrong=0))

    audits = answered.conditions[AUDITS]
    assert (audits.failed, audits.state) == (1, MET)


@pytest.mark.parametrize("stated", [{"audited": 2}, {"wrong": 0}], ids=str)
def test_one_number_of_the_audits_without_the_other_is_refused(
    vault: Path, stated: dict[str, int]
) -> None:
    assert switch(ON, declaration=PERSON, **stated).code == "INVALID_ARGUMENT"


# --- the apply ------------------------------------------------------------------------------------


@BOTH_SURFACES
def test_an_apply_makes_one_commit_of_the_persons_that_changes_the_switch_and_the_log_alone(
    vault: Path, surface: str
) -> None:
    before = head(vault)

    answered = read_switch(switch(ON, mode=APPLY, surface=surface))

    made = run_git(vault, "rev-list", f"{before}..HEAD").split()
    assert (answered.committed, len(made)) == (True, 1)
    assert dict(principal_trailers(vault, made[0]))["Knotica-Principal-Kind"] == "human"
    assert changed_by(vault, made[0]) - {"log.md"} == {switch_path()}
    assert floors_on_status().switch == ON


def test_an_unmet_condition_does_not_block_a_person(
    vault: Path, two_failed_candidates: None
) -> None:
    answered = read_switch(switch(ON, mode=APPLY, audited=1, wrong=1, declaration=PERSON))

    assert (answered.conditions[AUDITS].state, answered.committed) == (NOT_MET, True)
    assert floors_on_status().switch == ON


@pytest.mark.parametrize(
    ("stated", "kept"),
    [
        pytest.param({"audited": 2, "wrong": 0}, "2 audited, 0 wrong, rules ", id="stated"),
        pytest.param({}, "audits not stated", id="not-stated"),
    ],
)
def test_the_apply_keeps_the_stated_audits_in_its_commit(
    vault: Path, stated: dict[str, int], kept: str
) -> None:
    switch(ON, mode=APPLY, declaration=PERSON, **stated)

    title = run_git(vault, "log", "-1", "--format=%s")
    assert "floors switched on: " + kept in title


@pytest.mark.parametrize("state", [ON, OFF])
def test_an_apply_makes_no_commit_when_the_topic_already_reads_as_asked(
    vault: Path, state: str
) -> None:
    if state == ON:
        switched(ON)
    before = head(vault)

    answered = read_switch(switch(state, mode=APPLY))

    assert (answered.committed, head(vault)) == (False, before)


def test_a_switch_counts_as_one_human_touch(vault: Path) -> None:
    before = human_touches()

    switched(ON)

    assert human_touches() == before + 1


def test_the_floors_switch_and_the_loops_switch_never_change_each_other(vault: Path) -> None:
    loop_switched(TOPIC, "on")
    loops_own = autonomy_in_topic_status(TOPIC)
    assert floors_on_status().switch == OFF

    switched(ON)
    assert autonomy_in_topic_status(TOPIC) == loops_own

    loop_switched(TOPIC, "off")
    assert floors_on_status().switch == ON


# --- who may, and what is refused -----------------------------------------------------------------


@BOTH_SURFACES
@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_anyone_but_a_person_is_refused_in_both_modes_and_told_to_ask_the_person(
    vault: Path, kind: str, mode: str, surface: str
) -> None:
    before = footprint(vault)

    reply = switch(ON, mode=mode, declaration=Declaration(kind, "someone"), surface=surface)

    said = reply.text.lower()
    assert reply.refused and "access_denied" in said, reply.text
    assert "person" in said and "ask" in said, reply.text
    assert "principal_kind" not in said and "--principal-kind" not in said, reply.text
    assert footprint(vault) == before


def test_another_principal_is_refused_before_the_topic_is_even_looked_for(vault: Path) -> None:
    reply = switch(ON, topic="no-such-topic", declaration=Declaration("agent", "someone"))

    assert reply.code == "ACCESS_DENIED"


def test_an_unknown_topic_is_refused(vault: Path) -> None:
    assert switch(ON, topic="no-such-topic", declaration=PERSON).code == "TOPIC_NOT_FOUND"


def test_a_build_below_the_vaults_writer_floor_is_refused(vault: Path) -> None:
    with build_at_format_level(1):
        plant(vault, writes(".knotica/format.json", FAR_ABOVE))

        reply = switch(ON, mode=APPLY, declaration=PERSON)

    assert reply.code == "WRITER_FLOOR"


def test_an_apply_under_a_held_lock_is_refused(vault: Path) -> None:
    with vault_lock_held(vault):
        reply = switch(ON, mode=APPLY, declaration=PERSON)

    assert reply.code == "LOCK_BUSY"


def test_an_apply_over_a_stored_switch_that_cannot_be_read_is_refused_and_keeps_it(
    vault: Path,
) -> None:
    plant(vault, writes(switch_path(), b"{ not json"))

    reply = switch(ON, mode=APPLY, declaration=PERSON)

    assert reply.code == "RECORD_UNREADABLE"
    assert (vault / switch_path()).read_bytes() == b"{ not json"


# --- how a topic reads ----------------------------------------------------------------------------


def test_a_topic_with_no_record_reads_off(vault: Path) -> None:
    assert floors_on_status().switch == OFF


@pytest.mark.parametrize("stored", ["not json", "a state this build does not know"])
def test_a_record_that_does_not_say_on_reads_off(vault: Path, stored: str) -> None:
    content = b"{ not json" if stored == "not json" else a_state_no_build_knows()
    plant(vault, writes(switch_path(), content))

    assert floors_on_status().switch == OFF


def test_a_switch_that_is_not_on_the_default_branch_is_not_read(vault: Path) -> None:
    switched(ON)
    on = (vault / switch_path()).read_bytes()
    switched(OFF)

    (vault / switch_path()).write_bytes(on)  # never committed

    assert floors_on_status().switch == OFF


def test_a_verdict_records_the_switch_as_it_read_when_the_candidate_was_judged(
    vault: Path,
) -> None:
    candidate = work_candidate(vault, "the-item", adds_prose())
    switched(ON)
    with evaluations(vault, NOT_WORSE):
        gate_only_run(vault)

    switched(OFF)

    assert the_record_of(candidate).switch == ON
