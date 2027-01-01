"""Acceptance: new prompts are written one at a time, from how answers failed and nothing else.

At most three are asked for: an edit, a second edit, a fresh rewrite. Each is scored before the
next is written and the first that clears the bar is the last. The writer sees the lengths its
prompt must keep to, the prompt in use, the worse questions a prompt can fix with their answers and scores, and its own earlier attempts.
It never sees what the answers should have been.
"""

from __future__ import annotations

import re
from itertools import groupby
from pathlib import Path

import pytest

from drivers.canary_sets import canary_questions, commit_canary, terms_found
from drivers.repair_models import (
    ALL_GOOD,
    JUDGES_REASON,
    UNREADABLE,
    UNUSABLE,
    WORKER,
    WRITER,
    Grade,
    Reading,
    Wrote,
    shown_answer,
)
from drivers.repair_world import (
    CORRECTED,
    CORRECTED_ANSWER,
    DAMAGED,
    GOLDEN,
    NAMES_NO_PAGE,
    PAGE_NEVER_SEEN,
    RESTLESS,
    SHOWN_PAGE,
    World,
    fallen_topic,
    prompt,
    prompt_in_use,
    shortest_and_longest,
)
from drivers.repairs import EDIT, NO_CURE_FOUND, REWRITE, WON, Staged, staged

FIRST, SECOND, THIRD = "zqfirst", "zqsecond", "zqthird"
FALLEN: Reading = {0: Grade(0.2), NAMES_NO_PAGE: Grade(0.2)}
STILL_FALLEN: Reading = {0: Grade(0.25), NAMES_NO_PAGE: Grade(0.25)}
LESS_FALLEN: Reading = {0: Grade(0.5)}

STORED_SOURCE = "sources/agentic-systems/wang2024awm.md"
WORDS_OF_A_PAGE = "common sub-routines abstracted from past task trajectories"
WORDS_OF_A_SOURCE = "Buy dry cat food on Amazon and deliver to my address"


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


def _written(ended: Staged) -> list[str]:
    return [sent.text for sent in ended.meter.sent_to(WRITER)]


# ---------------------------------------------------------------------------
# What the writer is sent
# ---------------------------------------------------------------------------


def test_the_writer_is_sent_the_prompt_in_use_and_each_question_a_prompt_can_fix(
    world: World,
) -> None:
    fallen: Reading = {0: Grade(0.37, cites_well=False), NAMES_NO_PAGE: Grade(0.43)}

    ended = staged(world, {DAMAGED: [fallen], FIRST: [ALL_GOOD]}, [Wrote(prompt(FIRST))])

    (sent,) = _written(ended)
    lines_of_the_prompt = [line for line in prompt(DAMAGED).splitlines() if line]
    shown = [world.questions[0], shown_answer(0), "0.37", "0.5"]
    shown += [world.questions[NAMES_NO_PAGE], shown_answer(NAMES_NO_PAGE), "0.43"]
    assert [text for text in lines_of_the_prompt + shown if text not in sent] == []


def test_the_writer_is_told_the_shortest_and_the_longest_a_prompt_may_be_in_words(
    world: World,
) -> None:
    ended = staged(world, {DAMAGED: [FALLEN], FIRST: [ALL_GOOD]}, [Wrote(prompt(FIRST))])

    (sent,) = _written(ended)
    numbers = {int(number) for number in re.findall(r"\b\d+\b", sent)}
    assert any(both <= numbers for both in shortest_and_longest(prompt(DAMAGED))), numbers


def test_the_writer_is_not_sent_a_question_that_no_prompt_can_fix_or_that_did_not_get_worse(
    world: World,
) -> None:
    fallen = {**FALLEN, PAGE_NEVER_SEEN: Grade(0.2)}

    ended = staged(world, {DAMAGED: [fallen], FIRST: [ALL_GOOD]}, [Wrote(prompt(FIRST))])

    (sent,) = _written(ended)
    others = (CORRECTED, PAGE_NEVER_SEEN, RESTLESS)
    kept_back = [world.questions[n] for n in others] + [shown_answer(n) for n in others]
    assert [text for text in kept_back if text in sent] == []


def test_no_request_to_the_writer_holds_what_the_answers_should_have_been(world: World) -> None:
    canary = canary_questions(3)
    commit_canary(world.vault, canary)
    _assert_the_vault_holds_what_is_kept_back(world)
    fallen = {**FALLEN, CORRECTED: Grade(0.2)}
    replies = [Wrote(prompt(mark)) for mark in (FIRST, SECOND, THIRD)]
    still = [fallen]

    ended = staged(world, {DAMAGED: still, FIRST: still, SECOND: still, THIRD: still}, replies)

    sent = "\n".join(_written(ended))
    marks = [record.reference.split()[0] for record in GOLDEN] + [CORRECTED_ANSWER.split()[0]]
    marks += [JUDGES_REASON, WORDS_OF_A_PAGE, WORDS_OF_A_SOURCE]
    assert len(_written(ended)) == 3
    assert [mark for mark in marks if mark in sent] + terms_found(sent, canary) == []


def _assert_the_vault_holds_what_is_kept_back(world: World) -> None:
    page = (world.vault / SHOWN_PAGE).read_text(encoding="utf-8")
    source = (world.vault / STORED_SOURCE).read_text(encoding="utf-8")
    assert WORDS_OF_A_PAGE in page and WORDS_OF_A_SOURCE in source


def test_the_writer_is_sent_nothing_of_an_earlier_repair(world: World) -> None:
    earlier = staged(
        world,
        {DAMAGED: [FALLEN], FIRST: [STILL_FALLEN]},
        [Wrote(prompt(FIRST), account="zqearlieraccount"), UNREADABLE, UNREADABLE],
    )
    assert earlier.repair.outcome == NO_CURE_FOUND

    later = staged(world, {DAMAGED: [FALLEN], SECOND: [ALL_GOOD]}, [Wrote(prompt(SECOND))])

    (sent,) = _written(later)
    assert [mark for mark in (FIRST, "zqearlieraccount") if mark in sent] == []


def test_a_later_attempt_is_sent_the_earlier_one_and_what_it_still_got_wrong(world: World) -> None:
    readings = {DAMAGED: [FALLEN], FIRST: [LESS_FALLEN], SECOND: [ALL_GOOD]}

    ended = staged(world, readings, [Wrote(prompt(FIRST)), Wrote(prompt(SECOND))])

    first_request, second_request = _written(ended)
    still_wrong, put_right = world.questions[0], world.questions[NAMES_NO_PAGE]
    assert f"This is the text called {FIRST}." in second_request
    assert second_request.count(still_wrong) > first_request.count(still_wrong)
    assert second_request.count(put_right) == first_request.count(put_right)


# ---------------------------------------------------------------------------
# One at a time, and at most three
# ---------------------------------------------------------------------------


def test_an_edit_a_second_edit_and_a_rewrite_are_each_scored_before_the_next_is_written(
    world: World,
) -> None:
    readings = {DAMAGED: [FALLEN], FIRST: [STILL_FALLEN], SECOND: [LESS_FALLEN], THIRD: [FALLEN]}
    replies = [Wrote(prompt(mark)) for mark in (FIRST, SECOND, THIRD)]

    ended = staged(world, readings, replies)

    asked = [s.mark or s.role for s in ended.meter.requests if s.role in (WORKER, WRITER)]
    in_turn = [name for name, _ in groupby(asked)]
    attempts = ended.repair.attempts
    assert in_turn == [DAMAGED, WRITER, FIRST, WRITER, SECOND, WRITER, THIRD]
    assert [attempt.kind for attempt in attempts] == [EDIT, EDIT, REWRITE]
    assert ended.repair.outcome == NO_CURE_FOUND
    assert ended.repair.best_score == attempts[1].score == max(a.score or 0 for a in attempts)
    assert prompt_in_use(world.vault) == prompt(DAMAGED)


def test_the_first_attempt_that_clears_the_bar_ends_the_writing_and_wins_as_it_was_written(
    world: World,
) -> None:
    readings = {DAMAGED: [FALLEN], FIRST: [STILL_FALLEN], SECOND: [ALL_GOOD]}
    replies = [Wrote(prompt(FIRST)), Wrote(prompt(SECOND), account="zqaccount of the change")]

    ended = staged(world, readings, replies)

    given = "\n".join(sent.text for sent in ended.meter.sent_to(WORKER))
    assert (ended.repair.outcome, len(_written(ended))) == (WON, 2)
    assert (ended.repair.winner or "").strip() == prompt(SECOND).strip()
    assert ended.repair.attempts[1].account == "zqaccount of the change"
    assert "zqaccount" not in given


@pytest.mark.parametrize("reply", UNUSABLE)
def test_a_reply_that_cannot_be_used_is_an_attempt_that_is_never_scored_or_asked_again(
    world: World, reply: str
) -> None:
    readings = {DAMAGED: [FALLEN], SECOND: [ALL_GOOD]}

    ended = staged(world, readings, [reply, Wrote(prompt(SECOND))])

    first, second = ended.repair.attempts
    assert (first.kind, first.prompt, first.score) == (EDIT, None, None)
    assert (second.kind, ended.repair.outcome) == (EDIT, WON)
    assert {sent.mark for sent in ended.meter.sent_to(WORKER)} == {DAMAGED, SECOND}


def test_three_replies_that_cannot_be_used_end_the_repair_with_no_cure_found(world: World) -> None:
    ended = staged(world, {DAMAGED: [FALLEN]}, list(UNUSABLE))

    assert ended.repair.outcome == NO_CURE_FOUND
    assert (len(ended.repair.attempts), ended.meter.readings_of(DAMAGED)) == (3, 1)
