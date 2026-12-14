"""The order generation asks about the stored source records: pure, from values alone.

Values in, an order out: no store, no clock, no random source but :func:`draw_seed`.
The order depends on the seed and on which citation keys are eligible, and on nothing
else, so it is the same on every machine and every interpreter, and whatever order the
records are listed in. It is SHA-256 over text and string ordering of hexadecimal
digests; nothing in it leans on a hash seed, a set's iteration order or a locale.

The shape of the rule:

- a record's document is its citation key up to its first section segment
  (``-sNN-``), or the whole key when it has none;
- a spine is a record whose key has no section segment while other records' keys
  begin with it and a section segment; it is never selected, nor is a record under
  the prose floor, a record of an excluded document, or one the canary in force asks about;
- each document's records rank by the SHA-256 of the seed, a newline and the key;
  documents rank the same way by their own key;
- the order takes rounds: the first-ranked record of each document in document order,
  then the second-ranked of each document that has one, and so on, so every document
  is asked about before any is asked about twice.
"""

import hashlib
import re
import secrets
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from itertools import zip_longest
from typing import Final

from knotica.evals.canary.seal import CitationKey, CommitSha, DocumentKey, Seed

__all__ = [
    "PROSE_FLOOR_WORDS",
    "InForceExclusion",
    "Selection",
    "SourceRecord",
    "draw_seed",
    "document_key_of",
    "select_order",
    "source_record",
]

#: A record with fewer prose words than this is not asked about.
PROSE_FLOOR_WORDS: Final = 50

_SEED_BYTES = 16  # 128 bits, written as 32 hexadecimal digits
_SECTION_SEGMENT = re.compile(r"-s[0-9]{2}-")  # ASCII digits only: ``\d`` takes every script's
_FRONTMATTER_FENCE = "---"
_HEADING = re.compile(r"#{1,6}(\s|$)")
# What a link is, for the one question "does this line hold only links": a wiki link, a
# Markdown link, an angle-bracketed address, or a bare address.
_LINK = re.compile(r"\[\[[^\]]*\]\]|\[[^\]]*\]\([^)]*\)|<https?://[^>]*>|https?://\S+")
_WORD_CHARACTER = re.compile(r"\w")


@dataclass(frozen=True, kw_only=True)
class SourceRecord:
    """A stored source record as selection sees it: who it is, which document, how much prose.

    The document is enforced at construction, so it is always the one the key gives.
    """

    citation_key: CitationKey
    document_key: DocumentKey
    prose_words: int

    def __post_init__(self) -> None:
        if self.document_key != document_key_of(self.citation_key):
            raise ValueError(
                "a record's document is its citation key up to its first section segment"
            )


@dataclass(frozen=True, kw_only=True)
class InForceExclusion:
    """The canary in force whose questions' records were left out: its seal and how many."""

    sha256: str
    records: int


@dataclass(frozen=True, kw_only=True)
class Selection:
    """What a generation drew from and in what order it asks about it."""

    corpus_ref: CommitSha
    seed: Seed
    seed_drawn: bool
    order: tuple[CitationKey, ...]
    excluded_documents: tuple[DocumentKey, ...]
    excluded_in_force: InForceExclusion | None


def draw_seed() -> Seed:
    """128 bits from the operating system's random source, as 32 hexadecimal digits."""
    return Seed(secrets.token_hex(_SEED_BYTES))


def document_key_of(citation_key: str) -> DocumentKey:
    """The key up to its first section segment, or the whole key when it has none."""
    match = _SECTION_SEGMENT.search(citation_key)
    return DocumentKey(citation_key if match is None else citation_key[: match.start()])


def source_record(citation_key: str, text: str) -> SourceRecord:
    """A record built from its file's text; its words are the prose outside frontmatter,
    headings and lines that hold only links."""
    return SourceRecord(
        citation_key=CitationKey(citation_key),
        document_key=document_key_of(citation_key),
        prose_words=_prose_words(text),
    )


def select_order(
    records: Iterable[SourceRecord],
    seed: Seed | str,
    *,
    excluded_documents: Collection[str] = (),
    in_force_keys: Collection[str] = (),
) -> tuple[CitationKey, ...]:
    """Every eligible record's key, in the order generation asks the model about them.

    ``records`` is every stored record at the commit, spines and short ones included:
    whether a key is a spine depends on the keys that follow it. The two exclusions are
    collections of keys, never a bare string, which would read as a collection of characters.
    """
    _refuse_a_bare_string(excluded_documents=excluded_documents, in_force_keys=in_force_keys)
    stored = tuple(records)
    _refuse_repeated_keys(stored)
    spines = _spines(stored)
    kept = [
        record
        for record in stored
        if record.citation_key not in spines
        and record.prose_words >= PROSE_FLOOR_WORDS
        and record.document_key not in excluded_documents
        and record.citation_key not in in_force_keys
    ]
    return _in_rounds(kept, seed)


def _in_rounds(records: Iterable[SourceRecord], seed: str) -> tuple[CitationKey, ...]:
    by_document: dict[DocumentKey, list[CitationKey]] = {}
    for record in records:
        by_document.setdefault(record.document_key, []).append(record.citation_key)
    documents = sorted(by_document, key=lambda document: _rank(seed, document))
    ranked = [
        sorted(by_document[document], key=lambda key: _rank(seed, key)) for document in documents
    ]
    rounds = zip_longest(*ranked)
    return tuple(key for one_round in rounds for key in one_round if key is not None)


def _rank(seed: str, key: str) -> tuple[str, str]:
    """The SHA-256 of the seed, a newline and the key, in hexadecimal; the key breaks a tie.

    Encoded as UTF-8 with ``surrogatepass``: identical to plain UTF-8 for every text that has
    one, and a lone surrogate (which a file name or a hand-written seed can hold) takes the
    bytes it would take in a wider encoding instead of raising, so the order is the same everywhere.
    """
    return hashlib.sha256(f"{seed}\n{key}".encode("utf-8", "surrogatepass")).hexdigest(), key


def _spines(records: Iterable[SourceRecord]) -> frozenset[CitationKey]:
    """Keys with no section segment that another record's key extends with one."""
    keys = [record.citation_key for record in records]
    sections = frozenset(
        key[: match.start()] for key in keys if (match := _SECTION_SEGMENT.search(key)) is not None
    )
    return frozenset(
        key for key in keys if _SECTION_SEGMENT.search(key) is None and key in sections
    )


def _refuse_a_bare_string(**exclusions: Collection[str]) -> None:
    for parameter, keys in exclusions.items():
        if isinstance(keys, str):
            raise TypeError(f"{parameter} is a collection of keys, not one string")


def _refuse_repeated_keys(records: Iterable[SourceRecord]) -> None:
    seen: set[CitationKey] = set()
    for record in records:
        if record.citation_key in seen:
            raise ValueError("a citation key was given twice")
        seen.add(record.citation_key)


def _prose_words(text: str) -> int:
    return sum(len(line.split()) for line in _prose_lines(text))


def _prose_lines(text: str) -> Iterable[str]:
    for line in _after_frontmatter(text.splitlines()):
        if _HEADING.match(line) or _holds_only_links(line):
            continue
        yield line


def _after_frontmatter(lines: list[str]) -> list[str]:
    """The lines after a leading fenced block; an unclosed fence is not frontmatter."""
    if not lines or lines[0] != _FRONTMATTER_FENCE:
        return lines
    for index in range(1, len(lines)):
        if lines[index] == _FRONTMATTER_FENCE:
            return lines[index + 1 :]
    return lines


def _holds_only_links(line: str) -> bool:
    """A line with at least one link and no word outside them (bullets and commas aside)."""
    without_links, found = _LINK.subn("", line)
    return found > 0 and _WORD_CHARACTER.search(without_links) is None
