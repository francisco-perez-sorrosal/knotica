"""``qa.jsonl`` -- the curated-example record.

One line per curated example: the query, the pages the answer drew on, the
answer, its citations, and the human verdict. Written by ``curate_example`` and
read by the eval harness and the trainset builder.
"""

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from typing import NewType

from knotica.core.records.fields import (
    RecordParseError,
    _load_json_object,
    _optional_str,
    _required_int,
    _required_str,
    _required_str_tuple,
    _validate_enum,
    _validate_schema_version,
)

__all__ = [
    "QA_SCHEMA_VERSION",
    "QA_SOURCES",
    "QA_VERDICTS",
    "Digest",
    "QARecord",
    "normalised_words",
    "parse_qa_jsonl",
    "question_digest",
]

#: Current schema_version of the curated-example record.
QA_SCHEMA_VERSION = 1

QA_VERDICTS: frozenset[str] = frozenset({"good", "bad", "corrected"})
#: ``seed_train`` has no producer anymore (the demo seeder was removed); it stays
#: accepted so vaults that ran it keep parsing — frozen record shapes, dec-006.
QA_SOURCES: frozenset[str] = frozenset({"curate_example", "distillation", "seed_train"})


@dataclass(frozen=True, kw_only=True)
class QARecord:
    """One curated-example record, a single ``qa.jsonl`` line.

    ``pages_used`` and ``citations`` are tuples (immutable data); the JSON
    representation uses arrays. ``corrected_answer`` is ``None`` unless the
    verdict warranted a correction.
    """

    id: str
    schema_version: int = QA_SCHEMA_VERSION
    topic: str
    created: str
    query: str
    pages_used: tuple[str, ...]
    answer: str
    citations: tuple[str, ...]
    verdict: str
    corrected_answer: str | None
    source: str
    model: str

    def __post_init__(self) -> None:
        _validate_schema_version(self.schema_version)
        _validate_enum("verdict", self.verdict, QA_VERDICTS)
        _validate_enum("source", self.source, QA_SOURCES)

    def to_json_line(self) -> str:
        """Serialize to one JSON line (no trailing newline), fields in schema order."""
        payload = {
            "id": self.id,
            "schema_version": self.schema_version,
            "topic": self.topic,
            "created": self.created,
            "query": self.query,
            "pages_used": list(self.pages_used),
            "answer": self.answer,
            "citations": list(self.citations),
            "verdict": self.verdict,
            "corrected_answer": self.corrected_answer,
            "source": self.source,
            "model": self.model,
        }
        return json.dumps(payload, ensure_ascii=False)

    @classmethod
    def from_json_line(cls, line: str) -> "QARecord":
        """Parse one ``qa.jsonl`` line; unknown extra fields are tolerated."""
        data = _load_json_object(line, record="qa.jsonl")
        return cls(
            id=_required_str(data, "id", record="qa.jsonl"),
            schema_version=_required_int(data, "schema_version", record="qa.jsonl"),
            topic=_required_str(data, "topic", record="qa.jsonl"),
            created=_required_str(data, "created", record="qa.jsonl"),
            query=_required_str(data, "query", record="qa.jsonl"),
            pages_used=_required_str_tuple(data, "pages_used", record="qa.jsonl"),
            answer=_required_str(data, "answer", record="qa.jsonl"),
            citations=_required_str_tuple(data, "citations", record="qa.jsonl"),
            verdict=_required_str(data, "verdict", record="qa.jsonl"),
            corrected_answer=_optional_str(data, "corrected_answer", record="qa.jsonl"),
            source=_required_str(data, "source", record="qa.jsonl"),
            model=_required_str(data, "model", record="qa.jsonl"),
        )


def parse_qa_jsonl(text: str) -> list[QARecord]:
    """Parse a full ``qa.jsonl`` body; blank lines are skipped.

    Errors carry the 1-based line number of the offending record.
    """
    records: list[QARecord] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(QARecord.from_json_line(line))
        except (RecordParseError, ValueError) as error:
            raise RecordParseError(f"qa.jsonl line {line_number}: {error}") from error
    return records


#: The SHA-256 (64 hex digits) of a question's normalised text: how a set names a
#: question it holds without holding the question. Built only by
#: :func:`question_digest`, or read back from a manifest that was.
Digest = NewType("Digest", str)

#: The first letter of the Unicode general categories of combining marks (Mn, Mc, Me).
_MARK_CATEGORY = "M"


def normalised_words(text: str) -> tuple[str, ...]:
    """The words of ``text`` after normalisation: the one definition both the digest and the checks use.

    Compatibility-composed (NFKC) and case-folded; a character that is neither a letter,
    a digit nor a mark that combines with one (a vowel sign or an accent NFKC leaves on its
    own) becomes a separator. Keeping the marks keeps two words of a script that writes its
    vowels as marks from collapsing into one.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    return tuple("".join(char if _is_word_character(char) else " " for char in folded).split())


def question_digest(text: str) -> Digest:
    """The digest of ``text`` after normalisation: the one definition of "the same question".

    The SHA-256 of the UTF-8 bytes of :func:`normalised_words` joined by single spaces.
    Two questions that differ only in case, punctuation, spacing or a width or ligature
    variant share a digest. Every disjointness check calls this function and no other.
    """
    return Digest(hashlib.sha256(" ".join(normalised_words(text)).encode("utf-8")).hexdigest())


def _is_word_character(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char).startswith(_MARK_CATEGORY)
