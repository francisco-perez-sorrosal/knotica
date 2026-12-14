"""``question_digest`` -- the one normalisation every disjointness check calls.

Two questions are the same question when they differ only in case, punctuation,
spacing or a compatibility variant of a character; their digest is the SHA-256 of
the normalised text, so a set can name a question it holds without holding its text.
"""

import hashlib
import unicodedata

import pytest

from knotica.core.records.qa import normalised_words, question_digest

#: Computed outside the code under test (``printf ... | shasum -a 256``), so a change
#: of the normalisation fails by value.
CAPITAL_DIGEST = "d832be57fc35827ecaff1fc34aefd0764e29ed3fa7ca0ab57471e904bddb9135"
CAPITAL = "what is the capital of france"


def test_digest_of_a_normalised_sentence_is_its_published_sha256() -> None:
    assert question_digest(CAPITAL) == CAPITAL_DIGEST


def test_digest_is_sha256_hex_of_the_normalised_utf8_text() -> None:
    assert question_digest("Café?") == hashlib.sha256("café".encode()).hexdigest()


@pytest.mark.parametrize(
    "variant",
    [
        "What is the capital of France?",
        "WHAT IS THE CAPITAL OF FRANCE",
        "what, is the capital -- of France?!",
        "  what   is\tthe\ncapital of   france  ",
        "“What is the capital of France?”",
    ],
)
def test_case_punctuation_and_spacing_do_not_change_the_digest(variant: str) -> None:
    assert question_digest(variant) == CAPITAL_DIGEST


def test_a_different_word_changes_the_digest() -> None:
    assert question_digest("what is the capital of spain") != CAPITAL_DIGEST


def test_digits_are_kept() -> None:
    assert question_digest("Is 2 > 1?") != question_digest("Is 3 > 1?")
    assert question_digest("Is 2 > 1?") == question_digest("is 2 1")


def test_case_folding_sends_sharp_s_to_double_s() -> None:
    assert question_digest("Straße") == question_digest("STRASSE")


def test_full_width_and_ligature_variants_fold_to_their_plain_letters() -> None:
    assert question_digest("ＦＲＡＮＣＥ") == question_digest("france")
    assert question_digest("ﬁnal") == question_digest("final")
    assert question_digest("x²") == question_digest("x2")


def test_composed_and_decomposed_accents_are_the_same() -> None:
    assert question_digest("café") == question_digest("café")


def test_an_empty_text_and_an_all_punctuation_text_share_the_digest_of_nothing() -> None:
    nothing = hashlib.sha256(b"").hexdigest()
    assert question_digest("") == nothing
    assert question_digest("?!  --  ...") == nothing


def test_the_digest_is_64_lowercase_hex_digits() -> None:
    digest = question_digest("anything at all")
    assert len(digest) == 64
    assert set(digest) <= set("0123456789abcdef")


# ---------------------------------------------------------------------------
# A mark is part of a word only after a letter, a digit or another such mark
# ---------------------------------------------------------------------------

#: Computed by running the function as it stood before a combining mark was kept
#: (``git show e61f11d:src/knotica/core/records/qa.py``): a text whose only marks are
#: ones that follow a separator must give the digest it gave then.
APOSTROPHE_DIGEST = "cb74b36855e629fdd9f52cdd3bde82f671d0304629296171f8a1dd1b2c266ceb"
DONT_DIGEST = "8f7ea0d7cf4498c682983a6c86c5743651c4d56a281f0c255068261510e84099"
SLOW_DIGEST = "5e0cf7bd1dfa3831788b0cf6dedcdd228fba6f34dc238d371e746567e80bc7b6"
NOTHING_DIGEST = hashlib.sha256(b"").hexdigest()
CAFE_DIGEST = "7c413039fbb2248e2b18b98e7a8d4d85bdcac7cd79b9477a0923f97e3a1f2b50"


@pytest.mark.parametrize(
    ("text", "digest"),
    [
        ("What's the ferry limit", APOSTROPHE_DIGEST),
        ("What\u00b4s the ferry limit", APOSTROPHE_DIGEST),
        ("What s the ferry limit", APOSTROPHE_DIGEST),
        ("Don't", DONT_DIGEST),
        ("Don\u00b4t", DONT_DIGEST),
        ("slow?", SLOW_DIGEST),
        ("slow\u00a8", SLOW_DIGEST),
        ("slow\u00af", SLOW_DIGEST),
        ("\u00a8 \u00af", NOTHING_DIGEST),
        ("Caf\u00e9 \u00b4 au lait", CAFE_DIGEST),
    ],
    ids=[
        "apostrophe",
        "acute-accent",
        "space",
        "dont-apostrophe",
        "dont-acute-accent",
        "question-mark",
        "diaeresis-alone",
        "macron-alone",
        "two-accents-alone",
        "accent-beside-an-accented-letter",
    ],
)
def test_a_spacing_accent_after_a_separator_gives_the_digest_it_gave_before_marks_were_kept(
    text: str, digest: str
) -> None:
    assert question_digest(text) == digest


def test_a_mark_after_a_letter_stays_in_its_word_and_a_dotted_capital_i_keeps_its_dot() -> None:
    # NFKC turns U+0130 into I and U+0307; folded, the dot is a mark after a letter.
    assert normalised_words("\u0130stanbul ferry") == ("i\u0307stanbul", "ferry")
    # computed with the reference rule below, not with the code under test
    assert (
        question_digest("\u0130stanbul ferry")
        == "b9059eb5107bc223cfb9340809958b2b4413df1da93439735170a6f52feca5e3"
    )


def test_a_mark_after_another_mark_stays_and_a_mark_after_a_digit_stays() -> None:
    # NFKC reorders and composes the first pair into U+1EA1 and U+0301, two characters of one word.
    assert normalised_words("a\u0301\u0323 b2\u0301") == ("\u1ea1\u0301", "b2\u0301")


def test_a_mark_at_the_start_or_after_a_space_is_a_separator() -> None:
    assert normalised_words("\u0301ab \u0301cd") == ("ab", "cd")


def _reference_normalised(text: str) -> str:
    """The acceptance driver's rule (``tests/acceptance/drivers/canary_sets.py::normalised``),
    copied: a test outside ``tests/acceptance`` cannot import the driver, and the product's
    one normalisation must give the words that rule gives for every text."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    spaced: list[str] = []
    in_word = False
    for ch in folded:
        in_word = ch.isalnum() or (in_word and unicodedata.category(ch).startswith("M"))
        spaced.append(ch if in_word else " ")
    return " ".join("".join(spaced).split())


#: Blocks rich in marks, spacing accents, compatibility forms and presentation forms.
_BLOCKS = (
    (0x0000, 0x0250),  # Latin, with the spacing accents U+00A8, U+00AF, U+00B4, U+00B8
    (0x02B0, 0x0370),  # modifier letters, spacing accents U+02D8 to U+02DD, combining marks
    (0x0380, 0x03E0),  # Greek, tonos U+0384 and U+0385
    (0x0900, 0x0980),  # Devanagari
    (0x0E00, 0x0E60),  # Thai
    (0xFB1D, 0xFB60),  # Hebrew and Arabic presentation forms
    (0xFF60, 0xFFA0),  # halfwidth forms, with U+FF9E and U+FF9F
)
_CODE_POINTS = [
    chr(code) for start, end in _BLOCKS for code in range(start, end) if not 0xD800 <= code < 0xE000
]
_FRAMES = ("ab{}cd", "ab {}cd", "{}ab", "ab{}{}cd", "{} {}", "k\u00e9{}")


def test_there_are_a_few_hundred_code_points_to_compare() -> None:
    assert 500 <= len(_CODE_POINTS) <= 1500


@pytest.mark.parametrize("frame", _FRAMES)
def test_the_words_and_the_digest_are_the_reference_rules_for_every_code_point(
    frame: str,
) -> None:
    mismatches = []
    for char in _CODE_POINTS:
        text = frame.format(char, char)
        reference = _reference_normalised(text)
        if " ".join(normalised_words(text)) != reference:
            mismatches.append(f"U+{ord(char):04X}")
        elif question_digest(text) != hashlib.sha256(reference.encode("utf-8")).hexdigest():
            mismatches.append(f"U+{ord(char):04X} digest")
    assert mismatches == []
