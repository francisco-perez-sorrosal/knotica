"""The canary's deterministic checks (``evals.canary.checks``): five flags and one equality.

Each check is a pure function of the candidate and of what it is compared with. A flag
never drops a candidate and carries no text of it; the only thing that drops one before
a review is equal normalised text. Every boundary the specification names is a test:
seven words against eight, two words against three, a similarity just under 0.6 against
exactly 0.6, a word that merely contains one of the listed words.
"""

import ast
import hashlib
import sys
from fractions import Fraction
from pathlib import Path

import pytest

from knotica.core.records.qa import normalised_words, question_digest
from knotica.evals.canary import checks
from knotica.evals.canary.checks import (
    ANSWER_MIN_WORDS,
    COPIED_RUN_WORDS,
    DOCUMENT_WORDS,
    NEAR_DUPLICATE_THRESHOLD,
    answer_in_question,
    copied_wording,
    equal_text,
    flags_for,
    near_duplicate,
    quote_not_found,
    refers_to_document,
)
from knotica.evals.canary.seal import Flag

RECORD = (
    "The harbour pilot boards an incoming vessel at the outer buoy,\n"
    "then   steers it through the channel at no more than six knots."
)
SENTENCE_WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]


def _numbered(count: int, *, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{index}" for index in range(count))


# ---------------------------------------------------------------------------
# The normalisation the word checks share with the digest
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "What does the Harbour Pilot do?",
        "  spaced   out,\tpunctuated; and CASED -- text  ",
        "Straße ＷＩＤＥ ﬁnal",
        "",
        "?!. ,;:",
        "version 2.10 of the 3rd plan",
    ],
)
def test_the_words_are_the_ones_the_question_digest_hashes(text: str) -> None:
    normalised = " ".join(normalised_words(text)).encode("utf-8")

    assert hashlib.sha256(normalised).hexdigest() == question_digest(text)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Hello, World!", ("hello", "world")),
        ("", ()),
        ("?!.", ()),
        ("a-b_c  d", ("a", "b", "c", "d")),
    ],
)
def test_words_are_letters_and_digits_folded_to_lower_case(
    text: str, words: tuple[str, ...]
) -> None:
    assert normalised_words(text) == words


#: Computed before the normalisation kept combining marks, and cross-checked with
#: ``printf <normalised text> | shasum -a 256`` for three of them: a text with no such
#: mark must give the digest it always gave.
UNCHANGED_DIGESTS = [
    (
        "What does the Harbour Pilot do?",
        "de78790b2fd3743a9b18b3e115858e429aa8004661a0ec9a9019107341301d1b",
    ),
    ("Is 2 > 1?", "cc642b14555c770edb2ddb8e54ced361846b6e9102b9762a3d741b0ccbc8e319"),
    (
        "Straße ＷＩＤＥ ﬁnal",
        "cfbc50ea955633af1117151b37cbaa6d59d39360f107bfe6020d02b842eaa77c",
    ),
    (
        "Café — déjà vu?",
        "916a04a8802bad125f50a9f8fc9a2daebd11c7d66a023c62b4d8029f672de63f",
    ),
    (
        "Что такое лоцман?",
        "c5e4bfb574a713251a275a10d4fc9e9859d79f24410c5d0ad5d38951d8b78085",
    ),
    ("港口引航员做什么？", "beeb17b17678043acdc4bb78c091cd555b750b79735cf9f2b3729bc36a956591"),
    (
        "version 2.10 of the 3rd plan",
        "e9aa41e619577adcbd9381a3e678099e37ffe30f0159a0766be17017f86d6867",
    ),
    ("x² and ﬁnal", "b5ec5e8096c952ccc3184a6a1c802d0a66ab86909f6fb1c62de7ad6db5eb0fb9"),
]


@pytest.mark.parametrize(("text", "digest"), UNCHANGED_DIGESTS)
def test_a_text_without_a_combining_mark_keeps_the_digest_it_always_had(
    text: str, digest: str
) -> None:
    assert question_digest(text) == digest


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("What does \u0915\u093f mean", "What does \u0915\u0947 mean"),
        ("\u0915\u093f \u0915\u0940 \u0915\u0947", "\u0915 \u0915 \u0915"),
        ("\u0e01\u0e34\u0e19", "\u0e01\u0e38\u0e19"),
        ("\u0e01\u0e48\u0e32", "\u0e01\u0e49\u0e32"),
    ],
    ids=["devanagari-vowel-sign", "devanagari-three-signs", "thai-vowel", "thai-tone"],
)
def test_words_that_differ_only_in_a_combining_mark_do_not_share_a_digest(
    first: str, second: str
) -> None:
    assert question_digest(first) != question_digest(second)


def test_a_combining_mark_stays_in_its_word() -> None:
    assert normalised_words("\u0915\u093f, \u0915\u0947!") == ("\u0915\u093f", "\u0915\u0947")


def test_equal_text_tells_two_devanagari_questions_apart() -> None:
    held = frozenset({question_digest("What does \u0915\u0947 mean")})

    assert not equal_text("What does \u0915\u093f mean", held)


def test_the_word_checks_do_not_carry_a_normalisation_of_their_own() -> None:
    source = Path(checks.__file__).read_text(encoding="utf-8")

    assert "isalnum" not in source


# ---------------------------------------------------------------------------
# equal_text: the one check that drops before any review
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "candidate",
    [
        "What does the harbour pilot do?",
        "WHAT DOES THE HARBOUR PILOT DO",
        "what does   the harbour pilot do ??",
        "What does the harbour-pilot do!",
    ],
)
def test_text_equal_up_to_case_punctuation_and_spacing_is_equal(candidate: str) -> None:
    held = frozenset({question_digest("What does the harbour pilot do?")})

    assert equal_text(candidate, held) is True


@pytest.mark.parametrize(
    "candidate",
    ["What does the harbour pilot do first?", "What does the harbour pilots do?", ""],
)
def test_text_that_differs_in_a_word_is_not_equal(candidate: str) -> None:
    held = frozenset({question_digest("What does the harbour pilot do?")})

    assert equal_text(candidate, held) is False


def test_nothing_is_equal_to_an_empty_set_of_held_digests() -> None:
    assert equal_text("What does the harbour pilot do?", frozenset()) is False


# ---------------------------------------------------------------------------
# quote-not-found
# ---------------------------------------------------------------------------


def test_a_quote_that_occurs_in_the_record_is_found() -> None:
    assert quote_not_found("boards an incoming vessel", RECORD) is False


def test_a_quote_is_found_across_a_line_break_and_a_run_of_spaces() -> None:
    assert quote_not_found("outer buoy, then steers it", RECORD) is False


def test_a_quote_with_its_own_whitespace_runs_collapsed_is_found() -> None:
    assert quote_not_found("boards   an\nincoming\tvessel", RECORD) is False


def test_a_quote_that_is_not_in_the_record_is_not_found() -> None:
    assert quote_not_found("boards an outgoing vessel", RECORD) is True


def test_a_quote_differing_only_in_case_is_not_found() -> None:
    assert quote_not_found("Boards An Incoming Vessel", RECORD) is True


# ---------------------------------------------------------------------------
# refers-to-document
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("word", sorted(DOCUMENT_WORDS))
def test_a_question_naming_a_document_word_refers_to_the_document(word: str) -> None:
    assert refers_to_document(f"What does the {word.upper()}, as written, say about buoys?") is True


def test_the_listed_words_are_the_seven_of_the_specification() -> None:
    assert DOCUMENT_WORDS == {
        "document",
        "source",
        "passage",
        "text",
        "page",
        "section",
        "article",
    }


@pytest.mark.parametrize(
    "question",
    [
        "What speed limit applies in the channel?",
        "Which context applies in the channel?",
        "What do the sources say?",
        "Where does the textbook place the buoy?",
    ],
)
def test_a_word_that_only_contains_or_extends_a_listed_word_does_not_refer(question: str) -> None:
    assert refers_to_document(question) is False


# ---------------------------------------------------------------------------
# answer-in-question
# ---------------------------------------------------------------------------


def test_an_answer_of_three_words_inside_the_question_is_found() -> None:
    assert answer_in_question("Is the blue harbour buoy the one in use?", "Blue harbour buoy.")


def test_an_answer_of_two_words_inside_the_question_is_not_found() -> None:
    assert ANSWER_MIN_WORDS == 3
    assert not answer_in_question("Is the blue harbour buoy in use?", "Blue harbour")


def test_an_answer_whose_words_are_apart_in_the_question_is_not_found() -> None:
    assert not answer_in_question("Is the blue and harbour and buoy in use?", "blue harbour buoy")


def test_an_answer_that_ends_inside_a_longer_word_of_the_question_is_not_found() -> None:
    assert not answer_in_question("Is the blue harbour buoys list long?", "blue harbour buoy")


def test_an_answer_with_no_words_is_not_found() -> None:
    assert not answer_in_question("Is anything left?", "")


# ---------------------------------------------------------------------------
# copied-wording
# ---------------------------------------------------------------------------


def test_a_run_of_eight_words_shared_with_the_record_is_copied() -> None:
    record = f"Intro words here. {' '.join(SENTENCE_WORDS)} and then more."

    assert COPIED_RUN_WORDS == 8
    assert copied_wording(f"Why does {' '.join(SENTENCE_WORDS)} matter?", record) is True


def test_a_run_of_seven_words_shared_with_the_record_is_not_copied() -> None:
    record = f"Intro words here. {' '.join(SENTENCE_WORDS)} and then more."

    assert copied_wording(f"Why does {' '.join(SENTENCE_WORDS[:7])} matter?", record) is False


def test_eight_words_shared_in_two_broken_runs_are_not_copied() -> None:
    record = "alpha bravo charlie delta zulu echo foxtrot golf hotel"

    assert copied_wording("alpha bravo charlie delta echo foxtrot golf hotel", record) is False


def test_the_copied_run_is_found_whatever_its_case_and_punctuation_in_the_record() -> None:
    record = "ALPHA, bravo; Charlie -- delta (echo) foxtrot. Golf! hotel"

    assert copied_wording(" ".join(SENTENCE_WORDS), record) is True


def test_a_question_shorter_than_the_run_is_never_copied() -> None:
    assert copied_wording("alpha bravo", "alpha bravo charlie") is False


# ---------------------------------------------------------------------------
# near-duplicate
# ---------------------------------------------------------------------------


def _with_overlap(shared: int, only_candidate: int, only_other: int) -> tuple[str, str]:
    common = _numbered(shared, prefix="s")
    return (
        f"{common} {_numbered(only_candidate, prefix='c')}",
        f"{common} {_numbered(only_other, prefix='o')}",
    )


def test_a_similarity_of_exactly_six_tenths_is_a_near_duplicate() -> None:
    candidate, other = _with_overlap(shared=6, only_candidate=2, only_other=2)

    assert NEAR_DUPLICATE_THRESHOLD == Fraction(3, 5)
    assert near_duplicate(candidate, [other]) is True


def test_a_similarity_just_under_six_tenths_is_not_a_near_duplicate() -> None:
    candidate, other = _with_overlap(shared=10, only_candidate=4, only_other=3)  # 10/17

    assert near_duplicate(candidate, [other]) is False


def test_the_same_words_in_another_order_and_case_are_a_near_duplicate() -> None:
    assert near_duplicate("Pilot harbour THE boards", ["the harbour pilot boards"]) is True


def test_one_close_question_among_distant_ones_is_enough() -> None:
    candidate, close = _with_overlap(shared=9, only_candidate=1, only_other=1)

    assert near_duplicate(candidate, ["nothing in common here", close, "nor here"]) is True


def test_a_question_with_no_other_to_compare_with_is_not_a_near_duplicate() -> None:
    assert near_duplicate("What does the pilot do?", []) is False


def test_a_question_with_no_words_is_not_a_near_duplicate_of_one_with_none() -> None:
    assert near_duplicate("?!", ["..."]) is False


def test_the_others_may_be_a_single_pass_iterable() -> None:
    candidate, other = _with_overlap(shared=6, only_candidate=2, only_other=2)

    assert near_duplicate(candidate, iter([other])) is True


# ---------------------------------------------------------------------------
# flags_for: the five are independent and never a drop
# ---------------------------------------------------------------------------

_QUIET = {
    "question": "Which speed applies in the channel?",
    "answer": "Six knots.",
    "support": "no more than six knots",
    "record_text": RECORD,
    "compared_with": (),
}


def _flags(**changes: object) -> frozenset[Flag]:
    return flags_for(**{**_QUIET, **changes})  # type: ignore[arg-type]


def test_a_candidate_that_trips_nothing_earns_no_flag() -> None:
    assert _flags() == frozenset()


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"support": "outgoing vessel"}, Flag.QUOTE_NOT_FOUND),
        ({"question": "Which speed does the document give?"}, Flag.REFERS_TO_DOCUMENT),
        (
            {"question": "Is six knots at most the limit?", "answer": "six knots at most"},
            Flag.ANSWER_IN_QUESTION,
        ),
        (
            {"question": "Why does the outer buoy then steers it through the channel at no"},
            Flag.COPIED_WORDING,
        ),
        (
            {"compared_with": ("Which speed applies in the channel today?",)},
            Flag.NEAR_DUPLICATE,
        ),
    ],
)
def test_each_check_earns_its_own_flag_alone(changes: dict[str, object], expected: Flag) -> None:
    assert _flags(**changes) == frozenset({expected})


def test_a_candidate_can_earn_every_flag_at_once() -> None:
    every = _flags(
        question="Why does the document say at the outer buoy then steers it through the channel?",
        answer="the outer buoy then steers",
        support="outgoing vessel",
        compared_with=("Why does the document say at the outer buoy then steers it?",),
    )

    assert every == frozenset(Flag)


def test_a_flag_is_a_name_of_the_closed_set_and_holds_no_text_of_the_candidate() -> None:
    earned = _flags(question="Which speed does the document give?", support="outgoing vessel")

    assert all(isinstance(flag, Flag) for flag in earned)
    assert [flag.value for flag in sorted(earned)] == ["quote-not-found", "refers-to-document"]


def test_the_checks_leave_the_text_they_read_as_they_found_it() -> None:
    others = ["Which speed applies in the channel today?"]
    before = (RECORD, tuple(others))

    flags_for(**{**_QUIET, "compared_with": others})  # type: ignore[arg-type]

    assert (RECORD, tuple(others)) == before


# ---------------------------------------------------------------------------
# The module is pure
# ---------------------------------------------------------------------------


def test_the_module_imports_only_the_standard_library_the_record_digest_and_the_seal() -> None:
    tree = ast.parse(Path(checks.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module.split(".")[0] if node.module else ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    } | {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    outside = {name for name in imported if name not in sys.stdlib_module_names}

    assert outside == {"knotica"}
    knotica = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("knotica")
    }
    assert knotica <= {"knotica.core.records.qa", "knotica.evals.canary.seal"}
