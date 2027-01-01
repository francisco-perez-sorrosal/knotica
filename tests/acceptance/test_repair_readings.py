"""Acceptance: a repair reads the prompt in use first, always at one commit, and blames a prompt
only for what a prompt can fix.

The confirming reading decides whether there is anything to repair. A question counts as worse
when it scores below all it scored while the noise was measured, and a prompt can fix it only when
the worker had a page its reference names, or the reference names none. Every later reading uses
the same commit, the same models and the same instrument, and asks every question again.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.repair_models import (
    ALL_GOOD,
    JUDGE,
    WORKER,
    WRITER,
    Grade,
    Meter,
    Readers,
    Reading,
    Wrote,
)
from drivers.repair_world import (
    DAMAGED,
    PAGE_NEVER_SEEN,
    QUESTIONS,
    RESTLESS,
    RESTLESS_LOWEST,
    SHOWN_PAGE,
    World,
    a_pass_of_the_loop,
    commit_file,
    fallen_topic,
    moved,
    prompt,
    prompt_in_use,
    what_a_repair_is_judged_by,
)
from drivers.repairs import FALSE_ALARM, NOT_THE_PROMPTS, WON, staged
from drivers.scripted_models import ANSWERER_MODEL, JUDGE_MODEL

CURE = "zqcure"
FALLEN: Reading = {0: Grade(0.2)}
CURING = {DAMAGED: [FALLEN], CURE: [ALL_GOOD]}
WORDS_WRITTEN_MEANWHILE = "zqmeanwhile"


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


@pytest.mark.parametrize("below", [0.0, 0.0025], ids=["at the baseline", "within noise below it"])
def test_a_confirming_reading_back_at_the_baseline_ends_the_repair_after_that_one_reading(
    world: World, below: float
) -> None:
    ended = staged(world, {DAMAGED: [moved(0, -below)]})

    assert ended.repair.outcome == FALSE_ALARM
    assert (ended.meter.readings_of(DAMAGED), len(ended.meter.sent_to(WRITER))) == (1, 0)


def test_a_fall_only_on_a_page_the_worker_never_had_is_not_the_prompts(world: World) -> None:
    ended = staged(world, {DAMAGED: [{PAGE_NEVER_SEEN: Grade(0.2)}]})

    assert ended.repair.outcome == NOT_THE_PROMPTS
    assert ended.repair.worse_questions == (world.questions[PAGE_NEVER_SEEN],)
    assert (ended.meter.readings_of(DAMAGED), len(ended.meter.sent_to(WRITER))) == (1, 0)
    assert prompt_in_use(world.vault) == prompt(DAMAGED)


def test_a_fall_made_of_lint_findings_alone_is_not_the_prompts(world: World) -> None:
    page = world.vault / SHOWN_PAGE
    broken_link = f"{page.read_text(encoding='utf-8')}\nSee [[a-page-nobody-wrote]].\n"
    commit_file(world.vault, SHOWN_PAGE, broken_link)

    ended = staged(world, {DAMAGED: [ALL_GOOD]})

    assert (ended.repair.outcome, ended.repair.worse_questions) == (NOT_THE_PROMPTS, ())
    assert (ended.meter.readings_of(DAMAGED), len(ended.meter.sent_to(WRITER))) == (1, 0)


def test_a_question_that_scores_as_low_as_it_once_did_in_the_measurement_is_not_worse(
    world: World,
) -> None:
    fallen: Reading = {**FALLEN, RESTLESS: RESTLESS_LOWEST}

    ended = staged(world, {DAMAGED: [fallen], CURE: [ALL_GOOD]}, [Wrote(prompt(CURE))])

    assert ended.repair.worse_questions == (world.questions[0],)


def test_every_reading_reads_the_wiki_as_it_was_when_the_repair_began(world: World) -> None:
    page = world.vault / SHOWN_PAGE
    rewritten = page.read_text(encoding="utf-8") + f"\n{WORDS_WRITTEN_MEANWHILE}\n"
    meter = Meter(at_the_first=lambda: commit_file(world.vault, SHOWN_PAGE, rewritten))

    ended = staged(world, CURING, [Wrote(prompt(CURE))], meter=meter)

    assert WORDS_WRITTEN_MEANWHILE in page.read_text(encoding="utf-8")
    assert ended.repair.outcome == WON
    assert [s.mark for s in meter.sent_to(WORKER) if WORDS_WRITTEN_MEANWHILE in s.text] == []
    assert ended.repair.commit == world.start


def test_no_answer_of_a_repair_comes_from_an_earlier_reading(world: World) -> None:
    a_pass_of_the_loop(world, Readers(world.questions, {DAMAGED: [FALLEN]}))

    ended = staged(world, CURING, [Wrote(prompt(CURE))])

    asked_again = {mark: ended.meter.readings_of(mark) for mark in (DAMAGED, CURE)}
    assert asked_again == {DAMAGED: 1, CURE: 2}
    assert len(ended.meter.sent_to(JUDGE)) == 3 * QUESTIONS * 3  # readings, questions, samples


def test_a_repair_reads_with_the_models_and_the_instrument_of_the_baseline(world: World) -> None:
    ended = staged(world, CURING, [Wrote(prompt(CURE))])

    assert {sent.model for sent in ended.meter.sent_to(WORKER)} == {ANSWERER_MODEL}
    assert {sent.model for sent in ended.meter.sent_to(JUDGE)} == {JUDGE_MODEL}
    assert ended.repair.fingerprint == world.fingerprint


def test_a_repair_leaves_the_baseline_the_band_and_the_golden_set_as_they_were(
    world: World,
) -> None:
    before = what_a_repair_is_judged_by(world.vault)

    ended = staged(world, CURING, [Wrote(prompt(CURE))])

    assert ended.repair.outcome == WON
    assert what_a_repair_is_judged_by(world.vault) == before
