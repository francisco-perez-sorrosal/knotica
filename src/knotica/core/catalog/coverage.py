"""The answerability check: search the listing, map hits to entries, and answer a verdict.

The existing search scores the question against the catalog's scored folder alone, so the corpus
statistics are the coverage texts' and nothing the catalog says elsewhere moves a score. A hit is
mapped to the entry it names through the stamp (a vault) and the page's own first line (a topic),
never by decoding a path; every other hit names no entry and is dropped.

An entry's level comes from its score and the thresholds, with one guarantee the score cannot
give: an entry whose coverage text alone holds ten distinct words of the question covers it,
whatever the cover threshold. That is a count over the pages of the hits, because the search
reads back no per-word data.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from knotica.core.catalog.render import SCORED_FOLDER
from knotica.core.catalog.stamp import HoleEntry, Stamp
from knotica.core.catalog.thresholds import Level, Thresholds
from knotica.search import MAX_PAGE_SIZE, RipgrepBackend, SearchResult

# The two page shapes ``render`` writes under the scored folder; a test renders a listing and
# ranks it so that a change to either spelling there fails here.
_VAULT_PAGE = "vault.md"
_TOPICS_FOLDER = "topics"
_HEADING = "# "

# An entry covers a question when this many distinct words of it occur in its coverage text and
# in no other entry's, whatever its score.
_FLOOR_WORDS = 10
_LISTED_AT_MOST = 20
# The floor's count needs every entry holding a word of the question, whatever it scores.
_EVERY_SCORE = 0.0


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


@dataclass(frozen=True, slots=True)
class Found:
    """What decides an entry's level: its score, its words no other entry holds, its vault's state.

    ``unreadable`` is the reason the build could not read the entry's vault, or ``None``.
    """

    entry: Entry
    unique_words: int
    configured: bool
    unreadable: str | None


@dataclass(frozen=True, slots=True)
class Leveled:
    """An entry as the check lists it."""

    vault: str
    topic: str | None
    level: Level
    score: float
    configured: bool
    unreadable: str | None


@dataclass(frozen=True, slots=True)
class Levels:
    """Every entry with a level, in the check's order; the first twenty are listed."""

    entries: tuple[Leveled, ...]

    @property
    def listed(self) -> tuple[Leveled, ...]:
        return self.entries[:_LISTED_AT_MOST]

    @property
    def further(self) -> int:
        """How many entries with a level are not listed."""
        return len(self.entries) - len(self.listed)


def assess(
    catalog_root: Path,
    stamp: Stamp,
    question: str,
    thresholds: Thresholds,
    configured: frozenset[str],
    *,
    in_process: bool = False,
) -> Levels:
    """The level of every entry for ``question``; ``configured`` names the vaults still configured."""
    pages, _ = _pages_at_or_above(catalog_root, stamp, question, _EVERY_SCORE, in_process)
    counts = unique_word_counts(question, tuple(text for _, text in pages))
    found = tuple(
        Found(entry, count, entry.vault in configured, _hole_reason(stamp, entry.vault))
        for (entry, _), count in zip(pages, counts, strict=True)
    )
    return levels(found, thresholds)


def levels(found: tuple[Found, ...], thresholds: Thresholds) -> Levels:
    """The entries that reach a level, ordered: score highest first, then vault, then topic."""
    leveled = (_leveled(each, thresholds) for each in found)
    return Levels(tuple(sorted((each for each in leveled if each is not None), key=_order)))


def unique_word_counts(question: str, texts: tuple[str, ...]) -> tuple[int, ...]:
    """For each text, the distinct words of ``question`` it holds and no other text holds.

    Words are split and matched as the search matches them: on white space, case-insensitively,
    anywhere in the text, so a word inside another text's longer word is shared with it.
    """
    lowered = tuple(text.lower() for text in texts)
    holders = [
        tuple(index for index, text in enumerate(lowered) if word in text)
        for word in {word.lower() for word in question.split()}
    ]
    return tuple(holders.count((index,)) for index in range(len(texts)))


def rank(
    catalog_root: Path, stamp: Stamp, question: str, floor: float, *, in_process: bool = False
) -> Ranked:
    """Score ``question`` against the catalog's listing, keeping what scores at or above ``floor``.

    ``in_process`` asks the search for its own walk instead of ripgrep, so that no word of the
    question is on a child process's command line; both engines rank a catalog alike.
    """
    pages, hits = _pages_at_or_above(catalog_root, stamp, question, floor, in_process)
    return Ranked(tuple(entry for entry, _ in pages), hits)


def _leveled(found: Found, thresholds: Thresholds) -> Leveled | None:
    level = _level_of(found, thresholds)
    if level is None:
        return None
    entry = found.entry
    return Leveled(entry.vault, entry.topic, level, entry.score, found.configured, found.unreadable)


def _level_of(found: Found, thresholds: Thresholds) -> Level | None:
    level = thresholds.level_of(found.entry.score)
    if found.unreadable is not None:
        # Such a vault's only coverage text is its name, which never speaks for what it holds.
        return None if level is None else Level.CLOSE
    if found.unique_words >= _FLOOR_WORDS:
        return Level.COVERS
    return level


def _order(entry: Leveled) -> tuple[float, str, bool, str]:
    return (-entry.score, entry.vault, entry.topic is not None, entry.topic or "")


def _hole_reason(stamp: Stamp, vault: str) -> str | None:
    listed = stamp.entry(vault)
    return listed.reason if isinstance(listed, HoleEntry) else None


def _pages_at_or_above(
    catalog_root: Path, stamp: Stamp, question: str, floor: float, in_process: bool
) -> tuple[tuple[tuple[Entry, str], ...], int]:
    """Each entry scoring at or above ``floor`` with its page's text, and the number of hits."""
    backend = RipgrepBackend(catalog_root, in_process=in_process)
    hits = _hits_at_or_above(backend, question, floor)
    pages = (_page_of(catalog_root, stamp, hit) for hit in hits)
    return tuple(page for page in pages if page is not None), len(hits)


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


def _page_of(catalog_root: Path, stamp: Stamp, hit: SearchResult) -> tuple[Entry, str] | None:
    """The entry a hit names and its page's text, or ``None`` when it names none."""
    text = _text_of(catalog_root / hit.path)
    match PurePosixPath(hit.path).parts:
        case (_, folder, name) if name == _VAULT_PAGE:
            vault = stamp.name_of(folder)
            return None if vault is None else (Entry(vault, None, hit.score), text or "")
        case (_, folder, folder_name, _) if folder_name == _TOPICS_FOLDER:
            vault = stamp.name_of(folder)
            topic = _topic_named_by(text)
            if vault is None or topic is None:
                return None
            return Entry(vault, topic, hit.score), text or ""
        case _:
            return None


def _text_of(page: Path) -> str | None:
    try:
        return page.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _topic_named_by(text: str | None) -> str | None:
    """The topic a page names in its first line, ``# <name>``, or ``None`` when it names none."""
    first_line = (text or "").split("\n", 1)[0]
    name = first_line.removeprefix(_HEADING) if first_line.startswith(_HEADING) else ""
    return name or None
