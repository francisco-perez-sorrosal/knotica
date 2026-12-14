"""What a canary look prints of where the alarm stands now, beside what it decided itself.

A look records its own decision and then reads the topic's alarm as every report does. The table
labels the two lines ``this look`` and ``alarm now`` so that a quiet look beside a standing firing
cannot be mistaken for a cleared alarm, and ``--json`` carries the report object, as
``metrics_read`` does without its readings, beside the decision recorded. Every question, answer
and id here is invented.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from test_canary_alarm_on_read import fired, quiet
from test_canary_in_force import canary_id, parse_canary_line, write_canary
from test_canary_output import IDENTIFIERS, bare_fields
from test_canary_output_adoption import _open_fields, _own_values
from test_status_canary import TOPIC, World, build

from knotica.core.canary_words import fired_message
from knotica.core.records.canary import CanaryReading
from knotica.core.status_canary import metrics_canary
from knotica.evals.canary import alarm_tables
from knotica.evals.canary.alarm_tables import AlarmNow, LookStanding
from knotica.evals.canary.look_output import LookRecorded
from knotica.evals.canary.output import render
from knotica.evals.canary.seal import CanaryQuestion
from knotica.store import LocalFSStore

MARKER = "marker-of-a-canary-question-that-must-not-leave"
LABEL = "  alarm now          "
CENTRAL = {"detectable_loss", "detectable_loss_questions"}
FIRED_SENTENCE = (
    "The canary fell 3.4 standard errors below its baseline at main generation 7, "
    "while the main set's answers held against the main baseline's."
)


def standing_of(world: World) -> LookStanding:
    report = metrics_canary(LocalFSStore(world.root), TOPIC, world.loop)
    return LookStanding.of(report)


def shown(world: World, reading: CanaryReading) -> LookRecorded:
    """The look of ``reading`` as the command shows it: built from its record, then its standing."""
    return LookRecorded.from_record(reading, None).stood(standing_of(world))


def table(look: LookRecorded) -> list[str]:
    return render(look, False).stdout.splitlines()


def a_fired_world(root: Path) -> tuple[World, CanaryReading]:
    world = build(root)
    first = fired(1, 7, canary_manifest_sha=world.sha, standard_errors=-3.37)
    world.look(first)
    return world, first


def test_the_row_of_the_alarm_now_follows_the_look_s_own_decision(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)

    lines = table(shown(world, first))

    decision = next(i for i, line in enumerate(lines) if line.startswith("  this look "))
    assert lines[decision + 2].startswith(LABEL), lines


def test_a_fired_alarm_says_where_it_rests_and_that_it_stands_in_lower_case(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)

    lines = table(shown(world, first))

    assert f"{LABEL}fired, resting on reading {first.reading_id} at main" in lines


def test_the_sentence_is_the_words_module_s_for_the_standing_firing() -> None:
    assert fired_message(-3.37, 7, "held") == FIRED_SENTENCE


def test_a_quiet_look_beside_a_standing_firing_says_the_alarm_still_stands(
    tmp_path: Path,
) -> None:
    world, _ = a_fired_world(tmp_path)
    second = quiet(2, 7, canary_manifest_sha=world.sha)
    world.look(second)

    lines = table(shown(world, second))

    assert any(line.startswith("  this look") and "quiet --" in line for line in lines)
    assert any(line.startswith(f"{LABEL}fired, resting on") for line in lines), lines


def test_an_unarmed_alarm_names_its_reason_after_the_state(tmp_path: Path) -> None:
    world = build(tmp_path, main=False)
    only = quiet(1, 7, canary_manifest_sha=world.sha)
    world.look(only)

    lines = table(shown(world, only))

    assert [line for line in lines if line.startswith(f"{LABEL}unarmed (main-no-baseline): ")]


def test_a_look_with_no_standing_prints_no_row_of_the_alarm_now_and_no_canary_key(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)
    look = LookRecorded.from_record(first, None)

    assert not [line for line in table(look) if "alarm now" in line]
    assert "canary" not in json.loads(render(look, True).stdout)


def test_the_json_carries_the_canary_object_of_metrics_read_without_its_readings(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)
    expected = metrics_canary(LocalFSStore(world.root), TOPIC, world.loop)

    printed = json.loads(render(shown(world, first), True).stdout)

    assert printed["canary"] == {k: v for k, v in expected.items() if k != "readings"}
    assert printed["canary"]["alarm"]["state"] == "fired"
    assert printed["alarm"]["state"] == "fired"


def test_the_two_alarms_of_the_json_are_the_look_s_and_the_topic_s(tmp_path: Path) -> None:
    world, _ = a_fired_world(tmp_path)
    second = quiet(2, 7, canary_manifest_sha=world.sha)
    world.look(second)

    printed = json.loads(render(shown(world, second), True).stdout)

    assert (printed["alarm"]["state"], printed["canary"]["alarm"]["state"]) == ("quiet", "fired")


def test_only_the_conservative_loss_is_printed_in_either_form(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)
    look = shown(world, first)

    text = render(look, False).stdout + render(look, True).stdout

    assert not any(f'"{key}"' in text for key in CENTRAL)
    assert "detectable_loss_upper" in text
    assert "0.0500" not in render(look, False).stdout


def test_the_standing_is_parsed_once_into_the_alarm_s_own_value(tmp_path: Path) -> None:
    world, _ = a_fired_world(tmp_path)

    standing = standing_of(world)

    assert isinstance(standing.alarm_now, AlarmNow)
    assert standing.alarm_now.state == "fired"
    assert "readings" not in standing.canary


def test_a_canary_object_without_an_alarm_is_refused() -> None:
    with pytest.raises(ValueError, match="alarm"):
        LookStanding.of({"state": "frozen"})


def test_standing_a_look_changes_nothing_else_of_it(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)
    bare = LookRecorded.from_record(first, None)

    stood = bare.stood(standing_of(world))

    others = [f.name for f in dataclasses.fields(bare) if f.name != "standing"]
    assert [getattr(stood, n) for n in others] == [getattr(bare, n) for n in others]
    assert bare.standing is None


def test_no_field_of_the_look_or_its_standing_is_a_bare_string() -> None:
    assert bare_fields((LookRecorded,)) == []
    assert _open_fields() == []
    assert "LookStanding" in {cls.__name__ for cls in _own_values()}


def test_the_standing_is_declared_a_closed_kind_of_value() -> None:
    assert {alarm_tables.CanaryObject, LookStanding} <= IDENTIFIERS


def test_nothing_of_the_canary_set_reaches_either_stream_of_a_look(tmp_path: Path) -> None:
    world = build(tmp_path)
    body = write_canary(tmp_path, (_marked(1), _marked(2), _marked(3)))
    sha = hashlib.sha256(body.encode()).hexdigest()
    only = quiet(1, 7, canary_manifest_sha=sha)
    world.look(only)

    look = shown(world, only)

    assert MARKER not in render(look, False).stdout + render(look, False).stderr
    assert MARKER not in render(look, True).stdout + render(look, True).stderr


def _marked(number: int) -> CanaryQuestion:
    question, answer = f"{MARKER} {number}?", f"{MARKER} answer {number}."
    line = {
        "id": canary_id(question, answer),
        "question": question,
        "reference_answer": answer,
        "citation_key": f"smith2024-s{number:02d}",
        "support": f"{MARKER} support {number}",
    }
    return parse_canary_line(json.dumps(line), 1)
