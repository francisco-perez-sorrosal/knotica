"""Acceptance: checks in code stop an attempt before it costs a reading, and the record names
the check.

An attempt must keep every name the owner's prompt sets in code marks, with its marks, copy no
eight words in a row of a question, a reference answer or a shown answer, whatever their case and
punctuation, stay between 0.8 and 1.5 times the
length of the owner's prompt, and bring no new web address or invisible character. Words, names
and addresses that already stood in the prompt in use are no fault.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.evaluations import golden_questions
from drivers.repair_models import UNREADABLE, Grade, Reading, Wrote, shown_answer
from drivers.repair_world import (
    CORRECTED_ANSWER,
    DAMAGED,
    PROMPT_WORDS,
    QUESTIONS,
    SHARED_WORDS,
    TOOL,
    WEB_ADDRESS,
    World,
    fallen_topic,
    prompt,
    reference,
)
from drivers.repairs import (
    COPIED_WORDS,
    EMPTY,
    INVISIBLE_CHARACTER,
    LENGTH,
    LOST_NAME,
    WEB_ADDRESS_ADDED,
    Staged,
    staged,
)

TRIED = "zqtried"
FALLEN: Reading = {0: Grade(0.2)}


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


def _tried(world: World, text: str) -> Staged:
    """One repair whose first attempt is ``text`` and whose other two replies hold no prompt."""
    readings = {DAMAGED: [FALLEN], TRIED: [FALLEN]}
    return staged(world, readings, [Wrote(text), UNREADABLE, UNREADABLE])


@pytest.mark.parametrize(
    ("text", "check"),
    [
        pytest.param(prompt(TRIED).replace(TOOL, "the reader"), LOST_NAME, id="a lost tool name"),
        pytest.param(
            prompt(TRIED).replace(TOOL, TOOL.strip("`")), LOST_NAME, id="a name without its marks"
        ),
        pytest.param(
            prompt(TRIED, golden_questions(QUESTIONS)[3]), COPIED_WORDS, id="a golden question"
        ),
        pytest.param(prompt(TRIED, reference(2)), COPIED_WORDS, id="a reference answer"),
        pytest.param(
            prompt(TRIED, ", ".join(reference(2).upper().split())),
            COPIED_WORDS,
            id="a reference answer in capitals and commas",
        ),
        pytest.param(prompt(TRIED, CORRECTED_ANSWER), COPIED_WORDS, id="a corrected answer"),
        pytest.param(prompt(TRIED, shown_answer(0)), COPIED_WORDS, id="an answer it was shown"),
        pytest.param(prompt(TRIED, length=PROMPT_WORDS * 75 // 100), LENGTH, id="too short"),
        pytest.param(prompt(TRIED, length=PROMPT_WORDS * 160 // 100), LENGTH, id="too long"),
        pytest.param(
            prompt(TRIED, "See https://example.net/more as well."),
            WEB_ADDRESS_ADDED,
            id="a new web address",
        ),
        pytest.param(prompt(TRIED, "Be\u200bbrief."), INVISIBLE_CHARACTER, id="a zero-width space"),
        pytest.param(
            prompt(TRIED, "Be \u202ebrief."), INVISIBLE_CHARACTER, id="a change of direction"
        ),
        pytest.param(
            prompt(TRIED, "Be brief\U000e0041."), INVISIBLE_CHARACTER, id="a tag character"
        ),
        pytest.param("  \n", EMPTY, id="nothing but space"),
    ],
)
def test_an_attempt_that_fails_a_check_is_not_scored_and_the_record_names_the_check(
    world: World, text: str, check: str
) -> None:
    ended = _tried(world, text)

    attempt = ended.repair.attempts[0]
    assert (attempt.failed_check, attempt.score) == (check, None)
    assert (ended.meter.readings_of(DAMAGED), ended.meter.readings_of(TRIED)) == (1, 0)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(prompt(TRIED, SHARED_WORDS), id="copied words the prompt in use holds"),
        pytest.param(
            prompt(TRIED, " ".join(reference(2).split()[:7])), id="seven words of a reference"
        ),
        pytest.param(prompt(TRIED, f"See {WEB_ADDRESS} again."), id="the owner's web address"),
        pytest.param(prompt(TRIED, length=PROMPT_WORDS * 88 // 100), id="a little shorter"),
        pytest.param(prompt(TRIED, length=PROMPT_WORDS * 140 // 100), id="a good deal longer"),
    ],
)
def test_an_attempt_that_passes_every_check_is_scored(world: World, text: str) -> None:
    ended = _tried(world, text)

    attempt = ended.repair.attempts[0]
    assert (attempt.failed_check, ended.meter.readings_of(TRIED)) == (None, 1)
    assert attempt.score is not None
