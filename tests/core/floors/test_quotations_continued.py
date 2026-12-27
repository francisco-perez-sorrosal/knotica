"""The quotation floor, continued: a word in two parts, and what a large topic costs.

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
    FAILED,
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
