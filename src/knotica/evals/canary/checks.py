"""What a candidate question is checked against without a model: pure, from values alone.

Five checks flag a candidate and none drops it; a person sees the flags and decides.
The one comparison that does drop a candidate before any review is :func:`equal_text`,
which asks whether its normalised text is already held by another set. Every check takes
the candidate's text and what it is compared with, and returns a verdict about them: no
store, no clock, no model, and nothing of the candidate's text in what comes back, so a
flag can be counted, shown and written down without carrying a question.

The normalisation behind the word checks is the one :func:`knotica.core.records.qa.question_digest`
hashes: compatibility-composed, case-folded, every character that is neither a letter nor
a digit a separator.
"""

import unicodedata
from collections.abc import Iterable
from fractions import Fraction
from typing import Final

from knotica.core.records.qa import question_digest
from knotica.evals.canary.seal import Digest, Flag

__all__ = [
    "ANSWER_MIN_WORDS",
    "COPIED_RUN_WORDS",
    "DOCUMENT_WORDS",
    "NEAR_DUPLICATE_THRESHOLD",
    "answer_in_question",
    "copied_wording",
    "equal_text",
    "flags_for",
    "near_duplicate",
    "normalised_words",
    "quote_not_found",
    "refers_to_document",
]

#: A question naming one of these words asks about a document, which a standalone question must not.
DOCUMENT_WORDS: Final = frozenset(
    {"document", "source", "passage", "text", "page", "section", "article"}
)

#: A reference answer shorter than this is too likely to occur in a question by chance.
ANSWER_MIN_WORDS: Final = 3

#: This many consecutive words of the question found in the record is wording copied from it.
COPIED_RUN_WORDS: Final = 8

#: Word sets at least this similar (Jaccard) make a near-duplicate; exact, so no rounding decides it.
NEAR_DUPLICATE_THRESHOLD: Final = Fraction(3, 5)


def flags_for(
    *,
    question: str,
    answer: str,
    support: str,
    record_text: str,
    compared_with: Iterable[str],
) -> frozenset[Flag]:
    """The flags a candidate earns; it is never dropped for one.

    ``compared_with`` is every other candidate's question and every golden and trainset
    question, in any order: the near-duplicate check is the only one that reads it.
    """
    earned = {
        Flag.QUOTE_NOT_FOUND: quote_not_found(support, record_text),
        Flag.REFERS_TO_DOCUMENT: refers_to_document(question),
        Flag.ANSWER_IN_QUESTION: answer_in_question(question, answer),
        Flag.COPIED_WORDING: copied_wording(question, record_text),
        Flag.NEAR_DUPLICATE: near_duplicate(question, compared_with),
    }
    return frozenset(flag for flag, is_earned in earned.items() if is_earned)


def equal_text(question: str, held: frozenset[Digest]) -> bool:
    """Whether the question's normalised text is one a set already holds, by digest."""
    return question_digest(question) in held


def quote_not_found(support: str, record_text: str) -> bool:
    """Whether the supporting quote is absent from the record once whitespace runs are collapsed."""
    return _collapsed(support) not in _collapsed(record_text)


def refers_to_document(question: str) -> bool:
    """Whether the question names the document it was drawn from, as a whole word."""
    return not DOCUMENT_WORDS.isdisjoint(normalised_words(question))


def answer_in_question(question: str, answer: str) -> bool:
    """Whether a reference answer of three words or more is a run of the question's own words."""
    answer_words = normalised_words(answer)
    if len(answer_words) < ANSWER_MIN_WORDS:
        return False
    return answer_words in _runs(normalised_words(question), len(answer_words))


def copied_wording(question: str, record_text: str) -> bool:
    """Whether eight or more consecutive words of the question are also consecutive in the record."""
    question_runs = _runs(normalised_words(question), COPIED_RUN_WORDS)
    return not question_runs.isdisjoint(_runs(normalised_words(record_text), COPIED_RUN_WORDS))


def near_duplicate(question: str, compared_with: Iterable[str]) -> bool:
    """Whether any other question's word set is at least 0.6 similar to this question's."""
    words = frozenset(normalised_words(question))
    return any(
        _similarity(words, frozenset(normalised_words(other))) >= NEAR_DUPLICATE_THRESHOLD
        for other in compared_with
    )


def normalised_words(text: str) -> tuple[str, ...]:
    """The text's words after normalisation, the same ones :func:`question_digest` hashes."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return tuple("".join(char if char.isalnum() else " " for char in folded).split())


def _collapsed(text: str) -> str:
    return " ".join(text.split())


def _runs(words: tuple[str, ...], length: int) -> set[tuple[str, ...]]:
    """Every run of ``length`` consecutive words; the whole of a shorter text is none."""
    return {words[start : start + length] for start in range(len(words) - length + 1)}


def _similarity(first: frozenset[str], second: frozenset[str]) -> Fraction:
    union = len(first | second)
    return Fraction(len(first & second), union) if union else Fraction(0)
