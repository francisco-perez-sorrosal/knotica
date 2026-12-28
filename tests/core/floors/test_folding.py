"""When two texts read the same: what the one folding drops, and what it must keep apart."""

from __future__ import annotations

import pytest

from knotica.core.floors.folding import fold, fold_dehyphenated

READ_THE_SAME = [
    pytest.param("Zoe\u0308", "Zo\u00eb", id="an-accent-as-its-own-character"),
    pytest.param("no\u00adtes", "notes", id="a-soft-hyphen"),
    pytest.param("non\u00ad\nstop", "non-\nstop", id="a-soft-hyphen-at-a-line-end"),
    pytest.param("no\u00ad \r\n> tes", "no-\n> tes", id="and-in-a-block-quote"),
    pytest.param("the no\u00ad", "the no", id="a-soft-hyphen-at-the-end-of-the-text"),
    pytest.param("e\u200b\u0308", "\u00eb", id="a-character-of-no-width"),
    pytest.param("\ufb01nal o\ufb03ce \ufb02ow", "final office flow", id="joined-letters"),
    pytest.param("\u201creaders\u2019 own\u201d", '"readers\' own"', id="quotation-marks"),
    pytest.param("win \u2014 3\u20135 \u2011 \u22121", "win - 3-5 - -1", id="every-dash"),
    pytest.param("two  words\n\tand\u00a0more ", "two words and more", id="white-space"),
    pytest.param("The STORE", "the store", id="capitals"),
    pytest.param("*one* and _two_ words", "one and two words", id="emphasis"),
    pytest.param("**bold *inner* text** ***all***", "bold inner text all", id="emphasis-nested"),
    pytest.param("the *n*th and **k**-th", "the nth and k-th", id="emphasis-of-part-of-a-word"),
    pytest.param("kept **42 notes", "kept 42 notes", id="strong-emphasis-cut-by-the-quotation"),
    pytest.param("runs `make test` twice", "runs make test twice", id="code-marks"),
    pytest.param("a line\n> and > more\n>> still", "a line and > more still", id="block-quote"),
    pytest.param("so\n- one\r\n  * two\n>  + six", "so one two six", id="bullets"),
    pytest.param("so\n## C# and # ##\non", "so c# and # on", id="the-hashes-of-a-heading"),
    pytest.param("|a|b|\n|-|:-:|\n| c \\| d | |\non", "a b c \\| d on", id="the-pipes-of-a-table"),
    pytest.param("[[sources/t/key|the *study*]]", "the study", id="a-link-shows-its-text"),
    pytest.param("[[sources/t/key]] ![[a]]", "sources/t/key a", id="a-link-shows-its-target"),
    pytest.param("[[t/key\\|shown]]", "shown", id="a-link-in-a-table"),
    pytest.param("[[t/key|kept [...] notes]]", "kept [...] notes", id="brackets-in-a-link"),
    pytest.param('[the [3]](https://x.org/a_(b) "Title") says', "the [3] says", id="a-web-link"),
]


@pytest.mark.parametrize(("one", "other"), READ_THE_SAME)
def test_two_texts_that_differ_in_their_layout_read_the_same(one: str, other: str) -> None:
    assert fold(one) == fold(other)


KEPT_APART = [
    pytest.param("10\u00b2 units", "102 units", id="a-power-and-plain-digits"),
    pytest.param("\u00bd of it", "1/2 of it", id="a-fraction-and-its-digits"),
    pytest.param("H\u2082O", "H2O", id="a-lowered-figure"),
    pytest.param("Zo\u00eb", "Zoe", id="an-accent-left-out"),
    pytest.param("+5 points", "-5 points", id="a-sign"),
    pytest.param("5*3*2", "532", id="a-multiplication"),
    pytest.param("2 *3*4", "2 34", id="a-multiplication-after-a-space"),
    pytest.param("2**3", "23", id="a-power-in-code"),
    pytest.param("the optimum x* is", "the optimum x is", id="a-star-that-marks-no-emphasis"),
    pytest.param("max_tokens", "maxtokens", id="a-name-with-an-underscore"),
    pytest.param("> 40% of notes", "40% of notes", id="a-sign-that-opens-the-text"),
    pytest.param("so\n- 5 of it", "so 5 of it", id="a-hyphen-before-a-figure-at-a-line-start"),
    pytest.param("so\n+ 5 of it", "so\n- 5 of it", id="two-signs-at-a-line-start"),
    pytest.param("so\n\u2013 it is", "so it is", id="a-dash-at-a-line-start"),
    pytest.param("so\n#1 of it", "so 1 of it", id="a-number-sign"),
    pytest.param("so\n1. it is", "so it is", id="the-number-of-an-item"),
    pytest.param("so\n|x| is", "so x is", id="a-pipe-outside-a-table"),
    pytest.param("so\n\n    # it is", "so it is", id="a-comment-in-indented-code"),
    pytest.param("```\n# so\n```", "```\nso\n```", id="a-comment-in-code"),
    pytest.param("Ma\u00dfe", "Masse", id="two-letters-that-are-not-one-letters-capitals"),
    pytest.param("expen-\nsive", "expensive", id="a-hyphen-at-a-line-break"),
    pytest.param("non\u00ad\nstop", "non stop", id="a-soft-hyphen-and-a-space"),
]


@pytest.mark.parametrize(("one", "other"), KEPT_APART)
def test_two_texts_that_differ_in_more_than_layout_do_not(one: str, other: str) -> None:
    assert fold(one) != fold(other)


def test_emphasis_never_reaches_over_a_blank_line() -> None:
    assert fold("a *first\n\nand last* b") == "a *first and last* b"


@pytest.mark.parametrize(
    ("text", "folded"),
    [
        pytest.param("expen-\nsive to search", "expensive to search", id="at-a-line-break"),
        pytest.param("expen\u00ad\nsive no\u00adtes", "expensive notes", id="soft-hyphens"),
        pytest.param("a well-known-fact", "a wellknownfact", id="in-a-compound"),
        pytest.param("win - and", "win - and", id="a-dash-between-words-stays"),
        pytest.param("3-5 and x\u00b2-y and v-2", "3-5 and x\u00b2-y and v-2", id="figures-stay"),
    ],
)
def test_the_second_folding_drops_only_a_hyphen_between_two_letters(text: str, folded: str) -> None:
    assert fold_dehyphenated(text) == folded
