"""Acceptance: a source's words are quoted as the source has them.

A span of five words or more between double quotation marks, in a passage that cites a stored
source, is offered as that source's own words. It is accepted for its words whatever its
layout, named by the rule that found it; one altered figure or one added "not" fails; and what
may be something else than a false quotation asks a person to look.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.floors_answers import (
    EXACTLY,
    FAILED,
    HYPHEN_LEFT_OUT,
    IN_PIECES,
    LOOK,
    NOT_APPLICABLE,
    PASSED,
    QUOTATIONS,
    READS_THE_SAME,
    FloorResult,
)
from drivers.floors_replay import verdict_of
from drivers.floors_world import (
    LIND,
    PLAIN,
    RIVERA,
    SLOW,
    Edit,
    adds_passage,
    link,
    page_path,
    plant,
    quotes,
    replaces,
    sound_vault,
    source_path,
    stored_source,
    writes,
)


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def judged(vault: Path, edit: Edit) -> FloorResult:
    return verdict_of(vault, edit).floors[QUOTATIONS]


# --- what counts as a quotation -------------------------------------------------------------------

NOWHERE = "the moon was full that night"


@pytest.mark.parametrize(
    "passage",
    [
        pytest.param(f'It says "the moon was full" ({RIVERA}).', id="four-words"),
        pytest.param(f"It says '{NOWHERE}' ({RIVERA}).", id="single-quotation-marks"),
        pytest.param(f'It prints `"{NOWHERE}"` ({RIVERA}).', id="inside-code"),
        pytest.param(f'It says "{NOWHERE}".', id="a-passage-that-cites-no-source"),
        pytest.param(f"> {NOWHERE.capitalize()} ({RIVERA}).", id="a-block-quote-with-no-marks"),
    ],
)
def test_a_span_not_offered_as_a_sources_words_is_not_judged(vault: Path, passage: str) -> None:
    floor = judged(vault, adds_passage(passage))

    assert (floor.outcome, floor.examined) == (NOT_APPLICABLE, 0), floor.words


def test_an_ellipsis_mark_does_not_count_as_a_word(vault: Path) -> None:
    floor = judged(vault, quotes('"the moon … was full"'))

    assert (floor.outcome, floor.examined) == (NOT_APPLICABLE, 0), floor.words


def test_a_quotation_the_topic_already_held_with_the_same_source_is_not_judged_again(
    vault: Path,
) -> None:
    plant(vault, quotes(f'"{NOWHERE}"'))
    around_it = replaces(page_path(SLOW), "The study puts it so:", "The study later wrote:")

    floor = judged(vault, around_it)

    assert (floor.outcome, floor.examined) == (NOT_APPLICABLE, 0), floor.words


def test_a_quotation_the_topic_held_with_another_source_is_judged_against_the_new_one(
    vault: Path,
) -> None:
    plant(vault, quotes(f'"{NOWHERE}"', LIND))

    floor = judged(vault, replaces(page_path(SLOW), f"({LIND}).", f"({RIVERA})."))

    assert (floor.outcome, floor.examined) == (FAILED, 1), floor.words


def test_a_quoted_span_of_five_words_is_judged(vault: Path) -> None:
    floor = judged(vault, quotes('"The agent kept 42 notes"'))

    assert (floor.outcome, floor.examined) == (PASSED, 1), floor.words


def test_a_quotation_that_runs_over_a_line_break_is_judged(vault: Path) -> None:
    floor = judged(vault, quotes('"The agent kept 24 notes\nin its store"'))

    assert (floor.outcome, floor.examined) == (FAILED, 1), floor.words


def test_a_quotation_inside_the_text_a_link_shows_is_judged_against_the_source_it_links_to(
    vault: Path,
) -> None:
    shown = link(LIND, '"The agent kept 42 notes in its store"')

    floor = judged(vault, adds_passage(f"Compare {shown} with {RIVERA}."))

    assert (floor.outcome, floor.examined) == (LOOK, 1), floor.words
    assert RIVERA in floor.words, "the words stand in the other source, which is not named"


def test_a_true_quotation_inside_the_text_a_link_shows_passes(vault: Path) -> None:
    shown = link(RIVERA, '"The agent kept 42 notes in its store"')

    assert judged(vault, adds_passage(f"See {shown}.")).outcome == PASSED


# --- what is accepted, and by which rule ----------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "rule"),
    [
        pytest.param('"The agent kept 42 notes in its store"', EXACTLY, id="the-exact-words"),
        pytest.param(
            '"The agent  kept 42\nnotes in its store"', READS_THE_SAME, id="other-white-space"
        ),
        pytest.param(
            "\u201cThe reviewers\u2019 summary says small stores win \u2013 and they are "
            "faster\u201d",
            READS_THE_SAME,
            id="typographic-marks-and-dash",
        ),
        pytest.param('"Kept 42 notes in its store"', READS_THE_SAME, id="a-capital-at-the-start"),
        pytest.param(
            '"The agent kept *42 notes* in its **store**"',
            READS_THE_SAME,
            id="emphasis-in-the-quotation-only",
        ),
        pytest.param(
            '"The quiet store was read by nobody"', READS_THE_SAME, id="emphasis-in-the-source-only"
        ),
        pytest.param(
            '"The agent kept 42 notes in its store,"', READS_THE_SAME, id="punctuation-at-the-end"
        ),
        pytest.param(
            '"The final count was taken twice"', READS_THE_SAME, id="joined-letters-written-out"
        ),
        pytest.param(
            '"Zo\u00eb counted the entries again"', READS_THE_SAME, id="an-accent-as-one-character"
        ),
        pytest.param(
            '"The agent kept 42 no\u00adtes in its store"', READS_THE_SAME, id="a-soft-hyphen"
        ),
        pytest.param(
            '"A long store is expensive to search"',
            HYPHEN_LEFT_OUT,
            id="a-word-the-source-hyphenates-at-a-line-break",
        ),
        pytest.param(
            '"The agent kept 42 notes \u2026 after the first week"', IN_PIECES, id="one-character"
        ),
        pytest.param(
            '"The agent kept 42 notes ... after the first week"', IN_PIECES, id="three-dots"
        ),
        pytest.param(
            '"The agent kept 42 notes [...] after the first week"', IN_PIECES, id="in-brackets"
        ),
    ],
)
def test_the_sources_words_pass_whatever_their_layout_and_the_finding_names_the_rule(
    vault: Path, words: str, rule: str
) -> None:
    floor = judged(vault, quotes(words))

    assert (floor.outcome, [f.rule for f in floor.findings]) == (PASSED, [rule]), floor.words


# --- what is refused ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    [
        pytest.param('"The agent kept 24 notes in its store"', id="a-number-swapped"),
        pytest.param('"The agent did not keep 42 notes in its store"', id="a-not-added-reworded"),
        pytest.param('"Every note was not read again before the agent"', id="a-not-added"),
        pytest.param(
            '"The agent kept 42 notes in its store once the pruning pass was switched on"',
            id="two-passages-joined-with-no-mark",
        ),
        pytest.param(
            '"after the first week of the trial \u2026 The agent kept 42 notes"',
            id="pieces-in-the-wrong-order",
        ),
        pytest.param('"The error fell to 102 units once"', id="a-power-written-as-plain-digits"),
        pytest.param('"Zoe counted the entries again on"', id="an-accent-left-out"),
        pytest.param(f'"{NOWHERE}"', id="words-that-stand-nowhere"),
    ],
)
def test_words_the_source_does_not_hold_fail(vault: Path, words: str) -> None:
    floor = judged(vault, quotes(words))

    assert (floor.outcome, len(floor.findings)) == (FAILED, 1), floor.words


def test_words_the_topic_holds_only_inside_quotation_marks_are_not_its_own_prose(
    vault: Path,
) -> None:
    plant(vault, adds_passage(f'Someone once said "{NOWHERE}" to us.', PLAIN))

    assert judged(vault, quotes(f'"{NOWHERE}"')).outcome == FAILED


# --- what asks a person to look -------------------------------------------------------------------


def test_words_found_only_in_another_stored_source_ask_for_a_look_naming_that_source(
    vault: Path,
) -> None:
    floor = judged(vault, quotes('"A memory that never answers is indistinguishable"', RIVERA))

    assert floor.outcome == LOOK
    assert LIND in floor.words, floor.words


@pytest.mark.parametrize(
    "words",
    [
        pytest.param('"Pruning takes rows away from a store"', id="the-topics-own-prose"),
        pytest.param(
            '"The agent kept 42 notes \u2026 the smaller store answered more questions"',
            id="pieces-more-than-300-characters-apart",
        ),
        pytest.param(
            '"The agent kept [a good many] notes in its store"', id="an-editors-words-in-brackets"
        ),
    ],
)
def test_a_quotation_that_may_be_something_else_asks_for_a_look_and_says_why(
    vault: Path, words: str
) -> None:
    floor = judged(vault, quotes(words))

    assert (floor.outcome, len(floor.findings)) == (LOOK, 1), floor.words
    assert len(floor.findings[0].reason.split()) >= 3, "the finding does not say which case it is"


def test_a_quotation_of_a_source_that_cannot_be_read_asks_for_a_look(vault: Path) -> None:
    unreadable = stored_source("opaque2001log", "# Opaque\n").encode() + b"\xff\xfe\x00"
    plant(vault, writes(source_path("opaque2001log"), unreadable))

    floor = judged(vault, quotes(f'"{NOWHERE}"', "opaque2001log"))

    assert floor.outcome == LOOK, floor.words
