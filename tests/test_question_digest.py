"""``question_digest`` -- the one normalisation every disjointness check calls.

Two questions are the same question when they differ only in case, punctuation,
spacing or a compatibility variant of a character; their digest is the SHA-256 of
the normalised text, so a set can name a question it holds without holding its text.
"""

import hashlib

import pytest

from knotica.core.records.qa import question_digest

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
