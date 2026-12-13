"""A topic's stored sources shaped for generation, and the selection order computed by its rule.

The corpus holds documents of several shapes: a document with a spine (a key with no
section segment while other keys begin with it and a section segment), a document of one
record with no section segment, records under the 50-word floor (one with only a few words,
one whose words beyond the floor are lines that hold only links), and the template's own
stored source. The rule that orders the eligible records is the specification's,
recomputed here from the seed and the keys alone:

- each document's records rank by the SHA-256 of the seed, a newline and the citation key,
  in ascending hexadecimal order;
- the documents rank by the SHA-256 of the seed, a newline and the document's key;
- the order takes rounds: the first-ranked record of each document in document order,
  then the second-ranked of each document that has one, and so on.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from drivers.canary_sets import Record, commit_records, document_of
from drivers.entry_points import page_content
from support.vault import run_git

#: The template's own stored source, a document of one record; its marker is a word of its text.
TEMPLATE_RECORD = Record("wang2024awm", marker="Zhiruo", quote_text="Zora Zhiruo Wang")

SPINE = Record("ledgerbook", words=120)
LEDGER = [
    Record("ledgerbook-s01-opening"),
    Record("ledgerbook-s02-accounts"),
    Record("ledgerbook-s03-closing"),
]
GUIDE = [Record("fieldguide-s01-birds"), Record("fieldguide-s02-trees")]
MEMO = Record("officememo")
UNDER_THE_FLOOR = Record("fieldguide-s03-stub", words=20)
LINKS_PAD_THE_FLOOR = Record("fieldguide-s04-links", words=45, links_only_lines=12)

STORED = [SPINE, *LEDGER, *GUIDE, MEMO, UNDER_THE_FLOOR, LINKS_PAD_THE_FLOOR]
ELIGIBLE = [*LEDGER, *GUIDE, MEMO, TEMPLATE_RECORD]
EVERY_RECORD = [*STORED, TEMPLATE_RECORD]

#: A page whose text holds a word no record and no question holds.
PAGE_MARKER = "zqpagemarker"
MARKED_PAGE = "canary-corpus-page"

SEED = "0123456789abcdef0123456789abcdef"
OTHER_SEED = "fedcba9876543210fedcba9876543210"


@dataclass(frozen=True)
class Corpus:
    commit: str
    records: tuple[Record, ...]


def commit_corpus(vault: Path) -> Corpus:
    """Store the corpus's records and a page holding the page marker, in two commits."""
    _commit_marked_page(vault)
    commit = commit_records(vault, STORED, "store the corpus's records")
    return Corpus(commit, tuple(EVERY_RECORD))


def _commit_marked_page(vault: Path) -> None:
    from drivers.entry_points import TOPIC

    text = page_content(TOPIC, MARKED_PAGE).replace(
        "A page written by an acceptance scenario.",
        f"A page written by an acceptance scenario, holding {PAGE_MARKER}.",
    )
    (vault / TOPIC / f"{MARKED_PAGE}.md").write_text(text, encoding="utf-8")
    run_git(vault, "add", "-A", TOPIC)
    run_git(vault, "commit", "-q", "-m", "write a marked page")


def selection_order(seed: str, keys: Iterable[str]) -> list[str]:
    """The eligible records' keys in the order the specification's rule gives them."""
    documents: dict[str, list[str]] = {}
    for key in keys:
        documents.setdefault(document_of(key), []).append(key)
    ranked_documents = sorted(documents, key=lambda document: _rank(seed, document))
    ranked = {
        document: sorted(members, key=lambda key: _rank(seed, key))
        for document, members in documents.items()
    }
    order: list[str] = []
    for round_index in range(max(len(members) for members in ranked.values())):
        order += [
            ranked[document][round_index]
            for document in ranked_documents
            if round_index < len(ranked[document])
        ]
    return order


def _rank(seed: str, key: str) -> str:
    return hashlib.sha256(f"{seed}\n{key}".encode()).hexdigest()


def keys(records: Sequence[Record]) -> list[str]:
    return [record.key for record in records]
