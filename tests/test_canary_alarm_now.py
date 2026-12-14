"""What a look says of the alarm after it: which reading a firing rests on, and what a person does.

A look that leaves the alarm fired must not invite another paid look that cannot help: the row
``alarm now`` names the reading the firing rests on and its main generation, says that a look at the
same or a lower generation does not clear it, and the row after it says what to do. Every id and
number here is invented.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_canary_alarm_on_read import fired, quiet, unscored
from test_canary_output_alarm import a_fired_world, shown, standing_of, table
from test_status_canary import TOPIC, build

from knotica.core.canary_words import fired_fix, fired_standing
from knotica.core.records.canary import LookOutcome
from knotica.core.status_canary import metrics_canary
from knotica.evals.canary.alarm_tables import AlarmNow
from knotica.evals.canary.look_output import LookRecorded
from knotica.store import LocalFSStore

ALARM_NOW = "  alarm now          "
TO_DO = "  what to do         "
CONTINUED = " " * len(ALARM_NOW)
STANDS = "a look at the same or a lower generation does not clear it"
READING = "20261201T100000Z-00000001"


def rows_of(lines: list[str], label: str) -> str:
    """The text of the row that starts with ``label``, with its continuation lines joined by a space."""
    start = next(i for i, line in enumerate(lines) if line.startswith(label))
    text = [lines[start].removeprefix(label)]
    for line in lines[start + 1 :]:
        if not line.startswith(CONTINUED) or line[len(CONTINUED)] == " ":
            break
        text.append(line.strip())
    return " ".join(text)


def _squeezed(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_the_words_module_names_the_reading_and_the_generation_a_firing_rests_on() -> None:
    assert fired_standing((READING,), 7) == (
        f"fired, resting on reading {READING} at main generation 7: {STANDS}"
    )


def test_a_firing_that_rests_on_two_readings_names_both() -> None:
    other = "20261201T110000Z-00000002"

    sentence = fired_standing((READING, other), 7)

    assert f"readings {READING} and {other} at main generation 7" in sentence


@pytest.mark.parametrize("bad", ["a question's text", "", "canary-0123456789abcdef"])
def test_a_reading_that_is_not_an_id_cannot_be_put_in_a_sentence(bad: str) -> None:
    with pytest.raises(ValueError, match="reading"):
        fired_standing((bad,), 7)


def test_a_firing_names_no_reading_only_with_none() -> None:
    with pytest.raises(ValueError, match="reading"):
        fired_standing((), 7)


def test_a_fired_look_says_what_its_firing_rests_on_and_that_a_same_generation_look_cannot_clear_it(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)

    text = rows_of(table(shown(world, first)), ALARM_NOW)

    assert text == fired_standing((first.reading_id,), 7)


def test_a_quiet_look_at_the_firing_s_generation_names_the_reading_that_still_stands(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)
    second = quiet(2, 7, canary_manifest_sha=world.sha)
    world.look(second)

    lines = table(shown(world, second))

    assert rows_of(lines, "  this look          ").startswith("quiet --")
    assert rows_of(lines, ALARM_NOW) == fired_standing((first.reading_id,), 7)
    assert second.reading_id not in rows_of(lines, ALARM_NOW)


def test_every_look_that_leaves_the_alarm_fired_says_what_to_do(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)

    lines = table(shown(world, first))

    assert _squeezed(rows_of(lines, TO_DO)) == _squeezed(fired_fix())
    assert "does not clear it" in rows_of(lines, ALARM_NOW)


def test_the_row_that_says_what_to_do_follows_the_alarm_now_row(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)

    lines = table(shown(world, first))

    here = next(i for i, line in enumerate(lines) if line.startswith(ALARM_NOW))
    after = [line for line in lines[here + 1 :] if not line.startswith(CONTINUED)]
    assert after[0].startswith(TO_DO)


def test_a_look_that_leaves_no_firing_prints_no_row_of_what_to_do(tmp_path: Path) -> None:
    world = build(tmp_path)
    only = quiet(1, 7, canary_manifest_sha=world.sha)
    world.look(only)

    lines = table(shown(world, only))

    assert not [line for line in lines if line.startswith(TO_DO)]


def test_an_unscored_look_beside_a_standing_firing_says_the_alarm_stands_and_what_to_do(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)
    failed = unscored(2, LookOutcome.CEILING)
    world.look(failed)

    lines = table(LookRecorded.from_record(failed, None).stood(standing_of(world)))

    assert rows_of(lines, ALARM_NOW) == fired_standing((first.reading_id,), 7)
    assert _squeezed(rows_of(lines, TO_DO)) == _squeezed(fired_fix())


def test_an_unscored_look_with_no_firing_prints_no_alarm_row(tmp_path: Path) -> None:
    world = build(tmp_path)
    failed = unscored(1, LookOutcome.FAILED)
    world.look(failed)

    lines = table(LookRecorded.from_record(failed, None).stood(standing_of(world)))

    assert not [line for line in lines if "alarm now" in line or "what to do" in line]


def test_a_fired_row_is_wrapped_as_the_row_above_it_is(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)

    lines = table(shown(world, first))

    assert max(len(line) for line in lines if not line.startswith("  reading")) <= 90


def test_the_standing_of_a_firing_is_parsed_with_the_reading_the_generation_and_the_fix(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)

    alarm = standing_of(world).alarm_now

    assert (alarm.rests_on, alarm.generation, alarm.fix) == ((first.reading_id,), 7, fired_fix())


def test_a_fired_alarm_with_nothing_to_rest_on_is_refused() -> None:
    report = {"state": "fired", "message": "x", "generation": 7, "fix": "y", "rests_on": []}

    with pytest.raises(ValueError, match="rests on"):
        AlarmNow.of(report)


def test_the_json_carries_what_the_row_says_in_the_report_s_own_keys(tmp_path: Path) -> None:
    world, first = a_fired_world(tmp_path)

    report = metrics_canary(LocalFSStore(world.root), TOPIC, world.loop)["alarm"]

    assert isinstance(report, dict)
    assert report["rests_on"] == [first.reading_id]
    assert report["generation"] == 7
    assert report["fix"] == fired_fix()


def test_the_row_is_the_same_whichever_look_is_the_newest_that_leaves_the_firing(
    tmp_path: Path,
) -> None:
    world, first = a_fired_world(tmp_path)
    again = fired(2, 7, canary_manifest_sha=world.sha, standard_errors=-4.0)
    world.look(again)

    text = rows_of(table(shown(world, again)), ALARM_NOW)

    assert first.reading_id in text and again.reading_id in text
