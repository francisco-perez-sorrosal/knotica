"""The quotation floor, continued: a word in two parts, a block's mark, a large topic's cost.

A line may end after a hyphen, a dash or a slash that stands against the word before it. What is
broken there is one word or one figure still: whole, it is its source's, and half of it is not. The same holds of a word that begins in
brackets.
"""

from __future__ import annotations

from collections import Counter

import pytest

from knotica.core.floors import folding, quotations
from knotica.core.floors.verdict import MatchRule

from .test_quotations import (
    DOUBTFUL,
    FAILED,
    NORMALIZED,
    OTHER_PAGE,
    PAGE,
    PASSED,
    RIVERA,
    SOURCES,
    judged,
    quoting,
)

DEHYPHENATED, ELIDED = MatchRule.DEHYPHENATED, MatchRule.ELIDED

# --- broken at a line's end -----------------------------------------------------------------------

#: Words a line may break where the bar stands, each inside a sentence.
BREAKABLE = [
    pytest.param("The model gave a 5-|fold increase in throughput.", id="a-figure-and-a-word"),
    pytest.param("The stay of COVID-|19 patients fell by 3 days.", id="a-word-and-a-figure"),
    pytest.param("We served the weights of Llama-|3 on two nodes.", id="a-name-and-its-number"),
    pytest.param("The corpus holds only pre-|2020 documents then.", id="a-prefix-and-a-year"),
    pytest.param("Latency stayed at 10-|20 ms under the load.", id="a-range"),
    pytest.param("Latency stayed at 10\u2013|20 ms under the load.", id="a-range-with-a-dash"),
    pytest.param("Latency stayed at 10\u2014|20 ms under the load.", id="a-range-with-a-long-dash"),
    pytest.param("Latency stayed at 10\u2212|20 ms under the load.", id="a-range-with-a-minus"),
    pytest.param("Latency stayed at 10--|20 ms under the load.", id="a-range-with-two-hyphens"),
    pytest.param("The share rose by 5%-|10% in the year.", id="a-range-of-per-cents"),
    pytest.param("The share rose by $5-|$10 in the year.", id="a-range-of-prices"),
    pytest.param("The copy was made on 2024-|03-|15 before the move.", id="a-date"),
    pytest.param("The U.S.-|based group of the trial grew.", id="an-abbreviation"),
    pytest.param("It was over\u2014|42 notes were kept in all.", id="a-dash-between-two-clauses"),
    pytest.param("The dose was 5 mg/|kg body weight given twice.", id="a-unit"),
    pytest.param("The agent kept the notes and/|or the rows.", id="two-words-at-a-slash"),
]


@pytest.mark.parametrize("line_end", ["\n", " \r\n", "\n> "])
@pytest.mark.parametrize("sentence", BREAKABLE)
def test_a_word_that_its_source_breaks_after_the_hyphen_or_slash_is_one_word(
    sentence: str, line_end: str
) -> None:
    finding = quoting(sentence.replace("|", ""), sentence.replace("|", line_end))

    assert (finding.outcome, finding.matched_by) == (PASSED, DEHYPHENATED)


@pytest.mark.parametrize("line_end", ["\n", " \r\n"])
@pytest.mark.parametrize("sentence", BREAKABLE)
def test_a_word_that_the_page_breaks_after_the_hyphen_or_slash_is_one_word(
    sentence: str, line_end: str
) -> None:
    finding = quoting(sentence.replace("|", line_end), sentence.replace("|", ""))

    assert (finding.outcome, finding.matched_by) == (PASSED, DEHYPHENATED)


def test_a_piece_beside_text_left_out_may_hold_a_broken_word() -> None:
    finding = quoting(
        "The model gave \u2026 a 5-fold increase", "The model gave us all a 5-\nfold increase."
    )

    assert (finding.outcome, finding.matched_by) == (PASSED, ELIDED)


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("stayed at 1020 ms under load", "It stayed at 10-\n20 ms under load."),
        pytest.param("stayed at 10 20 ms under load", "It stayed at 10-\n20 ms under load."),
        pytest.param("stayed at 10-20 ms under load", "It stayed at 1020 ms under load."),
        pytest.param("stayed at 10-20 ms under load", "It stayed at 10 -\n20 ms under load."),
        pytest.param("stayed at 10-30 ms under load", "It stayed at 10-\n20 ms under load."),
        pytest.param("a gain of 5fold in all", "It was a gain of 5-\nfold in all."),
        pytest.param("a gain of 6-fold in all", "It was a gain of 5-\nfold in all."),
        pytest.param(
            "a stay of COVID19 patients then", "It was a stay of COVID-\n19 patients then."
        ),
        pytest.param("the dose was 5 mgkg", "The dose was 5 mg/\nkg."),
        pytest.param("the dose was 5 mg-kg", "The dose was 5 mg/\nkg."),
        pytest.param("it fell by -5 points then", "It fell by 5-\npoints then."),
        pytest.param("it fell by 5 points then", "It fell by -\n5 points then."),
        pytest.param("it fell by -5 points then", "It fell by +\n5 points then."),
        pytest.param("a dose of significant size here", "A dose of non-\nsignificant size here."),
    ],
)
def test_a_broken_word_keeps_its_hyphen_and_forgives_no_other_figure_sign_or_word(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is FAILED


@pytest.mark.parametrize("line_end", ["", "\n"])
@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("the model gave a 5", "The model gave a 5-|fold increase in throughput."),
        pytest.param("fold increase in throughput here", "A 5-|fold increase in throughput here."),
        pytest.param("19 patients left the trial", "Then COVID-|19 patients left the trial."),
        pytest.param("the error fell to 3", "The error fell to 3--|5 units."),
        pytest.param("5 units in the trial", "It was 3--|5 units in the trial."),
        pytest.param("10% of the patients left", "Some 5%-|10% of the patients left."),
        pytest.param("10% of the patients left", "Some 5%--|10% of the patients left."),
        pytest.param("the share fell to 5%", "The share fell to 5%-|10% then."),
        pytest.param("the share fell to 5%-", "The share fell to 5%-|10% then."),
        pytest.param("the share fell to 5%", "The share fell to 5%\u2013|10% then."),
        pytest.param("the share fell to 5%", "The share fell to 5%\u2212|10% then."),
        pytest.param("the share fell to 5%", "The share fell to 5%--|10% then."),
        pytest.param("the angle fell to 5\u00b0", "The angle fell to 5\u00b0\u2013|10\u00b0 then."),
        pytest.param("the share fell to 1", "The share fell to 1/|2 then."),
        pytest.param("2 of the store was kept", "Then 1/|2 of the store was kept."),
    ],
)
def test_half_of_a_word_that_a_line_breaks_after_its_hyphen_or_a_figures_slash_fails(
    words: str, source: str, line_end: str
) -> None:
    assert quoting(words, source.replace("|", line_end)).outcome is FAILED


@pytest.mark.parametrize("mark", ["", "`"])
def test_a_quotation_may_begin_and_end_at_a_folders_name_that_ends_in_a_slash(mark: str) -> None:
    source = f"It keeps the pa-\npers in the {mark}sources/{mark} folder of the open va-\nult."

    assert quoting(f"pers in the {mark}sources/{mark} folder", source).outcome is FAILED
    assert quoting("folder of the open va-\nult", source).outcome is PASSED
    assert quoting("folder of the open vault", source).outcome is PASSED
    assert quoting(f"keeps the pa-\npers in the {mark}sources/{mark}", source).outcome is PASSED
    assert quoting(f"keeps the papers in the {mark}sources/{mark}", source).outcome is PASSED


def test_accepted_limit_half_of_a_unit_that_a_line_breaks_after_its_slash_passes() -> None:
    assert quoting("the dose was 5 mg", "The dose was 5 mg/kg then.").outcome is FAILED
    assert quoting("the dose was 5 mg", "The dose was 5 mg/\nkg then.").outcome is PASSED


@pytest.mark.parametrize("words", ["2 of the papers was kept", "2 of the pa-\npers was kept"])
def test_half_of_a_fraction_fails_also_beside_a_word_that_a_line_breaks(words: str) -> None:
    source = "Then 1/\n2 of the pa-\npers was kept."

    assert quoting(words, source).outcome is FAILED
    assert quoting(f"Then 1/{words}", source).outcome is PASSED


def test_accepted_limit_half_of_a_range_of_per_cents_set_apart_passes() -> None:
    source = "The share fell to 5% \u2013 10% then."

    assert quoting("the share fell to 5%", source).outcome is PASSED
    assert quoting("the share fell to 5% \u2013 10%", source).outcome is PASSED


def test_a_per_cent_may_end_beside_a_word_that_a_hyphen_joins_to_it() -> None:
    assert quoting("the whole store is 100%", "The whole store is 100%-free now.").outcome is PASSED


# --- begun in brackets ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "before",
    [
        *("(non-)", "(un)", "(in)", "[un]", "{un}", "**(un)**", "(*un*)", "(<i>un</i>)"),
        *("(non)-", "(non)-\n", "(non)\u2013", "(and)/"),
    ],
)
@pytest.mark.parametrize("words", ["linear models fit the data", "linear mod-\nels fit the data"])
def test_a_word_cut_after_the_brackets_that_begin_it_fails(words: str, before: str) -> None:
    source = f"We show that {before}linear models fit the data equally well."

    assert quoting(words, source).outcome is FAILED
    assert quoting(f"We show ... {words}", source).outcome is FAILED


@pytest.mark.parametrize(
    ("words", "before"),
    [(")linear models fit the data", "(non-)"), ("-linear models fit the data", "(non)-")],
)
def test_a_word_cut_at_the_sign_that_joins_it_to_its_beginning_fails(
    words: str, before: str
) -> None:
    source = f"We show that {before}linear models fit the data equally well."

    assert quoting(words, source).outcome is FAILED


def test_a_figure_cut_after_a_bracket_fails() -> None:
    assert quoting("5 samples in the trial", "Of (1)5 samples in the trial.").outcome is FAILED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("(non-)linear models fit the data", "So (non-)linear models fit the data."),
        pytest.param(
            "that (non-)linear models fit the data", "See that (non-)linear models fit the data."
        ),
        pytest.param("five words of the study", "It ended (at last) five words of the study."),
        pytest.param("five words of the study", "It ended (at last)\nfive words of the study."),
        pytest.param("five words of the study", "It ended (at last): five words of the study."),
        pytest.param("five words of the study", "It ended [3] \u2013 five words of the study."),
        pytest.param("five words of the study", "It ended (at last)\u2014five words of the study."),
        pytest.param("five words (of the study)", "The five words (of the study) ended."),
        pytest.param("five words of the study", "The end (five words of the study)."),
        pytest.param(
            "five words of the study", "[It](https://x.org) (five words of the study)-free."
        ),
        pytest.param("fit the data equally well", "(Non-)linear models fit the data equally well."),
    ],
)
def test_a_quotation_may_begin_and_end_beside_a_bracket(words: str, source: str) -> None:
    assert quoting(words, source).outcome is PASSED


# --- across the marks that open a block -----------------------------------------------------------

TABLE = "| Method | Verdict |\n|:---|---|\n| Dense search | works well |\n| Sparse search | works badly |"


@pytest.mark.parametrize(
    ("words", "source"),
    [
        *(
            pytest.param(
                "ran to the end. Then it stopped",
                f"They say:\n\n{mark} It ran to the end.{apart}{mark} Then it stopped.",
                id=f"two-items-{name}",
            )
            for mark, name in (("-", "hyphen"), ("*", "star"), ("+", "plus"))
            for apart in ("\n", "\r\n", "\n\n", "\n  ")
        ),
        pytest.param(
            "ran to the end Then it stopped",
            "> - It ran to the end\n> - Then it stopped",
            id="two-items-of-a-block-quote",
        ),
        pytest.param(
            "is up 5% The cost is down", "- The gain is up 5%\n- The cost is down", id="a-per-cent"
        ),
        pytest.param("works well Sparse search works badly", TABLE, id="two-rows-of-a-table"),
        pytest.param("Method Verdict Dense search works", TABLE, id="a-table-head-and-its-row"),
        pytest.param(
            "works well Sparse search works badly",
            TABLE.replace("\n", "\r\n> "),
            id="two-rows-in-a-block-quote",
        ),
        pytest.param(
            "works well Sparse search works badly",
            "Method | Verdict\n--- | ---\nDense search | works well\nSparse search | works badly",
            id="two-rows-with-no-pipe-at-their-ends",
        ),
        pytest.param(
            "one 5 two 7 in all",
            "| Run | Count |\n|--|--|\n| one | 5 |\n| two | 7 |\n\nin all",
            id="rows-that-end-in-a-figure",
        ),
        pytest.param(
            "works badly It ran to the end", f"{TABLE}\n\nIt ran to the end.", id="after-a-table"
        ),
        pytest.param(
            "ran to the end. Dense search works",
            "It ran to the end.\n\n| Dense search | works |\n|---|---|\n",
            id="before-a-table",
        ),
        *(
            pytest.param(
                "ran to the end. Later It stopped",
                f"It ran to the end.\n{heading}\nIt stopped.",
                id=f"a-paragraph-and-the-heading-after-it-{name}",
            )
            for heading, name in (
                ("\n## Later\n", "apart"),
                ("###### Later", "close"),
                ("\n## Later ##\n", "closed"),
                ("\n   # **Later**\n", "indented"),
            )
        ),
        pytest.param(
            "ran to the end. 3. Results of the trial",
            "It ran to the end.\n\n## 3. Results of the trial",
            id="a-heading-that-holds-its-number",
        ),
        pytest.param(
            "ran to the end. k-means did not",
            "- It ran to the end.\n- k-means did not",
            id="k-means",
        ),
        pytest.param(
            "ran to the end. A store was kept",
            "- It ran to the end.\n- A store was kept",
            id="an-article",
        ),
        pytest.param(
            "Results of the trial It ran", "- Results of the trial\n\n# It ran", id="after-an-item"
        ),
    ],
)
def test_a_quotation_may_run_over_the_marks_that_open_a_block(words: str, source: str) -> None:
    finding = quoting(words, source)

    assert (finding.outcome, finding.matched_by) == (PASSED, NORMALIZED)


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param(
            "ran to the end. Then it stopped",
            "- It ran to the end.\n- Nobody saw it.\n- Then it stopped.",
            id="two-items",
        ),
        pytest.param(
            "Method Verdict Sparse search works badly", TABLE, id="two-rows-with-one-between"
        ),
        pytest.param(
            "ran to the end. Later on",
            "It ran to the end.\n\n## Results\n\n## Later on",
            id="a-paragraph-and-a-heading-further-on",
        ),
    ],
)
def test_blocks_that_do_not_stand_next_to_each_other_joined_with_no_mark_fail(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is FAILED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param("* The run ended so well", "- It began.\n* The *run* ended so well."),
        pytest.param("+ The run ended so well", "- It began.\n+ The *run* ended so well."),
        pytest.param(
            "## Results The model improved then",
            "It ran.\n\n## Results\n\nThe *model* improved then.",
        ),
        pytest.param(
            "ran to the end. - Then it stopped", "- It ran to *the* end.\n- Then it stopped."
        ),
        pytest.param("ran to the end. ## Later on", "It ran to *the* end.\n\n## Later on"),
        pytest.param(
            "5 notes were kept - Then it stopped",
            "Of 42\n- 5 *notes* were kept\n- Then it stopped.",
        ),
        pytest.param(
            "ran to the end. - Then it stopped", "> It ran to *the* end.\n>\n> - Then it stopped."
        ),
        pytest.param("well | | Sparse search | works badly", TABLE.replace("works well", "*well*")),
        pytest.param(
            "used Adam + weight decay in all", "The run used *Adam*\n+ weight decay in all."
        ),
        pytest.param(
            "the model - unlike the others - learns",
            "So *the* model\n- unlike the others - learns.",
        ),
        pytest.param(
            "used Adam + weight \u2026 in all", "The run used *Adam*\n+ weight decay in all."
        ),
    ],
)
def test_a_quotation_may_show_the_marks_its_source_has_at_the_start_of_a_line(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is PASSED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        pytest.param(
            "used Adam - weight decay in all", "The run used Adam\n+ weight decay in all."
        ),
        pytest.param(
            "used Adam + weight decay in all", "The run used Adam\n- weight decay in all."
        ),
        pytest.param("so it is - 5 degrees there", "So it is\n+ 5 degrees there."),
        pytest.param("+ weight decay in all runs", "It used Adam - weight decay in all runs."),
        pytest.param("+ weight decay in all runs", "It used Adam\n- weight decay in all runs."),
        pytest.param("so it is - 5 degrees there", "So it is 5 degrees\n- there."),
    ],
)
def test_a_mark_a_quotation_shows_is_the_one_its_source_has(words: str, source: str) -> None:
    assert quoting(words, source).outcome is FAILED


def test_pieces_that_show_a_mark_and_stand_far_apart_ask_for_a_look() -> None:
    source = f"The run used *Adam*\n+ weight decay {'x' * 400} in all."

    assert quoting("used Adam + weight decay \u2026 in all", source).outcome is DOUBTFUL


def test_accepted_limit_two_numbered_items_need_the_number_that_stands_between_them() -> None:
    source = "1. It ran to the end.\n2. Then it stopped."

    assert quoting("ran to the end. 2. Then it stopped", source).outcome is PASSED
    assert quoting("ran to the end. Then it stopped", source).outcome is FAILED
    assert quoting("ran to the end. 3. Then it stopped", source).outcome is FAILED


@pytest.mark.parametrize(
    "figure", ["5 degrees", "$5 a day", "**5** degrees", "~5 degrees", "\u00bd of it"]
)
@pytest.mark.parametrize("mark", ["-", "+", "*"])
def test_a_mark_before_a_figure_at_a_line_start_is_kept_since_it_may_be_its_sign(
    mark: str, figure: str
) -> None:
    source = f"In the night it fell by\n{mark} {figure} in all."
    typed = figure.replace("*", "")

    assert quoting(f"it fell by {mark} {typed} in all", source).outcome is PASSED
    assert quoting(f"it fell by {typed} in all", source).outcome is FAILED
    for other in {"-", "+", "*"} - {mark}:
        assert quoting(f"it fell by {other} {typed} in all", source).outcome is FAILED


@pytest.mark.parametrize("end", ["3", "3%", "$3", "3 "])
def test_a_range_wrapped_before_its_dash_stays_a_range(end: str) -> None:
    source = f"It took some {end}\n- 5 weeks in all."

    assert quoting(f"took some {end} - 5 weeks in all", source).outcome is PASSED
    assert quoting(f"took some {end} 5 weeks in all", source).outcome is FAILED
    assert quoting("5 weeks in all then", f"{source[:-1]} then.").outcome is PASSED


@pytest.mark.parametrize(
    "term", ["x", "x\u00b2", "x\u2099", "\u03bb|w|", "\\lambda w", "$\\lambda$ w", "f(x)", "b_1"]
)
@pytest.mark.parametrize("mark", ["-", "+"])
def test_the_sign_of_a_formulas_term_at_a_line_start_is_kept(mark: str, term: str) -> None:
    source = f"The loss is then L\n{mark} {term} for each row."

    assert quoting(f"loss is then L {mark} {term} for each row", source).outcome is PASSED
    assert quoting(f"loss is then L {term} for each row", source).outcome is FAILED


@pytest.mark.parametrize(
    "text",
    [
        "P(a | b) is the share",
        "the size |x| is the share",
        "|x| + |y|",
        "run a \\| b on it",
        "it is a - b and a + b",
        "it is a * b and # c",
        "it is #1 and C# code",
        "\u2013 so it was then",
    ],
)
def test_a_sign_that_opens_no_block_is_text(text: str) -> None:
    source = f"We saw that\n{text}\nin the store of the group."
    bare = " ".join(text.translate(dict.fromkeys(map(ord, "|-+*#\u2013"), " ")).split())

    assert quoting(f"saw that {text} in the store", source).outcome is PASSED
    assert quoting(f"saw that {bare} in the store", source).outcome is FAILED


@pytest.mark.parametrize(
    ("code", "mark"),
    [
        ("```\n{}\n# {}\n```", "#"),
        ("~~~ python\n{}\n# {}\n~~~", "#"),
        ("> ```\n> {}\n> # {}\n> ```", "#"),
        ("- ```\n  {}\n  # {}\n  ```", "#"),
        ("```diff\n{}\n- {}\n```", "-"),
        ("$$\n{}\n+ {}\n$$", "+"),
    ],
)
def test_a_block_of_code_or_a_formula_holds_no_marks_up_to_where_it_closes(
    code: str, mark: str
) -> None:
    block = code.format("keep all the rows", "drop all the rows")
    source = f"So it is:\n\n{block}\n\n- It ran to the end.\n- Then it stopped.\n"

    assert quoting(f"the rows {mark} drop all the rows", source).outcome is PASSED
    assert quoting("the rows drop all the rows", source).outcome is FAILED
    assert quoting("ran to the end. Then it stopped", source).outcome is PASSED


@pytest.mark.parametrize(
    ("row", "apart", "joined"),
    [
        ("were kept | 3 | 500", "were kept 3 | 500 notes", "were kept 3 500 notes"),
        ("were kept | 3 | - | 5", "were kept 3 | - | 5 notes", "were kept 3 - 5 notes"),
        ("were kept | - | 5", "were kept - | 5 notes", "were kept - 5 notes"),
        ("were kept | 5 | % |", "were kept 5 | % notes", "were kept 5 % notes"),
        ("were kept < | 5", "were kept < | 5 notes", "were kept < 5 notes"),
        ("were non- | linear", "were non- | linear notes", "were nonlinear notes"),
    ],
)
def test_two_cells_that_would_make_one_figure_or_word_keep_the_pipe_between_them(
    row: str, apart: str, joined: str
) -> None:
    source = (
        f"| Name | Count | Rest | End |\n|--|--|--|--|\n| All {row} |\n| notes in | the store |"
    )

    assert quoting(f"all {apart} in the store", source).outcome is PASSED
    assert quoting(f"all {joined} in the store", source).outcome is FAILED


@pytest.mark.parametrize(
    "after", ["## 500 notes were lost", "| 500 notes | lost |\n|---|---|", "- 500 notes were lost"]
)
def test_a_figure_and_the_one_that_opens_the_next_block_stay_two(after: str) -> None:
    source = f"So the store fell to 3\n\n{after}"

    assert quoting("the store fell to 3", source).outcome is PASSED
    assert quoting("store fell to 3 500 notes", source).outcome is FAILED


def test_an_item_right_below_a_table_ends_it() -> None:
    source = f"{TABLE}\n- We saw that P(a | b) is the share"

    assert quoting("saw that P(a | b) is the share", source).outcome is PASSED
    assert quoting("saw that P(a b) is the share", source).outcome is FAILED


def test_a_link_with_a_pipe_in_a_row_shows_its_text() -> None:
    source = "| Page | Note |\n|---|---|\n| [[t/key\\|the study]] | so long |\n| [[a/b|it]] | ran |"

    assert quoting("the study so long it ran", source).outcome is PASSED


@pytest.mark.parametrize(
    ("words", "source"),
    [
        ("the open store/ It ran on", "- The open `store/`\n- It ran on"),
        ("after the break<br> It ran on", "After the break<br>\n- It ran on"),
    ],
)
def test_a_slash_or_a_mark_of_html_does_not_go_on_with_the_word_of_the_next_block(
    words: str, source: str
) -> None:
    assert quoting(words, source).outcome is PASSED


@pytest.mark.parametrize("mark", ["- ", "## "])
def test_a_word_or_a_formula_that_the_line_before_leaves_open_keeps_the_mark(mark: str) -> None:
    assert quoting("the loss is = noise here", f"So the loss is =\n{mark}noise here.").outcome is (
        FAILED
    )
    assert quoting(
        "noise was in the store", f"So the non-\n{mark}noise was in the store"
    ).outcome is (PASSED)


@pytest.mark.parametrize("sign", ["-", "+", "*"])
def test_accepted_limit_a_sign_before_a_word_at_a_line_start_may_be_left_out(sign: str) -> None:
    source = f"The run used Adam\n{sign} weight decay in all."

    assert quoting("run used Adam weight decay in all", source).outcome is PASSED


# --- a topic of many passages ---------------------------------------------------------------------

#: So many that a cache of a fixed, ordinary size would not hold the three readings of each.
PASSAGES = 6000


def test_false_quotations_read_each_text_of_a_large_topic_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    times_read: Counter[str] = Counter()

    def counting(text: str) -> str:
        times_read[text] += 1
        return folding.fold(text)

    monkeypatch.setattr(quotations, "fold", counting)
    notes = [f"note number {n}" for n in range(PASSAGES)]
    base = {**SOURCES, OTHER_PAGE: "\n".join(f"- {note}" for note in notes)}
    said = [f'It says "no source holds the words {n}" ({RIVERA}).' for n in range(3)]

    floor = judged(base, {**base, PAGE: "\n\n".join(said)})

    assert [finding.outcome for finding in floor.findings] == [FAILED] * 3
    assert {times_read[note] for note in notes} == {1}
