"""The answerability check: search the listing, map hits to entries, and answer a verdict.

The existing search scores the question against the catalog's scored folder alone, so the corpus
statistics are the coverage texts' and nothing the catalog says elsewhere moves a score. A hit is
mapped to the entry it names through the stamp (a vault) and the page's own first line (a topic),
never by decoding a path; every other hit names no entry and is dropped.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from knotica.core.catalog.render import SCORED_FOLDER
from knotica.core.catalog.stamp import Stamp
from knotica.search import MAX_PAGE_SIZE, RipgrepBackend, SearchResult

# The two page shapes ``render`` writes under the scored folder; a test renders a listing and
# ranks it so that a change to either spelling there fails here.
_VAULT_PAGE = "vault.md"
_TOPICS_FOLDER = "topics"
_HEADING = "# "


@dataclass(frozen=True, slots=True)
class Entry:
    """One scored entry: a vault's own (``topic`` is ``None``) or one of its topics, and its score."""

    vault: str
    topic: str | None
    score: float


@dataclass(frozen=True, slots=True)
class Ranked:
    """The entries at or above the floor in the search's order, and how many hits that was.

    ``hits`` counts every hit at or above the floor, the ones that name no entry included.
    """

    entries: tuple[Entry, ...]
    hits: int


def rank(
    catalog_root: Path, stamp: Stamp, question: str, floor: float, *, in_process: bool = False
) -> Ranked:
    """Score ``question`` against the catalog's listing, keeping what scores at or above ``floor``.

    ``in_process`` asks the search for its own walk instead of ripgrep, so that no word of the
    question is on a child process's command line; both engines rank a catalog alike.
    """
    backend = RipgrepBackend(catalog_root, in_process=in_process)
    hits = _hits_at_or_above(backend, question, floor)
    found = (_entry_of(catalog_root, stamp, hit) for hit in hits)
    return Ranked(tuple(entry for entry in found if entry is not None), len(hits))


def _hits_at_or_above(backend: RipgrepBackend, question: str, floor: float) -> list[SearchResult]:
    """Every hit scoring at or above ``floor``, paging only while the scores stay there."""
    hits: list[SearchResult] = []
    cursor = ""
    while True:
        page = backend.search(question, topic=SCORED_FOLDER, cursor=cursor, limit=MAX_PAGE_SIZE)
        hits.extend(result for result in page.results if result.score >= floor)
        # Results come in score order, so a page that ends below the floor ends the walk.
        if not page.has_more or page.results[-1].score < floor:
            return hits
        cursor = page.next_cursor


def _entry_of(catalog_root: Path, stamp: Stamp, hit: SearchResult) -> Entry | None:
    parts = PurePosixPath(hit.path).parts
    match parts:
        case (_, folder, name) if name == _VAULT_PAGE:
            vault = stamp.name_of(folder)
            return None if vault is None else Entry(vault, None, hit.score)
        case (_, folder, folder_name, _) if folder_name == _TOPICS_FOLDER:
            vault = stamp.name_of(folder)
            topic = _topic_named_by(catalog_root / hit.path)
            return None if vault is None or topic is None else Entry(vault, topic, hit.score)
        case _:
            return None


def _topic_named_by(page: Path) -> str | None:
    """The topic a page names in its first line, ``# <name>``, or ``None`` when it names none."""
    try:
        first_line = page.read_text(encoding="utf-8").split("\n", 1)[0]
    except (OSError, UnicodeDecodeError):
        return None
    name = first_line.removeprefix(_HEADING) if first_line.startswith(_HEADING) else ""
    return name or None
