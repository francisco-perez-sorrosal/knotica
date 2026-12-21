"""Measure whether routing a question through the catalog beats searching every vault.

The falsifier of ``.ai-state/measurements/CATALOG_FALSIFIER.md``, read at 100 pages for each
vault: generator version 1 holds what the record leaves to it. Four synthetic knowledge vaults
are built as folders of pages under ``tempfile.mkdtemp()``, their catalog is rendered from a
``Listing`` made here, and the folder is removed at the end. No vault argument, no git, no model
client, no network request, and the configuration is never read. Standard output is the reading,
the same bytes for the same seed; the throwaway path and every duration go to standard error.

Through the catalog a question goes to the vault of the first entry that covers it; directly, the
existing search is asked once on each vault, a vault's score is its best hit, and the highest
(equal scores in name order) names its vault unless it is below the direct threshold. Both
thresholds are set on the calibration half and read on the other. A question has fewer than ten
words, so the check's floor of ten unique words never applies.
"""

from __future__ import annotations

import argparse
import random
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from knotica.core.catalog.coverage import Found, Leveled, levels, rank  # noqa: E402
from knotica.core.catalog.listing import (  # noqa: E402
    Chartered,
    CharterCoverage,
    ListedTopic,
    Listing,
    ReadVault,
    folder_of,
)
from knotica.core.catalog.render import render  # noqa: E402
from knotica.core.catalog.stamp import Stamp, stamp_of  # noqa: E402
from knotica.core.catalog.thresholds import Level, Thresholds  # noqa: E402
from knotica.search import RipgrepBackend  # noqa: E402

SEED = 20261219
GENERATOR_VERSION = 1

# The record's parameters. Names sort in the order of TOPICS, which gives each vault's topic count.
VAULT_NAMES = ("vault-a", "vault-b", "vault-c", "vault-d")
TOPICS = (4, 5, 5, 6)
PAGES = 100
SHARED_WORDS = 300
OWN_WORDS = 600
IN_SCOPE_PER_VAULT = 24
OUT_OF_SCOPE = 24
MIN_QUESTIONS = 40

# What the record leaves to the generator.
PAGE_WORDS = 120  # a third of them from the shared pool
ENTRY_WORDS = 12  # the words of a page the index gives as its entry
QUESTION_WORDS = 8
ABSENT_WORDS = 100
DESCRIPTION_WORDS = 6
COVER_WORDS = 4
CANNOT_TELL, FIRED, NOT_FIRED = "cannot tell", "fired", "not fired"


@dataclass(frozen=True)
class Page:
    topic: str
    words: tuple[str, ...]

    @property
    def entry(self) -> str:
        return " ".join(self.words[:ENTRY_WORDS])


@dataclass(frozen=True)
class SyntheticVault:
    name: str
    pages: tuple[Page, ...]

    def pages_of(self, topic: str) -> tuple[Page, ...]:
        return tuple(page for page in self.pages if page.topic == topic)

    @property
    def topics(self) -> tuple[str, ...]:
        return tuple(sorted({page.topic for page in self.pages}))


@dataclass(frozen=True)
class Question:
    text: str
    vault: str | None
    topic: str | None


@dataclass(frozen=True)
class World:
    vaults: tuple[SyntheticVault, ...]
    listing: Listing
    calibration: tuple[Question, ...]
    reading: tuple[Question, ...]


def build_world(seed: int = SEED, pages_per_vault: int = PAGES) -> World:
    """The vaults, their catalog's listing and the two halves of questions, all from ``seed``."""
    rng = random.Random(seed)
    shared = [f"common{index:03d}" for index in range(SHARED_WORDS)]
    vaults = tuple(
        _vault(rng, number, name, shared, pages_per_vault)
        for number, name in enumerate(VAULT_NAMES)
    )
    listing = Listing(tuple(_listed(rng, vault, number) for number, vault in enumerate(vaults)))
    groups = [_in_scope(rng, vault) for vault in vaults] + [_out_of_scope(rng)]
    halves = [_split(rng, group) for group in groups]
    return World(
        vaults,
        listing,
        tuple(q for first, _ in halves for q in first),
        tuple(q for _, second in halves for q in second),
    )


def _vault(
    rng: random.Random, number: int, name: str, shared: Sequence[str], pages: int
) -> SyntheticVault:
    own = [f"own{chr(ord('a') + number)}{index:03d}" for index in range(OWN_WORDS)]
    made = []
    for at in range(pages):
        words = [rng.choice(shared) for _ in range(PAGE_WORDS // 3)]
        words += [rng.choice(own) for _ in range(PAGE_WORDS - PAGE_WORDS // 3)]
        rng.shuffle(words)
        made.append(Page(f"topic-{at % TOPICS[number] + 1}", tuple(words)))
    return SyntheticVault(name, tuple(made))


def _phrase(rng: random.Random, pages: Sequence[Page], count: int) -> str:
    """``count`` distinct words of ``pages``, as a person describing them would pick."""
    return " ".join(rng.sample(sorted({word for page in pages for word in page.words}), count))


def _listed(rng: random.Random, vault: SyntheticVault, number: int) -> ReadVault:
    charter = Chartered(
        "subject",
        f"{vault.name} holds notes on {_phrase(rng, vault.pages, DESCRIPTION_WORDS)}",
        tuple(_phrase(rng, vault.pages, COVER_WORDS) for _ in range(3)),
        (),
    )
    topics = tuple(
        _listed_topic(rng, vault, topic, chartered=at < len(vault.topics) // 2)
        for at, topic in enumerate(vault.topics)
    )
    return ReadVault(vault.name, folder_of(vault.name), charter, None, f"{number + 1:040x}", topics)


def _listed_topic(
    rng: random.Random, vault: SyntheticVault, topic: str, *, chartered: bool
) -> ListedTopic:
    pages = vault.pages_of(topic)
    charter = None
    if chartered:
        summary = f"{topic} holds notes on {_phrase(rng, pages, DESCRIPTION_WORDS)}"
        charter = CharterCoverage(summary, tuple(_phrase(rng, pages, COVER_WORDS) for _ in "ab"))
    index_line = f"notes on {_phrase(rng, pages, DESCRIPTION_WORDS)}"
    entries = tuple(page.entry for page in pages)
    return ListedTopic(topic, folder_of(topic), charter, index_line, entries, ())


def _in_scope(rng: random.Random, vault: SyntheticVault) -> list[Question]:
    pages = [rng.choice(vault.pages) for _ in range(IN_SCOPE_PER_VAULT)]
    words = (rng.sample(sorted(set(page.words)), QUESTION_WORDS) for page in pages)
    return [Question(" ".join(w), vault.name, page.topic) for w, page in zip(words, pages)]


def _out_of_scope(rng: random.Random) -> list[Question]:
    absent = [f"ghost{index:03d}" for index in range(ABSENT_WORDS)]
    words = (rng.sample(absent, QUESTION_WORDS) for _ in range(OUT_OF_SCOPE))
    return [Question(" ".join(w), None, None) for w in words]


def _split(rng: random.Random, group: list[Question]) -> tuple[list[Question], list[Question]]:
    rng.shuffle(group)
    half = len(group) // 2
    return group[:half], group[half:]


def write_world(root: Path, world: World) -> None:
    """The catalog's files, and each vault's index and pages, under ``root``."""
    for path, text in render(world.listing).items():
        _write(root / "catalog" / path, text)
    for vault in world.vaults:
        folder = root / "vaults" / vault.name
        entries = "\n".join(f"- {page.entry}" for page in vault.pages)
        _write(folder / "index.md", f"# {vault.name}\n\n{entries}\n")
        for at, page in enumerate(vault.pages):
            body = f"# {' '.join(page.words[:3])}\n\n{' '.join(page.words)}\n"
            _write(folder / page.topic / f"page-{at:03d}.md", body)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@dataclass(frozen=True)
class Scored:
    """What each router gave one question, before any threshold is applied."""

    question: Question
    found: tuple[Found, ...]
    best_vault: str | None
    best_score: float

    @property
    def top_score(self) -> float:
        return self.found[0].entry.score if self.found else 0.0

    def covering(self, cover: float) -> tuple[Leveled, ...]:
        """The entries that cover the question at ``cover``, in the check's order."""
        decided = levels(self.found, Thresholds(cover)).entries
        return tuple(entry for entry in decided if entry.level is Level.COVERS)

    def catalog_right(self, cover: float) -> bool:
        """Whether the vault of the first covering entry, if any, is the question's vault."""
        covering = self.covering(cover)
        return (covering[0].vault if covering else None) == self.question.vault

    def has_its_topic_first(self, cover: float) -> bool:
        """Whether the first covering topic is the question's own."""
        topics = [entry for entry in self.covering(cover) if entry.topic is not None]
        first = (topics[0].vault, topics[0].topic) if topics else None
        return first == (self.question.vault, self.question.topic)

    def direct_right(self, threshold: float) -> bool:
        """Whether the best vault, unless it scores below ``threshold``, is the question's."""
        return (self.best_vault if self.best_score >= threshold else None) == self.question.vault


def found_in_catalog(catalog: Path, stamp: Stamp, question: str) -> tuple[Found, ...]:
    ranked = rank(catalog, stamp, question, 0.0, in_process=True)
    return tuple(Found(entry, 0, True, None) for entry in ranked.entries)


def search_each_vault(backends: dict[str, RipgrepBackend], q: str) -> tuple[str | None, float]:
    """The vault holding the best hit and that hit's score; equal scores go to the lower name."""
    best: tuple[str | None, float] = (None, 0.0)
    for name in sorted(backends):
        results = backends[name].search(q, limit=1).results
        if results and results[0].score > best[1]:
            best = (name, results[0].score)
    return best


def lowest_best(cuts: Sequence[float], correct_at: Callable[[float], int]) -> float:
    """The cut that routes the most questions correctly; equal counts go to the lower."""
    if not cuts:
        raise ValueError("no question scored above zero, so there is no threshold to set")
    return max(sorted(set(cuts)), key=correct_at)


def verdict(questions: int, b: int, c: int) -> str:
    """The record's four rules, the first that applies."""
    if questions < MIN_QUESTIONS:
        return CANNOT_TELL
    if b <= c:
        return FIRED
    lead = b - c
    # lead >= 2 * sqrt(b + c), squared so that no square root is rounded.
    if lead >= 3 and lead * lead >= 4 * (b + c):
        return NOT_FIRED
    return CANNOT_TELL


@dataclass(frozen=True)
class Reading:
    """The reading half routed both ways at the thresholds the calibration half set."""

    scored: tuple[Scored, ...]
    cover: float
    direct: float

    @property
    def catalog(self) -> tuple[bool, ...]:
        return tuple(s.catalog_right(self.cover) for s in self.scored)

    @property
    def search(self) -> tuple[bool, ...]:
        return tuple(s.direct_right(self.direct) for s in self.scored)

    @property
    def b(self) -> int:
        return sum(ours and not theirs for ours, theirs in zip(self.catalog, self.search))

    @property
    def c(self) -> int:
        return sum(theirs and not ours for ours, theirs in zip(self.catalog, self.search))

    def accuracy(self, correct: tuple[bool, ...], *, in_scope: bool) -> str:
        flags = [
            ok for ok, s in zip(correct, self.scored) if (s.question.vault is not None) is in_scope
        ]
        return f"{sum(flags)} of {len(flags)}"


def read(calibration: Sequence[Scored], reading: Sequence[Scored]) -> Reading:
    """Set both thresholds on ``calibration`` and route ``reading`` with them."""
    # A router can only change its answer at a score a calibration question gave it.
    tops = [s.top_score for s in calibration if s.top_score > 0]
    bests = [s.best_score for s in calibration if s.best_score > 0]
    cover = lowest_best(tops, lambda cut: sum(s.catalog_right(cut) for s in calibration))
    direct = lowest_best(bests, lambda cut: sum(s.direct_right(cut) for s in calibration))
    return Reading(tuple(reading), cover, direct)


def report(reading: Reading, seed: int) -> list[str]:
    """The reading's lines: the record's form, then the descriptive figures."""
    n_in = sum(s.question.vault is not None for s in reading.scored)
    right_topic = sum(s.has_its_topic_first(reading.cover) for s in reading.scored)
    catalog, direct = reading.catalog, reading.search
    word = verdict(len(reading.scored), reading.b, reading.c)
    return [
        f"catalog falsifier: generator {GENERATOR_VERSION}, seed {seed}",
        f"{PAGES} pages: reading half {len(reading.scored)}; catalog correct {sum(catalog)};"
        f" direct correct {sum(direct)}; b {reading.b}; c {reading.c}; verdict {word};"
        f" cover threshold {reading.cover:.4f}; direct threshold {reading.direct:.4f};"
        f" close threshold {Thresholds(reading.cover).close:.4f}",
        *(f"{pages} pages: {CANNOT_TELL} (read at step 3.6)" for pages in (1000, 10000)),
        f"catalog: in scope {reading.accuracy(catalog, in_scope=True)},"
        f" out of scope {reading.accuracy(catalog, in_scope=False)};"
        f" first covering topic is the question's topic for {right_topic} of {n_in}",
        f"direct: in scope {reading.accuracy(direct, in_scope=True)},"
        f" out of scope {reading.accuracy(direct, in_scope=False)}",
    ]


def measure(root: Path, seed: int, *, show_time: bool) -> list[str]:
    """Build the world under ``root``, route every question both ways and read the result."""
    world = build_world(seed)
    write_world(root, world)
    stamp = stamp_of(world.listing)
    backends = {
        v.name: RipgrepBackend(root / "vaults" / v.name, in_process=True) for v in world.vaults
    }
    questions = (*world.calibration, *world.reading)
    started = time.perf_counter()
    found = [found_in_catalog(root / "catalog", stamp, q.text) for q in questions]
    middle = time.perf_counter()
    best = [search_each_vault(backends, q.text) for q in questions]
    ended = time.perf_counter()
    if show_time:
        each = len(questions)
        print(
            f"a question takes {(middle - started) / each:.4f} s through the catalog,"
            f" {(ended - middle) / each:.4f} s directly",
            file=sys.stderr,
        )
    scored = [Scored(q, f, *b) for q, f, b in zip(questions, found, best)]
    split = len(world.calibration)
    return report(read(scored[:split], scored[split:]), seed)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED, help="the generator's seed")
    parser.add_argument("--time", action="store_true", help="print each router's time to stderr")
    args = parser.parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix="catalog-falsifier-"))
    print(f"throwaway folder: {root}", file=sys.stderr)
    try:
        lines = measure(root, args.seed, show_time=args.time)
    finally:
        shutil.rmtree(root)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
