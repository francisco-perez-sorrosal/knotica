"""The answerability check: search the listing, map hits to entries, and answer a verdict.

The existing search scores the question's content words, those the headless query's own query
builder keeps, against the catalog's scored folder alone, so the corpus statistics are the coverage
texts' and nothing the catalog says elsewhere moves a score. A hit is mapped to the entry it names
through the stamp (a vault) and the page's own first line (a topic), never by decoding a path;
every other hit names no entry and is dropped.

An entry covers the question when the content words its coverage text holds weigh at least the
cover share of them all, each word weighing what the search gives it over the listing; one that does
not is close by its score. One guarantee stands beside the share: an entry whose coverage text alone
holds ten distinct content words covers the question, whatever the cover share. Both are read from
the pages of the hits, because the search reads back no per-word data.

``check`` is the one entry: it refuses a question that breaks its rule and a machine with no
knowledge vault, answers that there is no catalog rather than "nothing covers", and otherwise
answers from the catalog as it stands with how current it is. It writes nothing and asks no model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from knotica.core.catalog import state
from knotica.core.catalog.offer import CatalogOffer, propose_offer
from knotica.core.catalog.render import SCORED_FOLDER
from knotica.core.catalog.stamp import HoleEntry, Stamp
from knotica.core.catalog.state import CatalogProblem, CatalogRead, CatalogUnreadable
from knotica.core.catalog.thresholds import THRESHOLDS, Level, Thresholds
from knotica.core.config import ConfigProblem, ConfiguredVaults, VaultProblem
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.search import MAX_PAGE_SIZE, RipgrepBackend, SearchResult
from knotica.search.retrieval import question_to_search_query

# The two page shapes ``render`` writes under the scored folder; a test renders a listing and
# ranks it so that a change to either spelling there fails here.
_VAULT_PAGE = "vault.md"
_TOPICS_FOLDER = "topics"
_HEADING = "# "

# An entry covers a question when this many distinct content words of it occur in its coverage text
# and in no other entry's, whatever its share.
_FLOOR_WORDS = 10
_LISTED_AT_MOST = 20
# The share and the floor's count need every page holding a word of the question, whatever it scores.
_EVERY_SCORE = 0.0
# A share is stated, and compared with the cover share, at the precision the search gives a score.
_SHARE_DECIMALS = 4

_QUESTION_AT_MOST = 1000
_QUESTION_REFUSED = "vault action=coverage failed because the question {}."
_QUESTION_FIX = "Pass the user's question in their own words, 1 to 1,000 characters."
_NO_VAULT = "No knowledge vault is configured, so no vault can cover a question."
_REFRESH = "A build would refresh them: vault action=catalog_build mode=apply."
_BY_HAND = "The catalog was changed by hand since its newest build; the next build restores it."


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
    """What decides an entry's level: its score, the share of the question's content words it holds
    by weight, how many of them no other entry holds, and its vault's state.

    ``unreadable`` is the reason the build could not read the entry's vault, or ``None``.
    """

    entry: Entry
    share: float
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
    share: float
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


@dataclass(frozen=True, slots=True)
class Want:
    """What a ready report still needs before it can be filed, the act offered and its words.

    ``offer`` names the report's vault where ``{vault}`` stands.
    """

    word: str
    act: str
    offer: str


# A named vault's pages may answer what its coverage text does not say, so they are asked before
# the user hears of a gap.
_SEARCH_FIRST = (
    "Search {vault} before telling the user this question is not answered: pass vault={vault} to"
    " search or query, and answer only from what its pages hold."
)
NOTHING_WANTED = Want(
    "none",
    "search_first",
    _SEARCH_FIRST + " If they do not answer it, tell the user so and offer the ready gap report."
    " File it with gap_report, passing its four fields, only on the user's go-ahead: filing is a"
    " separate write. Creating a topic or a vault is a person's act.",
)
NEW_TOPIC = Want(
    "new_topic",
    "search_first",
    _SEARCH_FIRST + " If they do not answer it, tell the user so, offer the ready gap report and"
    " say that a new topic in {vault} is wanted. Creating a topic or a vault is a person's act;"
    " once the person names an existing topic or creates one, file the report with gap_report, a"
    " separate write, on their go-ahead.",
)
NEW_TOPIC_OR_VAULT = Want(
    "new_topic_or_vault",
    "offer_new_vault",
    "Tell the user this question is not answered here: nothing knotica holds covers it, and a new"
    " topic or a new vault is wanted. Creating either is a person's act. Nothing can be filed"
    " until a person names a topic; filing then is a separate write with gap_report, on their"
    " go-ahead.",
)
# A verdict's sentence ends with one of these, as it names a vault or none.
_SEARCH_IT_FIRST = " Search {} first."
_NOT_ANSWERED = " It is not answered here: do not answer it from a vault as if it were covered."


@dataclass(frozen=True, slots=True)
class Next:
    """The act the answer offers its reader, and the words that offer it."""

    act: str
    message: str


@dataclass(frozen=True, slots=True)
class ReadyGapReport:
    """A gap report in the form ``gap_report`` takes, filed only on a person's go-ahead."""

    vault: str | None
    topic: str | None
    question: str
    reason: str

    def __post_init__(self) -> None:
        if self.topic is not None and self.vault is None:
            raise ValueError(f"a ready report that names a topic ({self.topic!r}) names its vault")

    @property
    def wanted(self) -> Want:
        if self.vault is None:
            return NEW_TOPIC_OR_VAULT
        return NEW_TOPIC if self.topic is None else NOTHING_WANTED

    @property
    def next(self) -> Next:
        return Next(self.wanted.act, self.wanted.offer.format(vault=self.vault))


@dataclass(frozen=True, slots=True)
class Covered:
    """A topic's entry covers the question: the first listed such topic."""

    vault: str
    topic: str

    @property
    def message(self) -> str:
        return f"{self.topic} of {self.vault} covers this question."

    @property
    def next(self) -> Next:
        return Next(
            "open",
            f"Open {self.vault} for this question: pass vault={self.vault} and"
            f" topic={self.topic} to search or query.",
        )


@dataclass(frozen=True, slots=True)
class NoTopic:
    """No topic covers the question and a vault's own entry does: that vault is its home."""

    home: str
    report: ReadyGapReport

    @property
    def message(self) -> str:
        found = f"{self.home} is this question's home, and none of its topics covers it."
        return found + _SEARCH_IT_FIRST.format(self.home)

    @property
    def next(self) -> Next:
        return self.report.next


@dataclass(frozen=True, slots=True)
class Uncovered:
    """No entry covers the question; the nearest vault is the first listed read vault's, if any.

    ``nearer_unread`` names the vault of the first listed entry when the build could not read it:
    it was passed over, and the message says why.
    """

    nearest: str | None
    report: ReadyGapReport
    nearer_unread: str | None = None

    @property
    def message(self) -> str:
        if self.nearest is None:
            found = "Nothing covers this question, and no vault is close"
            passed_over = f" but {self.nearer_unread}, which could not be read"
            then = _NOT_ANSWERED
        else:
            found = f"Nothing covers this question. The nearest vault is {self.nearest}"
            passed_over = f"; {self.nearer_unread}, which is nearer, could not be read"
            then = _SEARCH_IT_FIRST.format(self.nearest)
        return f"{found}{passed_over if self.nearer_unread else ''}.{then}"

    @property
    def next(self) -> Next:
        return self.report.next


Verdict = Covered | NoTopic | Uncovered


@dataclass(frozen=True, slots=True)
class NoneBuilt:
    """No catalog is registered: the build's own offer, ``None`` with no vault folder to sit by."""

    offer: CatalogOffer | None
    reason = "not_built"


@dataclass(frozen=True, slots=True)
class CannotBeRead:
    """The registered ``catalog`` cannot be read, for ``problem``, so nothing may rely on it."""

    catalog: str
    problem: VaultProblem | CatalogProblem
    reason = "unreadable"


#: No catalog to answer from: never a refusal, and never an entry, a verdict or a report.
NoCatalog = NoneBuilt | CannotBeRead


@dataclass(frozen=True, slots=True)
class Answered:
    """The verdict from the catalog as it stands, its listed entries, and how current it is.

    ``further`` counts the entries with a level past the listed ones; ``freshness`` is the
    catalog's own read: its state, the vaults a build would refresh and its newest build.
    """

    verdict: Verdict
    entries: tuple[Leveled, ...]
    further: int
    thresholds: Thresholds
    catalog: str
    freshness: CatalogRead

    @property
    def freshness_message(self) -> str | None:
        """What a build would refresh and whether a person changed the catalog, else ``None``."""
        return _freshness_message(self.freshness)


def check(configured: ConfiguredVaults | ConfigProblem, question: str) -> Answered | NoCatalog:
    """Which vaults and topics cover ``question``, from the catalog alone.

    Refuses ``INVALID_ARGUMENT`` for a question that breaks its rule and ``NOT_CONFIGURED`` with no
    knowledge vault; reads each knowledge vault's tip and none of its content.
    """
    _require_a_question(question)
    vaults = _with_knowledge(configured)
    match state.read_catalog(vaults):
        case state.NoCatalog():
            return NoneBuilt(propose_offer(vaults))
        case CatalogUnreadable(reason=problem):
            return CannotBeRead(vaults.catalog_name, problem)
        case CatalogRead() as read:
            # The question stays in this process: no word of it reaches a command line.
            found = assess(
                _folder_of_catalog(vaults),
                read.stamp,
                question,
                THRESHOLDS,
                frozenset(vault.name for vault in vaults.knowledge),
                in_process=True,
            )
            return Answered(
                verdict(found, question),
                found.listed,
                found.further,
                THRESHOLDS,
                vaults.catalog_name,
                read,
            )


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
    words = content_words(question)
    query = " ".join(words)
    pages = _pages_at_or_above(catalog_root, stamp, query, _EVERY_SCORE, in_process)
    # A word's weight counts every page holding it, the ones that name no entry included.
    weights = _word_weights(words, tuple(text for _, text in pages), _listed_pages(catalog_root))
    entries = tuple((entry, text) for entry, text in pages if entry is not None)
    counts = unique_word_counts(query, tuple(text for _, text in entries))
    found = tuple(
        Found(
            entry,
            _share_of(text, weights),
            count,
            entry.vault in configured,
            _hole_reason(stamp, entry.vault),
        )
        for (entry, text), count in zip(entries, counts, strict=True)
    )
    return levels(found, thresholds)


def content_words(question: str) -> tuple[str, ...]:
    """The words of ``question`` the headless query's builder keeps, lower-cased, each once."""
    return tuple(dict.fromkeys(question_to_search_query(question).lower().split()))


def levels(found: tuple[Found, ...], thresholds: Thresholds) -> Levels:
    """The entries that reach a level, ordered: score highest first, then vault, then topic."""
    leveled = (_leveled(each, thresholds) for each in found)
    return Levels(tuple(sorted((each for each in leveled if each is not None), key=_order)))


def unique_word_counts(query: str, texts: tuple[str, ...]) -> tuple[int, ...]:
    """For each text, the distinct words of ``query`` it holds and no other text holds.

    Words are split and matched as the search matches them: on white space, case-insensitively,
    anywhere in the text, so a word inside another text's longer word is shared with it.
    """
    lowered = tuple(text.lower() for text in texts)
    holders = [
        tuple(index for index, text in enumerate(lowered) if word in text)
        for word in {word.lower() for word in query.split()}
    ]
    return tuple(holders.count((index,)) for index in range(len(texts)))


def verdict(levels: Levels, question: str) -> Verdict:
    """The first that holds: a topic covers the question, a vault's own entry does, or nothing.

    A vault the build could not read is never named as a question's home or nearest vault, nor as
    a report's: its entry never covers, and the nearest vault is the first listed one it read.
    """
    covering = [entry for entry in levels.entries if entry.level is Level.COVERS]
    for entry in covering:
        if entry.topic is not None:
            return Covered(entry.vault, entry.topic)
    if covering:
        home = covering[0].vault
        reason = f"vault coverage: {home} is its home and no topic of it covers it."
        return NoTopic(home, _ready_report(levels, question, home, reason))
    # Nothing covers, so every entry with a level is close.
    nearest = next((e.vault for e in levels.listed if e.unreadable is None), None)
    first = levels.listed[0] if levels.listed else None
    nearer_unread = first.vault if first is not None and first.unreadable is not None else None
    if nearest is None:
        reason = "vault coverage: nothing covers it, and no vault is close."
    else:
        reason = f"vault coverage: nothing covers it; the nearest vault is {nearest}."
    return Uncovered(nearest, _ready_report(levels, question, nearest, reason), nearer_unread)


def rank(
    catalog_root: Path, stamp: Stamp, question: str, floor: float, *, in_process: bool = False
) -> Ranked:
    """Score ``question`` against the catalog's listing, keeping what scores at or above ``floor``.

    ``in_process`` asks the search for its own walk instead of ripgrep, so that no word of the
    question is on a child process's command line; both engines rank a catalog alike.
    """
    pages = _pages_at_or_above(catalog_root, stamp, question, floor, in_process)
    return Ranked(tuple(entry for entry, _ in pages if entry is not None), len(pages))


def _word_weights(
    words: tuple[str, ...], hit_texts: tuple[str, ...], listed_pages: int
) -> dict[str, float]:
    """What each word weighs: the search's own inverse document frequency over the listing.

    ``hit_texts`` are the pages holding any of the words, so every other listed page holds none.
    """
    lowered = tuple(text.lower() for text in hit_texts)
    holding = {word: sum(word in text for text in lowered) for word in words}
    return {
        word: math.log(1 + (listed_pages - count + 0.5) / (count + 0.5))
        for word, count in holding.items()
    }


def _share_of(text: str, weights: dict[str, float]) -> float:
    """The weight of the words ``text`` holds over the weight of them all; 0 when that is 0."""
    total = sum(weights.values())
    if total <= 0:
        return 0.0
    lowered = text.lower()
    held = sum(weight for word, weight in weights.items() if word in lowered)
    return round(held / total, _SHARE_DECIMALS)


def _listed_pages(catalog_root: Path) -> int:
    """How many pages the search counts in the scored folder: its Markdown files, none hidden."""
    folder = catalog_root / SCORED_FOLDER
    return sum(
        page.is_file() and not any(part.startswith(".") for part in page.relative_to(folder).parts)
        for page in folder.rglob("*.md")
    )


def _leveled(found: Found, thresholds: Thresholds) -> Leveled | None:
    level = _level_of(found, thresholds)
    if level is None:
        return None
    entry = found.entry
    return Leveled(
        entry.vault,
        entry.topic,
        level,
        entry.score,
        found.share,
        found.configured,
        found.unreadable,
    )


def _level_of(found: Found, thresholds: Thresholds) -> Level | None:
    if found.unreadable is not None:
        # Such a vault's only coverage text is its name, which never speaks for what it holds.
        return Level.CLOSE if found.entry.score >= thresholds.close else None
    if found.unique_words >= _FLOOR_WORDS:
        return Level.COVERS
    return thresholds.level_of(found.share, found.entry.score)


def _order(entry: Leveled) -> tuple[float, str, bool, str]:
    return (-entry.score, entry.vault, entry.topic is not None, entry.topic or "")


def _ready_report(levels: Levels, question: str, vault: str | None, reason: str) -> ReadyGapReport:
    """The report for ``vault``, naming its first listed topic; none of them covers here."""
    topics = (entry.topic for entry in levels.listed if entry.vault == vault)
    return ReadyGapReport(vault, next((t for t in topics if t is not None), None), question, reason)


def _hole_reason(stamp: Stamp, vault: str) -> str | None:
    listed = stamp.entry(vault)
    return listed.reason if isinstance(listed, HoleEntry) else None


def _pages_at_or_above(
    catalog_root: Path, stamp: Stamp, query: str, floor: float, in_process: bool
) -> tuple[tuple[Entry | None, str], ...]:
    """Each hit at or above ``floor``: the entry it names, ``None`` for none, and its page's text."""
    backend = RipgrepBackend(catalog_root, in_process=in_process)
    hits = _hits_at_or_above(backend, query, floor)
    return tuple(_page_of(catalog_root, stamp, hit) for hit in hits)


def _hits_at_or_above(backend: RipgrepBackend, query: str, floor: float) -> list[SearchResult]:
    """Every hit scoring at or above ``floor``, paging only while the scores stay there."""
    hits: list[SearchResult] = []
    cursor = ""
    while True:
        page = backend.search(query, topic=SCORED_FOLDER, cursor=cursor, limit=MAX_PAGE_SIZE)
        hits.extend(result for result in page.results if result.score >= floor)
        # Results come in score order, so a page that ends below the floor ends the walk.
        if not page.has_more or page.results[-1].score < floor:
            return hits
        cursor = page.next_cursor


def _page_of(catalog_root: Path, stamp: Stamp, hit: SearchResult) -> tuple[Entry | None, str]:
    text = _text_of(catalog_root / hit.path) or ""
    return _entry_named_by(stamp, hit, text), text


def _entry_named_by(stamp: Stamp, hit: SearchResult, text: str) -> Entry | None:
    """The entry a hit names, or ``None`` when it names none."""
    match PurePosixPath(hit.path).parts:
        case (_, folder, name) if name == _VAULT_PAGE:
            vault = stamp.name_of(folder)
            return None if vault is None else Entry(vault, None, hit.score)
        case (_, folder, folder_name, _) if folder_name == _TOPICS_FOLDER:
            vault = stamp.name_of(folder)
            topic = _topic_named_by(text)
            return None if vault is None or topic is None else Entry(vault, topic, hit.score)
        case _:
            return None


def _text_of(page: Path) -> str | None:
    try:
        return page.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _topic_named_by(text: str) -> str | None:
    """The topic a page names in its first line, ``# <name>``, or ``None`` when it names none."""
    first_line = text.split("\n", 1)[0]
    name = first_line.removeprefix(_HEADING) if first_line.startswith(_HEADING) else ""
    return name or None


def _require_a_question(question: str) -> None:
    if not question:
        rule = "is empty"
    elif not question.strip():
        rule = "holds only spaces"
    elif len(question) > _QUESTION_AT_MOST:
        rule = f"is {len(question):,} characters, at most {_QUESTION_AT_MOST:,}"
    else:
        return
    raise KnoticaError(ErrorCode.INVALID_ARGUMENT, _QUESTION_REFUSED.format(rule), _QUESTION_FIX)


def _with_knowledge(configured: ConfiguredVaults | ConfigProblem) -> ConfiguredVaults:
    if isinstance(configured, ConfigProblem):
        raise KnoticaError(ErrorCode.NOT_CONFIGURED, configured.detail, cause=configured.kind)
    if not configured.knowledge:
        raise KnoticaError(ErrorCode.NOT_CONFIGURED, _NO_VAULT, cause=NotConfiguredCause.NO_VAULT)
    return configured


def _folder_of_catalog(vaults: ConfiguredVaults) -> Path:
    """The catalog's folder; a catalog that reads always has one."""
    entry = vaults.catalog
    if entry is None or entry.root is None:
        raise ValueError("a catalog that reads has a folder")
    return entry.root


def _freshness_message(read: CatalogRead) -> str | None:
    lists = read.freshness
    clauses = [
        form.format(_names(names))
        for names, form in (
            (lists.listed_older, "lists {} at an older commit"),
            (lists.not_listed, "does not list {}"),
            (lists.no_longer_configured, "lists {}, which the configuration no longer names"),
        )
        if names
    ]
    sentences = [f"The catalog {_names(clauses)}. {_REFRESH}"] if clauses else []
    if read.changed_by_hand:
        sentences.append(_BY_HAND)
    return " ".join(sentences) or None


def _names(items: tuple[str, ...] | list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"
