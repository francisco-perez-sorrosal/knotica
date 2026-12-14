"""The canary's names, its closed sets and its question line.

The canary is a second frozen set per topic, kept in ``<topic>/.knotica/canary/``
apart from the golden set's ``datasets`` folder. This module is the one place its
folder and file names are spelled and the one place its closed sets are declared;
it holds no behaviour that reads a vault. Standard library, the records package and
the vault layout only, so importing the package never loads the evaluation extra.

A question is one line of ``canary.jsonl`` whose ``id`` is a hash of its own text,
so a line edited by hand after the freeze stops saying what it said.
:func:`parse_canary_line` is the only way to build a :class:`CanaryQuestion` and
refuses a line whose id disagrees -- naming the line and none of its text.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import NewType

from knotica.core.records.qa import Digest
from knotica.core.vault_layout import CANARY_DIR

__all__ = [
    "CANARY_ID_PREFIX",
    "CanaryLineError",
    "CanaryQuestion",
    "CandidateId",
    "CitationKey",
    "CommitSha",
    "Digest",
    "DocumentKey",
    "DropReason",
    "Flag",
    "Seed",
    "StoppedBy",
    "UnloadableReason",
    "Verdict",
    "canary_body",
    "canary_folder",
    "canary_id",
    "canary_manifest_path",
    "canary_set_path",
    "canary_state_path",
    "parse_canary_line",
    "render_canary_line",
    "sheet_path",
    "staging_path",
]

# --- Names ------------------------------------------------------------------------

#: A topic's machine folder; every topic holds its own.
_MACHINE_DIR = ".knotica"
CANARY_FILENAME = "canary.jsonl"
MANIFEST_FILENAME = "MANIFEST.json"
STATE_FILENAME = "state.json"
#: The two local files a generation writes and a freeze removes; git ignores both.
STAGING_FILENAME = "canary.staging.jsonl"
SHEET_FILENAME = "canary.review.md"


def canary_folder(topic: str) -> str:
    """Vault-relative path of ``topic``'s canary folder."""
    return f"{topic}/{_MACHINE_DIR}/{CANARY_DIR}"


def canary_set_path(topic: str) -> str:
    """Vault-relative path of the frozen questions."""
    return f"{canary_folder(topic)}/{CANARY_FILENAME}"


def canary_manifest_path(topic: str) -> str:
    """Vault-relative path of the frozen set's manifest."""
    return f"{canary_folder(topic)}/{MANIFEST_FILENAME}"


def canary_state_path(topic: str) -> str:
    """Vault-relative path of the canary's band and baseline."""
    return f"{canary_folder(topic)}/{STATE_FILENAME}"


def staging_path(topic: str) -> str:
    """Vault-relative path of the candidates a generation wrote and no one has frozen."""
    return f"{canary_folder(topic)}/{STAGING_FILENAME}"


def sheet_path(topic: str) -> str:
    """Vault-relative path of the sheet a person reads the candidates from."""
    return f"{canary_folder(topic)}/{SHEET_FILENAME}"


# --- Closed sets ------------------------------------------------------------------
# Declared once, in the order the documentation lists them; a value outside a set is
# a parse failure at the edge that read it, never a string carried inward.


class UnloadableReason(StrEnum):
    """Why a canary that is present cannot be used, in the order the check applies them."""

    MANIFEST = "manifest"
    SEAL = "seal"
    EQUAL_TEXT = "equal-text"


class Verdict(StrEnum):
    """A candidate's end: kept for the person, or dropped for a reason."""

    ACCEPT = "accept"
    DROP = "drop"


class DropReason(StrEnum):
    """Why a candidate was dropped: the reviewer's six, then the act's own three."""

    NOT_GROUNDED = "not-grounded"
    NOT_STANDALONE = "not-standalone"
    ANSWER_IN_QUESTION = "answer-in-question"
    LIVING_COUNT = "living-count"
    TRIVIAL = "trivial"
    OVERLAP = "overlap"
    UNPARSEABLE = "unparseable"
    EQUAL_TEXT = "equal-text"
    PERSON = "person"


class Flag(StrEnum):
    """What a deterministic check says about a candidate it never drops."""

    QUOTE_NOT_FOUND = "quote-not-found"
    REFERS_TO_DOCUMENT = "refers-to-document"
    ANSWER_IN_QUESTION = "answer-in-question"
    COPIED_WORDING = "copied-wording"
    NEAR_DUPLICATE = "near-duplicate"


class StoppedBy(StrEnum):
    """What ended a generation."""

    TARGET = "target"
    CONFIRMED_AMOUNT = "confirmed-amount"
    RECORDS_EXHAUSTED = "records-exhausted"


# --- Newtypes ---------------------------------------------------------------------

#: A 32-hex-digit seed: drawn from the system's source of randomness, or passed.
Seed = NewType("Seed", str)
#: A full 40-hex-digit commit id, built only from what git resolved.
CommitSha = NewType("CommitSha", str)
#: The stored source record a question was written from.
CitationKey = NewType("CitationKey", str)
#: The stored document a record belongs to: its key up to its first section segment.
DocumentKey = NewType("DocumentKey", str)
#: The id a candidate's text would get as a canary question.
CandidateId = NewType("CandidateId", str)


# --- The question line ------------------------------------------------------------

CANARY_ID_PREFIX = "canary-"
_ID_HEX_DIGITS = 16
_FIELDS = ("id", "question", "reference_answer", "citation_key", "support")


class CanaryLineError(ValueError):
    """A line of ``canary.jsonl`` is not a question it vouches for.

    Carries the line's 1-based number and the unloadable reason; its message names
    the line and never the text on it.
    """

    reason = UnloadableReason.SEAL

    def __init__(self, line_number: int) -> None:
        super().__init__(f"canary.jsonl line {line_number} is not a question matching its id")
        self.line_number = line_number


@dataclass(frozen=True, kw_only=True)
class CanaryQuestion:
    """One frozen question. ``id`` is a hash of ``question`` and ``reference_answer``.

    Built only by :func:`parse_canary_line`, which enforces that invariant.
    """

    id: CandidateId
    question: str
    reference_answer: str
    citation_key: CitationKey
    support: str


def canary_id(question: str, reference_answer: str) -> CandidateId:
    """``canary-`` and the first 16 hex digits of SHA-256 of the question, a NUL, the answer."""
    digest = hashlib.sha256(f"{question}\0{reference_answer}".encode()).hexdigest()
    return CandidateId(f"{CANARY_ID_PREFIX}{digest[:_ID_HEX_DIGITS]}")


def parse_canary_line(line: str, number: int) -> CanaryQuestion:
    """The question on line ``number``, or :class:`CanaryLineError` if it is not one.

    Any shape defect and an id that is not the text's own are the same refusal: the
    line is not what was frozen.
    """
    fields = _line_fields(line, number)
    question = CanaryQuestion(
        id=CandidateId(fields["id"]),
        question=fields["question"],
        reference_answer=fields["reference_answer"],
        citation_key=CitationKey(fields["citation_key"]),
        support=fields["support"],
    )
    if question.id != canary_id(question.question, question.reference_answer):
        raise CanaryLineError(number)
    return question


def render_canary_line(question: CanaryQuestion) -> str:
    """The question as one JSON line, fields in the documented order, no newline."""
    return json.dumps(
        {
            "id": question.id,
            "question": question.question,
            "reference_answer": question.reference_answer,
            "citation_key": question.citation_key,
            "support": question.support,
        },
        ensure_ascii=False,
    )


def canary_body(questions: Iterable[CanaryQuestion]) -> str:
    """The exact text of ``canary.jsonl`` for these questions, before the writer's scrub."""
    return "".join(f"{render_canary_line(question)}\n" for question in questions)


def _line_fields(line: str, number: int) -> dict[str, str]:
    """The five fields of a line as non-empty strings; unknown fields are dropped."""
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        raise CanaryLineError(number) from None
    if not isinstance(data, dict):
        raise CanaryLineError(number)
    fields: dict[str, str] = {}
    for name in _FIELDS:
        value = data.get(name)
        if not isinstance(value, str) or not value:
            raise CanaryLineError(number)
        fields[name] = value
    return fields
