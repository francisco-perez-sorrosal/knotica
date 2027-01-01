"""Acceptance: the instrument reads as it read before repairs existed, but for one thing.

Every stored score, baseline and band was taken with one instrument. Its fingerprint under the
packaged models and the score it gives to the same answers were recorded at commit e0750236, by
the run this scenario repeats; while both hold, old and new scores can be compared. A deliberate
change of the instrument moves both, and then this record moves with it.

The one thing is a judge's reply whose grade is not a finite number. It is a reply with no grade:
it is asked for once more, dropped when that fails too, and nothing else in it is read instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from drivers.entry_points import TOPIC
from drivers.evaluations import CliRun, command_text, run_knotica
from drivers.repair_models import ALL_GOOD, GOOD, JUDGE, Grade, Readers
from drivers.repair_world import DAMAGED, QUESTIONS, World, command, fallen_topic
from drivers.scripted_models import ScriptedModels

RECORDED_FINGERPRINT = "7246fa29156e652dfc6dfd237f3959a0ebc2df157ea3c13634de61c63594e15b"
RECORDED_SCORE = 0.85193


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


def test_the_packaged_models_and_the_same_answers_give_the_recorded_fingerprint_and_score(
    world: World,
) -> None:
    readers = Readers(world.questions, {DAMAGED: [{0: Grade(0.37, cites_well=False)}]})

    read = command(readers, "improve", "eval", "--topic", TOPIC, "--json").json()

    assert read["harness_version"] == RECORDED_FINGERPRINT
    assert read["scalar"] == pytest.approx(RECORDED_SCORE, abs=1e-9)


# ---------------------------------------------------------------------------
# A judge's reply whose grade is not a finite number
# ---------------------------------------------------------------------------


def _reply(grade: float | str, reasoning: str = "It says so.") -> str:
    return f'{{"reasoning": "{reasoning}", "score": {grade}}}'


WITH_NO_GRADE = pytest.param("I cannot say.", id="no grade, as today")
NOT_FINITE = [
    pytest.param(_reply("NaN"), id="not a number"),
    pytest.param(_reply("Infinity"), id="infinite"),
    pytest.param(_reply("-Infinity"), id="infinite below zero"),
    pytest.param(_reply("1e999"), id="too large to hold"),
    pytest.param(_reply("1" + "0" * 400), id="too large, written out"),
    pytest.param(_reply("NaN", "At best a score: 0.7."), id="a number in its reasoning"),
    pytest.param("Score: 0.25e999", id="first digits that look like a grade"),
]


def _graded(world: World, *replies: str) -> tuple[CliRun, int]:
    """One evaluation in which the judge says ``replies`` about the first answer, and how often
    it was asked about it."""
    readers = Readers(world.questions, {DAMAGED: [ALL_GOOD]}, judge_says={0: replies})
    run = run_knotica(cast(ScriptedModels, readers), "improve", "eval", "--topic", TOPIC, "--json")
    return run, sum(sent.question == 0 for sent in readers.meter.sent_to(JUDGE))


def _first_grade(run: CliRun) -> float:
    """The grade of the first answer, worked out from the mean over all of them."""
    assert run.exit_code == 0, command_text(run)
    mean = float(run.json()["components"]["qa_accuracy"])
    return round(mean * QUESTIONS - GOOD.accuracy * (QUESTIONS - 1), 6)


@pytest.mark.parametrize("reply", [WITH_NO_GRADE, *NOT_FINITE])
def test_a_reply_with_no_finite_grade_is_asked_for_once_more(world: World, reply: str) -> None:
    run, asked = _graded(world, reply, _reply(0.2), _reply(0.4), _reply(0.3))

    assert (_first_grade(run), asked) == (0.3, 4)


@pytest.mark.parametrize("reply", [WITH_NO_GRADE, *NOT_FINITE])
def test_a_reply_with_no_finite_grade_twice_is_dropped_and_the_others_count(
    world: World, reply: str
) -> None:
    run, asked = _graded(world, reply, reply, _reply(0.4), _reply(0.4))

    assert (_first_grade(run), asked) == (0.4, 4)


@pytest.mark.parametrize("reply", [WITH_NO_GRADE, *NOT_FINITE])
def test_an_answer_with_no_finite_grade_in_any_sample_ends_the_evaluation_without_a_score(
    world: World, reply: str
) -> None:
    run, asked = _graded(world, *[reply] * 6)

    assert (run.exit_code, asked, "scalar" in run.stdout) == (1, 6, False), command_text(run)


@pytest.mark.parametrize(
    ("reply", "grade"),
    [
        pytest.param(_reply(0.37), 0.37, id="a decimal"),
        pytest.param(_reply("3.7e-1"), 0.37, id="a power of ten"),
        pytest.param(_reply(1.5), 1.0, id="above 1"),
        pytest.param(_reply("1e300"), 1.0, id="far above 1"),
        pytest.param(_reply(-0.2), 0.0, id="below 0"),
        pytest.param("Score: 0.6", 0.6, id="outside the asked shape"),
    ],
)
def test_a_finite_grade_reads_as_it_did(world: World, reply: str, grade: float) -> None:
    run, asked = _graded(world, *[reply] * 3)

    assert (abs(_first_grade(run)), asked) == (grade, 3)
