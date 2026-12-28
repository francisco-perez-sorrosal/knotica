"""The quotation floor: a page's quotation holds its source's words, whole and in order.

Layout never fails a quotation, and nothing that could carry meaning is overlooked: a figure, a
sign or a word cut short at the quotation's edge is an altered one, as it is in its middle.
"""

from __future__ import annotations

import pytest

from knotica.core.floors import quotations
from knotica.core.floors.change import Blob, Change, Entry, EntryKind, NotText, Snapshot, Text
from knotica.core.floors.verdict import Finding, FloorResult, MatchRule, Outcome

TOPIC = "memory-core"
PAGE, OTHER_PAGE = f"{TOPIC}/a.md", f"{TOPIC}/concepts/b.md"
RIVERA, LIND = "rivera2021tides", "lind2018silence"
FRONTMATTER = "---\ntype: concept\ntitle: a title of five words\n---\n"

PASSED, FAILED, DOUBTFUL = Outcome.PASSED, Outcome.FAILED, Outcome.DOUBTFUL
EXACT, NORMALIZED = MatchRule.EXACT, MatchRule.NORMALIZED
DEHYPHENATED, ELIDED = MatchRule.DEHYPHENATED, MatchRule.ELIDED

Files = dict[str, str | None]


def stored(key: str) -> str:
    return f"sources/{TOPIC}/{key}.md"


def snapshot(files: Files, commit: str) -> Snapshot:
    """A snapshot holding the given texts; ``None`` stands for bytes that are no text."""
    entries = {path: Entry(EntryKind.FILE, f"id of {text!r}") for path, text in files.items()}
    blobs: dict[str, Blob] = {
        f"id of {text!r}": NotText("not UTF-8") if text is None else Text(text)
        for text in files.values()
    }
    return Snapshot(commit=commit, entries=entries, blobs=blobs)


def judged(base: Files, after: Files) -> FloorResult:
    return quotations.check(
        Change(topic=TOPIC, base=snapshot(base, "b" * 40), after=snapshot(after, "a" * 40))
    )


def quoting(words: str, source: str, *, cites: str = RIVERA, **others: str) -> Finding:
    """The one finding of a new page that quotes ``words`` with the source ``source`` stored.

    ``others`` are more stored sources by key."""
    sources: Files = {stored(RIVERA): FRONTMATTER + source}
    sources |= {stored(key): FRONTMATTER + text for key, text in others.items()}
    floor = judged(sources, {**sources, PAGE: f'It says "{words}" ({cites}).'})
    assert floor.examined == 1, floor
    (finding,) = floor.findings
    return finding


# --- which quotations are judged ------------------------------------------------------------------

SAID = "the moon was full that night"
SOURCES: Files = {stored(RIVERA): f"We saw that {SAID}.", stored(LIND): "Nobody ever spoke."}


@pytest.mark.parametrize(
    ("words", "examined"),
    [pytest.param("the moon was full", 0, id="four"), pytest.param("the moon was full that", 1)],
)
def test_a_quotation_is_judged_from_five_words_on(words: str, examined: int) -> None:
    floor = judged(SOURCES, {**SOURCES, PAGE: f'It says "{words}" ({RIVERA}).'})

    assert floor.examined == len(floor.findings) == examined


def test_a_quotation_the_topic_held_with_one_of_its_sources_is_not_judged_wherever_it_moves() -> (
    None
):
    base = {**SOURCES, PAGE: f'- "words that stand nowhere at all" ({RIVERA})'}
    moved = f'It says "Words that  stand *nowhere* at all" ({LIND}, {RIVERA}).'

    assert judged(base, {**SOURCES, OTHER_PAGE: moved}) == FloorResult(examined=0)


@pytest.mark.parametrize(
    "held",
    [
        pytest.param(f'It says "words that stand nowhere at all" ({LIND}).', id="another-source"),
        pytest.param('It says "words that stand nowhere at all".', id="no-source"),
        pytest.param(f'It says "words that stand nowhere at noon" ({RIVERA}).', id="other-words"),
    ],
)
def test_a_quotation_the_topic_held_otherwise_is_judged(held: str) -> None:
    said = f'It says "words that stand nowhere at all" ({RIVERA}).'

    floor = judged({**SOURCES, PAGE: held}, {**SOURCES, PAGE: said})

    assert [finding.outcome for finding in floor.findings] == [FAILED]


def test_a_passage_that_comes_to_cite_a_source_by_the_source_being_stored_is_judged() -> None:
    page = {PAGE: 'It says "words that stand nowhere at all" (new2024study).'}

    floor = judged(page, {**page, stored("new2024study"): "Some other words."})

    assert [finding.outcome for finding in floor.findings] == [FAILED]


def test_each_finding_names_its_page_the_words_as_written_and_the_source() -> None:
    page = f'"The moon  was *full* that night" ({RIVERA}).\n\n"{SAID} again" ({RIVERA}).'

    floor = judged(SOURCES, {**SOURCES, PAGE: page, OTHER_PAGE: f'"{SAID}" ({RIVERA}).'})

    assert floor.examined == 3
    assert [(f.page, f.about, f.outcome, f.matched_by) for f in floor.findings] == [
        (PAGE, "The moon  was *full* that night", PASSED, NORMALIZED),
        (PAGE, f"{SAID} again", FAILED, None),
        (OTHER_PAGE, SAID, PASSED, EXACT),
    ]
    assert all(RIVERA in finding.reason for finding in floor.findings)


@pytest.mark.parametrize("unreadable", ["base", "after"])
def test_a_changed_page_that_cannot_be_read_is_one_doubt_and_none_of_its_quotations_is_judged(
    unreadable: str,
) -> None:
    page: Files = {PAGE: f'It says "words that stand nowhere at all" ({RIVERA}).'}
    sides = {"base": {**SOURCES, **page}, "after": {**SOURCES, **page}}
    sides[unreadable] = {**SOURCES, PAGE: None}

    floor = judged(sides["base"], sides["after"])

    assert floor.examined == 0
    assert [(f.outcome, f.page) for f in floor.findings] == [(DOUBTFUL, PAGE)]
    assert "not UTF-8" in floor.findings[0].reason


def test_a_page_that_cannot_be_read_and_was_not_changed_says_nothing() -> None:
    files = {**SOURCES, PAGE: None}

    assert judged(files, {**files, OTHER_PAGE: "Plain."}) == FloorResult(examined=0)


# --- the rules, in order --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "source", "rule"),
    [
        pytest.param("kept 42 notes in all", "It kept 42 notes in all.", EXACT, id="exact"),
        pytest.param(" kept 42 notes in all ", "It kept 42 notes in all.", EXACT, id="set-apart"),
        pytest.param("kept 42 notes in all,", "It kept 42 notes in all.", NORMALIZED, id="comma"),
        pytest.param(
            "(kept 42 notes in all) \u2014", "It kept 42 notes in all.", NORMALIZED, id="brackets"
        ),
        pytest.param(
            "... kept 42 notes in all ...", "It kept 42 notes in all.", NORMALIZED, id="dots-around"
        ),
        pytest.param("-5 points in all then", "It lost \u22125 points in all then", NORMALIZED),
        pytest.param("it kept 42 no-\ntes", "It kept 42 notes.", DEHYPHENATED, id="in-the-quote"),
        pytest.param("well known and kept long", "Well-known and kept long.", None, id="a-space"),
        pytest.param("wellknown and kept so long", "Well-known and kept so long.", DEHYPHENATED),
        pytest.param(
            "it kept \u2026 notes in all", "It kept 42 notes in all.", ELIDED, id="in-pieces"
        ),
        pytest.param(
            "*It kept* ... *well-known ... for all*",
            "It kept 42 well-\nknown notes for all.",
            ELIDED,
            id="pieces-by-different-rules",
        ),
        pytest.param(
            "it kept ... notes in all", "Well, it kept ... notes in all.", EXACT, id="its-own-dots"
        ),
    ],
)
def test_the_first_rule_that_finds_the_words_names_the_match(
    words: str, source: str, rule: MatchRule | None
) -> None:
    files: Files = {stored(RIVERA): source}
    floor = judged(files, {**files, PAGE: f'"{words}" ({RIVERA}).'})

    assert [finding.matched_by for finding in floor.findings if finding.outcome is PASSED] == (
        [rule] if rule else []
    )


def test_words_that_only_a_blank_line_parts_in_the_source_read_as_one_stretch() -> None:
    finding = quoting("until the end. Then it stopped", "It ran until the end.\n\nThen it stopped.")

    assert (finding.outcome, finding.matched_by) == (PASSED, NORMALIZED)


ADJACENT = [
    pytest.param("It ran to the end.{}Then it stopped.", id="two-paragraphs"),
    pytest.param("# It ran to the end.{}Then it stopped.", id="a-heading-and-a-paragraph"),
    pytest.param("> It ran to the end.{}Then it stopped.", id="a-block-quote-and-a-paragraph"),
]


@pytest.mark.parametrize("source", ADJACENT)
def test_a_quotation_may_run_across_two_passages_that_stand_next_to_each_other(source: str) -> None:
    finding = quoting("ran to the end. Then it stopped", source.format("\n\n"))

    assert finding.outcome is PASSED


@pytest.mark.parametrize("between", ["Nobody saw it.", "## Later", "- a note", "42"])
@pytest.mark.parametrize("source", ADJACENT)
def test_two_passages_joined_with_no_mark_over_what_stands_between_them_fail(
    source: str, between: str
) -> None:
    finding = quoting("ran to the end. Then it stopped", source.format(f"\n\n{between}\n\n"))

    assert finding.outcome is FAILED


def test_a_better_rule_in_a_later_source_names_the_match() -> None:
    finding = quoting(
        SAID, SAID.capitalize(), cites=f"{RIVERA}, {LIND}", **{LIND: f"We say {SAID}."}
    )

    assert (finding.outcome, finding.matched_by) == (PASSED, EXACT)
    assert LIND in finding.reason


def test_a_sources_frontmatter_holds_none_of_its_words() -> None:
    assert quoting("a title of five words", "Its body.").outcome is FAILED


# --- a word or a figure cut short is another one --------------------------------------------------


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("the agent kept exactly 4", "The agent kept exactly 42 notes.", id="a-digit"),
        pytest.param("the error fell to 10", "The error fell to 10\u00b2 units.", id="a-power"),
        pytest.param("the error fell to 10", "The error fell to 10^2 units.", id="a-power-in-text"),
        pytest.param("the error fell to 3.", "The error fell to 3.5 units.", id="a-decimal-part"),
        pytest.param("the error fell to 3", "The error fell to 3,500 units.", id="thousands"),
        pytest.param("the error fell to 3", "The error fell to 3\u20135 units.", id="a-range"),
        pytest.param("the error fell to 3", "The error fell to 3%.", id="a-per-cent-sign"),
        pytest.param("5 units were kept then", "Then 0.5 units were kept then.", id="a-decimal"),
        pytest.param(".5 units were kept then", "Then 5 units were kept then.", id="a-point-added"),
        pytest.param("5 units were kept then", "Then \u22125 units were kept then.", id="a-sign"),
        pytest.param("\u2212 5 units were kept then", "Then 5 units were kept then.", id="a-minus"),
        pytest.param("\u2013 5 units were kept then", "Then 5 units were kept then.", id="a-dash"),
        pytest.param("- $5 were kept until then", "Then $5 were kept until then.", id="a-debt"),
        pytest.param(
            "5 units were kept then", "Then \u2212 5 units were kept then.", id="set-apart"
        ),
        pytest.param("5 units were kept then", "Then <5 units were kept then.", id="a-bound"),
        pytest.param("5 units were kept then", "Then $5 units were kept then.", id="a-currency"),
        pytest.param("-5 units were kept then", "Some 3-5 units were kept then.", id="a-range-cut"),
        pytest.param("all the agents here can", "All the agents here can't read.", id="a-negation"),
        pytest.param("all the agents here can", "All the agents here can\u2019t.", id="as-typeset"),
        pytest.param(
            "the whole store is not", "So the whole store is notable.", id="a-longer-word"
        ),
        pytest.param(
            "significant results of the trial",
            "The non-significant results of the trial.",
            id="a-negating-prefix",
        ),
        pytest.param(
            "important results of the trial",
            "The un**important results of the trial**.",
            id="a-prefix-before-emphasis",
        ),
        pytest.param("the store has no error", "The store has no error-free row.", id="a-compound"),
        pytest.param(
            "the entries counted by Zoe", "The entries counted by Zoe\u0308.", id="accent"
        ),
        pytest.param("so the store was not", "So the store was not\u00adable.", id="a-soft-hyphen"),
        pytest.param("the whole store is C", "The whole store is C++ now.", id="a-name"),
        pytest.param(
            "the agent kept \u2026 5 units", "The agent kept some 3.5 units.", id="at-a-pieces-edge"
        ),
    ],
)
def test_words_that_a_quotation_cuts_from_a_longer_word_or_figure_fail(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is FAILED


@pytest.mark.parametrize("line_break", [" ", "\n", "\r\n", "\n\n", "\n> "])
@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param(
            "significant results of the trial", "The non-{}significant results of the trial."
        ),
        pytest.param("the store has no error", "The store has no error-{}free row."),
        pytest.param("the store has no error-", "The store has no error-{}free row."),
        pytest.param("5 weeks of the trial", "It took 3-{}5 weeks of the trial."),
        pytest.param("$5 million of the year", "It took $3-{}$5 million of the year."),
        pytest.param("so it took \u2026 5 weeks", "So it took some 3-{}5 weeks."),
        pytest.param(
            "in a trial \u2026 significant results", "In a trial of non-{}significant results"
        ),
    ],
)
def test_a_hyphen_at_a_line_break_joins_what_it_parts(
    words: str, source: str, line_break: str
) -> None:
    assert quoting(words, source.format(line_break)).outcome is FAILED


def test_accepted_limit_a_true_quotation_that_starts_after_a_suspended_hyphen_fails() -> None:
    source = "The pre- and post-test scores were kept."

    assert quoting("pre- and post-test scores were kept", source).outcome is PASSED
    assert quoting("and post-test scores were kept", source).outcome is FAILED


@pytest.mark.parametrize(
    "before",
    [
        "*non*-",
        "**non**-",
        "_non_-",
        "`non`-",
        "[non](https://x.org/a_(b))-",
        "[[b|non]]-",
        "*non*-\n",
        "[non-](https://x.org)",
        "non-[[b|",
    ],
)
def test_a_word_is_whole_only_as_the_page_shows_it(before: str) -> None:
    after = "]]" if before.endswith("|") else ""

    finding = quoting(
        "significant results of the trial", f"The {before}significant results of the trial{after}."
    )

    assert finding.outcome is FAILED


@pytest.mark.parametrize(
    "before", ["<i>non</i>-", "<em>non-</em>\n", '<span class="x">non</span>-', "un<b>"]
)
def test_a_word_goes_on_behind_marks_of_html(before: str) -> None:
    source = f"The {before}important results of the trial."

    assert quoting("important results of the trial", source).outcome is FAILED


@pytest.mark.parametrize("before", ["<i>", "<b>the</b> ", "one<br>", "<p>"])
def test_a_quotation_may_begin_at_a_mark_of_html(before: str) -> None:
    source = f"See {before}important results of the trial</i><sup>3</sup> then."

    assert quoting("important results of the trial", source).outcome is PASSED


@pytest.mark.parametrize("after", ["-*free*", "-[free](https://x.org)", "](https://x.org)-free"])
def test_a_word_goes_on_behind_the_marks_that_follow_it(after: str) -> None:
    before = "[" if after.startswith("]") else ""

    finding = quoting("the store has no error", f"So {before}the store has no error{after} row.")

    assert finding.outcome is FAILED


@pytest.mark.parametrize(
    "figure",
    [
        "10\u207b\u00b3",
        "10\u207a\u2076",
        "10$^{-3}$",
        "10\u2103",
        "10\u00b75",
        "10\u22c55",
        "10\u20442",
        "10\\%",
        "10\\times5",
        "10\u2013$20",
        "10\u2033",
        "10\u20b9",
    ],
)
def test_a_figure_cut_before_its_end_fails(figure: str) -> None:
    assert quoting("the error fell to 10", f"The error fell to {figure} then.").outcome is FAILED


@pytest.mark.parametrize(
    "opening",
    [
        *("\u223c", "\u2a7d", "\u226b", "\u2213", "\u221a", "\u20b9", ">=", "<=", "n="),
        *("1\u2044", "3\u00b7", "\\~", "\\pm", "\u2212$", "$\u2212"),
    ],
)
def test_a_figure_cut_after_its_beginning_fails(opening: str) -> None:
    source = f"There were {opening}5 samples in the trial."

    assert quoting("5 samples in the trial", source).outcome is FAILED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("$5 million in the year", "It lost \u2212$5 million in the year."),
        pytest.param("-5 points in the year", "It lost <-5 points in the year."),
        pytest.param(".5 points in the year", "It lost \u2212.5 points in the year."),
        pytest.param("the dose was 5 mg", "The dose was 5 mg/kg then."),
        pytest.param("the dose was 5 mg", "The dose was 5 mg\u00b7kg then."),
        pytest.param("the dose was 5 mg", "The dose was 5 mg\u207b\u00b9 then."),
        pytest.param("the speed was 5 km", "The speed was 5 km/s then."),
        pytest.param("it kept the notes and", "It kept the notes and/or rows."),
        pytest.param("or rows of the store", "Notes and/or rows of the store."),
    ],
)
def test_a_sign_or_a_unit_cut_from_a_figure_and_a_word_cut_at_a_slash_fail(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is FAILED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("The error fell to 42", "The error fell to 42.", id="a-closing-dot"),
        pytest.param("The error fell to 42", "The error fell to 42.\u00b9 So", id="a-note-mark"),
        pytest.param("The error fell to 42", "The error fell to 42[3], so", id="a-reference"),
        pytest.param("The error fell to 42", "The error fell to **42**, so", id="emphasis"),
        pytest.param("The error fell to 42", "The error fell to 42, 43 and 44.", id="a-list"),
        pytest.param("five words of the study", "The end\u2014five words of the study\u2014is"),
        pytest.param("Five words of the study", "The end\u2014five words of the study\u2014is"),
        pytest.param("Five words of the study", "The end---five words of the study---is"),
        pytest.param("5 words of the study", "The end\u20145 words of the study.", id="long-dash"),
        pytest.param("five words of the study", "short- and five words of the study / paper"),
        pytest.param("five words of the study", "(\u2018five words of the study\u2019)"),
        pytest.param("the _whole_ of the study", "In the _whole_ of the study_", id="underscore"),
        pytest.param(
            "5 words of the study", "They are:\n\n- 5 words of the study\n- more", id="item"
        ),
        pytest.param("5 words of the study", "|5 words of the study|42|", id="a-table"),
        pytest.param(
            "\u2014 five words of the study", "Then five words of the study.", id="a-dash"
        ),
        pytest.param("- 5 words of the study", "They are:\n- 5 words of the study", id="its-dash"),
        pytest.param("five words of the study", "[five words](https://x.org) of [the study](b)."),
        pytest.param(
            "five words of [the study](b)", "The five words of [the study](b), then.", id="a-link"
        ),
        pytest.param("x^{*} is the best of all", "x^{*} is the best of all y^{*}.", id="in-a-pair"),
        pytest.param(
            "five words of the study", '[so](b.md "five words of the study")', id="a-title"
        ),
    ],
)
def test_a_quotation_may_begin_and_end_wherever_a_word_does(words: str, source: str) -> None:
    assert quoting(words, source).outcome is PASSED


@pytest.mark.parametrize("dash", ["\u2014", "\u2014\n", "\u2015"])
@pytest.mark.parametrize(
    ("words", "rule"),
    [
        pytest.param("the experiment showed a large effect", DEHYPHENATED, id="between-two"),
        pytest.param("clear\u2014the experiment showed a", DEHYPHENATED, id="over-one"),
        pytest.param(
            "clear-the experiment showed a large", DEHYPHENATED, id="over-one-typed-short"
        ),
        pytest.param("The results were clear ... the experiment showed", ELIDED, id="in-pieces"),
    ],
)
def test_a_long_dash_parts_two_words_also_where_a_line_break_hyphen_is_left_out(
    words: str, rule: MatchRule, dash: str
) -> None:
    source = (
        f"The results were clear{dash}the experi-\nment showed a large effect{dash}and we agreed."
    )

    finding = quoting(words, source)

    assert (finding.outcome, finding.matched_by) == (PASSED, rule)


def test_a_hyphen_joins_two_words_beside_a_long_dash() -> None:
    source = "It was clear\u2014the non-\nsignificant experi-\nment showed an effect."

    assert quoting("significant experiment showed an effect", source).outcome is FAILED


@pytest.mark.parametrize(
    "opening",
    [
        *(">= ", "<= ", "> ", "< ", "~ ", "\u2265 ", "\u2264\n", "\u2248 ", "\u00b1 ", "\u2265 $"),
        *("3 \u2013 ", "3 - ", "3 -\n", "$3 \u2013 $", "3\u00a0\u2013\u00a0", "3--", "$3--$"),
    ],
)
def test_a_bound_or_a_range_set_apart_belongs_to_the_figure_after_it(opening: str) -> None:
    source = f"There were {opening}5 samples in the trial."

    assert quoting("5 samples in the trial", source).outcome is FAILED


@pytest.mark.parametrize("ending", [" \u2013 20", " - 20", " \u2013 $20", "--20", " %", " \u2103"])
def test_the_end_of_a_range_or_a_sign_set_apart_belongs_to_the_figure_before_it(
    ending: str,
) -> None:
    source = f"The error fell to 10{ending} then."

    assert quoting("the error fell to 10", source).outcome is FAILED


@pytest.mark.parametrize(
    "opening",
    [
        pytest.param("- The total was 42\n- ", id="an-item-after-a-figure"),
        pytest.param("It was 42:\n\n+ ", id="an-item-with-a-plus"),
        pytest.param("> ", id="a-block-quote-at-the-start"),
        pytest.param("It was so:\n> ", id="a-block-quote"),
        pytest.param("There were n = ", id="an-equals-sign"),
        pytest.param("Then 3 \u2192 ", id="an-arrow"),
        pytest.param("The end \u2013 ", id="a-dash-after-a-word"),
        pytest.param("The end--", id="two-hyphens-after-a-word"),
        pytest.param("In 2019 \u2014 ", id="a-long-dash"),
        pytest.param("In 2019---", id="three-hyphens"),
    ],
)
def test_a_figure_stands_whole_behind_a_mark_that_is_not_its_own(opening: str) -> None:
    assert quoting("5 samples in the trial", f"{opening}5 samples in the trial.").outcome is PASSED


@pytest.mark.parametrize("space", [" ", "\u00a0", "\u202f"])
def test_a_figure_whose_thousands_are_set_apart_is_one_figure(space: str) -> None:
    source = f"The store fell to 10{space}500{space}000 notes in all then."

    assert quoting("the store fell to 10", source).outcome is FAILED
    assert quoting("the store fell to 10 500", source).outcome is FAILED
    assert quoting("000 notes in all then", source).outcome is FAILED
    assert quoting("the store fell to 10 500 000", source).outcome is PASSED


def test_a_figure_after_a_year_is_another_one() -> None:
    assert (
        quoting("300 notes were kept then", "In 2019 300 notes were kept then.").outcome is PASSED
    )


# --- text left out --------------------------------------------------------------------------------

LEFT, RIGHT = "the agent kept notes", "until the week ended"


def apart(characters: int) -> str:
    """A source whose two pieces have ``characters`` characters between them, spaces included."""
    return f"{LEFT} {'x' * (characters - 2)} {RIGHT}."


@pytest.mark.parametrize("left", [LEFT, LEFT.capitalize(), "the ag-\nent kept notes"])
def test_three_hundred_characters_may_be_left_out_and_one_more_asks_for_a_look(left: str) -> None:
    words = f"{left} \u2026 {RIGHT}"

    within, beyond = quoting(words, apart(300)), quoting(words, apart(301))

    assert (within.outcome, within.matched_by) == (PASSED, ELIDED)
    assert (beyond.outcome, beyond.matched_by) == (DOUBTFUL, None)
    assert "300 characters" in beyond.reason


def test_the_pieces_may_be_near_each_other_at_any_of_the_places_they_stand() -> None:
    source = f"{RIGHT}. {LEFT}. {'x' * 400} {LEFT}. {'x' * 400} {LEFT} long {RIGHT}."

    assert quoting(f"{LEFT} ... {RIGHT}", source).outcome is PASSED


def test_each_gap_is_measured_from_the_piece_before_it() -> None:
    source = f"{LEFT} {'x' * 250} slowly {'x' * 250} {RIGHT}."

    assert quoting(f"{LEFT} [...] slowly [...] {RIGHT}", source).outcome is PASSED
    assert quoting(f"{LEFT} [...] {RIGHT}", source).outcome is DOUBTFUL


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param(f"{RIGHT} ... {LEFT}", f"{LEFT} {RIGHT}", id="in-another-order"),
        pytest.param(f"{LEFT} ... notes until noon", f"{LEFT} until noon", id="overlapping"),
        pytest.param(f"{LEFT} ... {RIGHT}", f"{LEFT} for long", id="a-piece-that-is-not-there"),
    ],
)
def test_pieces_that_are_not_all_there_in_order_fail(words: str, source: str) -> None:
    assert quoting(words, source).outcome is FAILED


def test_pieces_that_stand_in_two_sources_fail() -> None:
    finding = quoting(
        f"{LEFT} ... {RIGHT}", LEFT, cites=f"{RIVERA}, {LIND}", **{LIND: f"So {RIGHT}."}
    )

    assert finding.outcome is FAILED


# --- what asks for a look -------------------------------------------------------------------------


def test_words_of_another_stored_source_of_the_topic_name_it_and_the_rule() -> None:
    finding = quoting(SAID.capitalize(), "Nothing.", **{LIND: f"So {SAID}."})

    assert (finding.outcome, finding.matched_by) == (DOUBTFUL, NORMALIZED)
    assert finding.reason == f"words found only in {LIND}"


def test_words_of_another_topics_source_that_is_not_cited_fail() -> None:
    files = {**SOURCES, "sources/second/okafor2019ledger.md": "Other words that stand elsewhere."}

    floor = judged(files, {**files, PAGE: f'"other words that stand elsewhere" ({RIVERA})'})

    assert floor.outcome is FAILED


@pytest.mark.parametrize(
    ("prose", "outcome"),
    [
        pytest.param("## Keep the store small always", DOUBTFUL, id="a-heading"),
        pytest.param("- [[b|keep the *store* small always]]", DOUBTFUL, id="the-text-of-a-link"),
        pytest.param('He said "keep the store small always".', FAILED, id="in-quotation-marks"),
        pytest.param("Keep the store small always-on.", FAILED, id="a-word-cut-short"),
        pytest.param("Keep the store\n\nsmall always", FAILED, id="two-passages"),
    ],
)
def test_the_topics_own_words_outside_quotation_marks_ask_for_a_look(
    prose: str, outcome: Outcome
) -> None:
    base = {**SOURCES, OTHER_PAGE: prose}

    floor = judged(base, {**base, PAGE: f'The lesson "Keep the store small always" ({RIVERA}).'})

    assert floor.outcome is outcome
    if outcome is DOUBTFUL:
        assert OTHER_PAGE in floor.findings[0].reason


@pytest.mark.parametrize(
    ("words", "outcome"),
    [
        pytest.param("the agent kept [a great many] notes", DOUBTFUL, id="an-editors-words"),
        pytest.param("[We] kept notes for a year", DOUBTFUL, id="at-the-start"),
        pytest.param("the agent kept [...] no notes", FAILED, id="an-ellipsis"),
        pytest.param("the agent kept [no](https://x.org) notes at all", FAILED, id="a-link"),
        pytest.param("the agent kept [[b|no notes]] at all", FAILED, id="a-link-to-a-page"),
    ],
)
def test_words_in_square_brackets_ask_for_a_look_when_an_editor_put_them_there(
    words: str, outcome: Outcome
) -> None:
    finding = quoting(words, "The agent kept some notes.")

    assert finding.outcome is outcome
    assert ("square brackets" in finding.reason) is (outcome is DOUBTFUL)


@pytest.mark.parametrize("mark", ["[12]", "[^3]", "[3, 4]", "[sic]", "[Lind 2018]"])
@pytest.mark.parametrize(
    "words",
    [
        pytest.param("it rose to 75 percent {} in the second month", id="a-figure-swapped"),
        pytest.param("it did not rise to 57 percent {} in the second month", id="a-not-added"),
        pytest.param("it rose to 57 {} in the second month", id="a-word-dropped-before-it"),
        pytest.param("it rose to 57 percent {} not in the second month", id="a-not-behind-it"),
        pytest.param("it rose to 75 percent {}", id="at-the-end"),
        pytest.param("{} in the first month of all", id="at-the-start"),
    ],
)
def test_a_bracket_the_cited_source_holds_there_excuses_no_other_words(
    words: str, mark: str
) -> None:
    source = f"So it rose to 57 percent {mark} in the second month."

    assert quoting(words.format(mark), source).outcome is FAILED


def test_an_index_the_cited_source_holds_is_no_editors_word() -> None:
    source = "The program reads argv[1] at the start."

    assert quoting("the program never reads argv[1] at the start", source).outcome is FAILED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("in [2019] the agent kept notes", "In that year the agent kept notes."),
        pytest.param(
            "then [the agent] kept some notes",
            "Asked why, [the agent] slept. Then it kept some notes.",
            id="the-same-bracket-elsewhere",
        ),
        pytest.param(
            "it kept [a few] notes [12] in all", "It kept 42 notes [12] in all.", id="beside-a-mark"
        ),
    ],
)
def test_a_bracket_the_cited_source_does_not_hold_there_is_an_editors(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is DOUBTFUL


def test_words_in_square_brackets_that_the_source_holds_pass() -> None:
    assert quoting("kept [a great many] notes here", "It kept [a great many] notes here.") == (
        Finding(PASSED, PAGE, "kept [a great many] notes here", f"found in {RIVERA}", EXACT)
    )


def test_a_cited_source_that_cannot_be_read_asks_for_a_look_unless_another_holds_the_words() -> (
    None
):
    files: Files = {**SOURCES, stored("opaque2001log"): None}
    cites = f"({RIVERA}, opaque2001log)"

    floor = judged(files, {**files, PAGE: f'"{SAID}" {cites}\n\n"{SAID} again" {cites}'})

    assert [finding.outcome for finding in floor.findings] == [PASSED, DOUBTFUL]
    assert floor.findings[1].reason == "opaque2001log cannot be read: not UTF-8"


@pytest.mark.parametrize("folder", [TOPIC, ".hidden"])
def test_a_quotation_that_only_a_source_that_is_not_stored_could_hold_fails(folder: str) -> None:
    page = f'"{SAID}" ([[sources/{folder}/ghost1999none]])'

    (finding,) = judged({}, {PAGE: page}).findings

    assert (finding.outcome, finding.reason) == (FAILED, "ghost1999none is not stored")


@pytest.mark.parametrize(
    ("words", "outcome", "reason"),
    [
        pytest.param(SAID, PASSED, f"found in {RIVERA}", id="its-words"),
        pytest.param(f"{SAID} again", FAILED, f"words not found in {RIVERA}", id="other-words"),
    ],
)
def test_beside_a_link_to_a_source_that_is_not_stored_the_stored_one_alone_decides(
    words: str, outcome: Outcome, reason: str
) -> None:
    cites = f"({RIVERA}, [x](../sources/{TOPIC}/ghost1999none.md))"

    (finding,) = judged(SOURCES, {**SOURCES, PAGE: f'"{words}" {cites}'}).findings

    assert (finding.outcome, finding.reason) == (outcome, reason)


def test_words_cited_only_to_a_source_that_is_not_stored_fail_wherever_else_they_stand() -> None:
    page = f'"{SAID}" ([[sources/{TOPIC}/ghost1999none]])'

    (finding,) = judged(SOURCES, {**SOURCES, PAGE: page}).findings

    assert (finding.outcome, finding.reason) == (FAILED, "ghost1999none is not stored")


def test_every_doubt_that_holds_is_named() -> None:
    files: Files = {**SOURCES, stored("opaque2001log"): None}

    floor = judged(files, {**files, PAGE: f'"{SAID}" (opaque2001log)'})

    assert floor.findings[0].reason == (
        f"words found only in {RIVERA}; opaque2001log cannot be read: not UTF-8"
    )
