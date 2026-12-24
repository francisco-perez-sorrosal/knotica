"""Asking the existing search about the listing, and mapping each hit to the entry it names.

The check scores a question by the search's own score of an entry's coverage text, with the scan
held to the listing's folder so the corpus statistics are those texts alone. A vault is found
through the stamp, never by decoding a folder; a topic through the first line of its page. Every
hit that names no entry is dropped, and a word found only on a page of what is not scored takes no
slot, because that folder is never read.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from knotica.core.catalog import coverage
from knotica.core.catalog.coverage import Entry, Ranked, rank
from knotica.core.catalog.listing import (
    Chartered,
    CharterCoverage,
    ListedTopic,
    ListedVault,
    Listing,
    ReadVault,
    Uncharted,
    UnreadableVault,
    folder_of,
)
from knotica.core.catalog.render import render
from knotica.core.catalog.stamp import HoleEntry, ReadEntry, Stamp, stamp_of
from knotica.core.config import VaultProblem

NO_FLOOR = 0.0


def topic(
    name: str,
    *,
    summary: str | None = None,
    covers: tuple[str, ...] = (),
    index_line: str | None = None,
    page_entries: tuple[str, ...] = (),
    leaves_out: tuple[str, ...] = (),
) -> ListedTopic:
    charter = CharterCoverage(summary, covers) if summary is not None else None
    return ListedTopic(name, folder_of(name), charter, index_line, page_entries, leaves_out)


def vault(
    name: str,
    *topics: ListedTopic,
    covers: tuple[str, ...] | None = None,
    leaves_out: tuple[str, ...] = (),
) -> ReadVault:
    charter: Chartered | Uncharted = Uncharted("absent")
    if covers is not None:
        charter = Chartered("subject", f"What {name} holds", covers, leaves_out)
    return ReadVault(name, folder_of(name), charter, None, "c0ffee", tuple(topics))


def listing_of(*vaults: ListedVault) -> Listing:
    listing = Listing.of(vaults)
    assert isinstance(listing, Listing)
    return listing


def write_catalog(root: Path, listing: Listing) -> Path:
    for path, text in render(listing).items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return root


def ranked(tmp_path: Path, *vaults: ListedVault, question: str, floor: float = NO_FLOOR) -> Ranked:
    listing = listing_of(*vaults)
    return rank(write_catalog(tmp_path / "catalog", listing), stamp_of(listing), question, floor)


def alpha_and_beta() -> tuple[ReadVault, ReadVault]:
    alpha = vault(
        "alpha",
        topic("t1", summary="Orchids at home", covers=("quokkaword grows slowly",)),
        topic("t2", index_line="Notes on cacti", page_entries=("Watering cacti rarely",)),
        covers=("tropical plants",),
        leaves_out=("hiddenleft foam",),
    )
    beta = vault("beta", topic("b1", summary="Ship models", covers=("rigging",)))
    return alpha, beta


def test_a_word_found_only_in_a_topics_covers_finds_that_topic(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()

    found = ranked(tmp_path, alpha, beta, question="quokkaword")

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("alpha", "t1")]
    assert found.hits == 1
    assert found.entries[0].score > 0


def test_a_word_found_only_on_an_about_page_finds_nothing_and_takes_no_slot(
    tmp_path: Path,
) -> None:
    alpha, beta = alpha_and_beta()
    listing = listing_of(alpha, beta)
    catalog = write_catalog(tmp_path / "catalog", listing)
    assert "hiddenleft" in (catalog / "about" / "alpha.md").read_text("utf-8")

    found = rank(catalog, stamp_of(listing), "hiddenleft", NO_FLOOR)

    assert found == Ranked(entries=(), hits=0)


def test_a_vaults_own_entry_is_found_without_a_topic(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()

    found = ranked(tmp_path, alpha, beta, question="tropical")

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("alpha", None)]


def test_a_vault_that_cannot_be_read_is_found_by_its_name_alone(tmp_path: Path) -> None:
    alpha, _ = alpha_and_beta()
    broken = UnreadableVault("gamma", folder_of("gamma"), VaultProblem.MISSING)

    found = ranked(tmp_path, alpha, broken, question="gamma")

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("gamma", None)]


def test_sixty_topics_sharing_a_word_are_all_found_across_the_pages(tmp_path: Path) -> None:
    topics = [topic(f"topic-{n:02d}", summary="sharedword") for n in range(60)]

    found = ranked(tmp_path, vault("big", *topics), question="sharedword")

    assert found.hits == 60
    assert sorted(entry.topic or "" for entry in found.entries) == [t.name for t in topics]


def test_paging_stops_at_the_floor_and_keeps_every_entry_at_or_above_it(tmp_path: Path) -> None:
    # Each topic is one word longer than the last, so each scores lower than the one before.
    topics = [topic(f"topic-{n:02d}", summary="sharedword " + "padding " * n) for n in range(60)]
    big = vault("big", *topics)
    every = ranked(tmp_path / "all", big, question="sharedword")
    floor = every.entries[54].score
    assert every.entries[55].score < floor

    found = ranked(tmp_path / "some", big, question="sharedword", floor=floor)

    assert [entry.score for entry in found.entries] == [e.score for e in every.entries[:55]]
    assert found.hits == 55
    assert all(entry.score >= floor for entry in found.entries)


def test_ranking_scores_the_text_as_given_with_its_dropped_words(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()

    found = ranked(tmp_path, alpha, beta, question="what")

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("alpha", None)]


def test_a_floor_above_every_score_lists_nothing(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()

    found = ranked(tmp_path, alpha, beta, question="quokkaword", floor=1000.0)

    assert found == Ranked(entries=(), hits=0)


def test_equal_scores_are_all_kept_in_the_searchs_own_order(tmp_path: Path) -> None:
    twins = vault("twins", topic("aa", summary="samewords"), topic("bb", summary="samewords"))

    found = ranked(tmp_path, twins, question="samewords")

    assert [entry.topic for entry in found.entries] == ["aa", "bb"]
    assert found.entries[0].score == found.entries[1].score


def test_a_question_of_ten_words_finds_the_entry_that_holds_them(tmp_path: Path) -> None:
    words = tuple(f"unique{n}" for n in range(10))
    alpha, beta = alpha_and_beta()
    holder = vault("holder", topic("tx", summary=" ".join(words)))

    found = ranked(tmp_path, alpha, beta, holder, question=" ".join(words))

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("holder", "tx")]


def test_a_question_of_regular_expression_characters_quotes_and_a_dash_is_literal(
    tmp_path: Path,
) -> None:
    literal = vault("code", topic("cpp", summary="c++ [brackets] -v flags"))
    other = vault("other", topic("t", summary="nothing relevant"))
    question = '.* c++ [brackets] -v "quoted" (open'

    found = ranked(tmp_path, literal, other, question=question)

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("code", "cpp")]


@pytest.mark.parametrize("question", ["-v", "--files", "-e", "\\", "(", "[", "*"])
def test_a_question_that_looks_like_an_option_or_a_pattern_never_fails(
    tmp_path: Path, question: str
) -> None:
    alpha, beta = alpha_and_beta()

    found = ranked(tmp_path, alpha, beta, question=question)

    assert isinstance(found, Ranked)


def test_a_folder_the_stamp_does_not_hold_is_ignored_but_still_counted_as_a_hit(
    tmp_path: Path,
) -> None:
    alpha, beta = alpha_and_beta()
    listing = listing_of(alpha, beta)
    catalog = write_catalog(tmp_path / "catalog", listing)
    only_alpha = Stamp((ReadEntry("alpha", folder_of("alpha"), "c0ffee"),))

    found = rank(catalog, only_alpha, "rigging", NO_FLOOR)

    assert found.entries == ()
    assert found.hits == 1


def test_a_topic_page_whose_first_line_names_no_topic_is_ignored(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()
    listing = listing_of(alpha, beta)
    catalog = write_catalog(tmp_path / "catalog", listing)
    page = catalog / "vaults" / "alpha" / "topics" / "t1.md"
    page.write_text("quokkaword with no heading\n", encoding="utf-8")

    found = rank(catalog, stamp_of(listing), "quokkaword", NO_FLOOR)

    assert found == Ranked(entries=(), hits=1)


def test_a_topic_is_named_by_its_page_and_a_vault_by_the_stamp_not_by_the_folder(
    tmp_path: Path,
) -> None:
    odd = vault("a b/c", topic("100% été", summary="oddword"), covers=("oddvault",))

    found = ranked(tmp_path, odd, question="oddword oddvault")

    assert {(entry.vault, entry.topic) for entry in found.entries} == {
        ("a b/c", "100% été"),
        ("a b/c", None),
    }


def test_every_rendered_scored_page_maps_back_to_its_own_entry(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()
    listing = listing_of(alpha, beta)
    catalog = write_catalog(tmp_path / "catalog", listing)
    stamp = stamp_of(listing)

    for name, topic_name in (("alpha", None), ("alpha", "t1"), ("alpha", "t2"), ("beta", "b1")):
        question = name if topic_name is None else topic_name
        found = rank(catalog, stamp, question, NO_FLOOR)
        assert Entry(name, topic_name, found.entries[0].score) in found.entries


def test_a_hole_in_the_stamp_still_maps_its_vault(tmp_path: Path) -> None:
    broken = UnreadableVault("gamma", folder_of("gamma"), VaultProblem.NOT_GIT)
    listing = listing_of(broken)
    catalog = write_catalog(tmp_path / "catalog", listing)
    stamp = stamp_of(listing)
    assert isinstance(stamp.vaults[0], HoleEntry)

    found = rank(catalog, stamp, "gamma", NO_FLOOR)

    assert [(entry.vault, entry.topic) for entry in found.entries] == [("gamma", None)]


def test_ranking_writes_nothing_to_the_catalog(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta()
    listing = listing_of(alpha, beta)
    catalog = write_catalog(tmp_path / "catalog", listing)
    before = sorted(
        (p.relative_to(catalog), p.read_bytes()) for p in catalog.rglob("*") if p.is_file()
    )

    rank(catalog, stamp_of(listing), "quokkaword rigging", NO_FLOOR)

    after = sorted(
        (p.relative_to(catalog), p.read_bytes()) for p in catalog.rglob("*") if p.is_file()
    )
    assert after == before


@pytest.mark.skipif(shutil.which("rg") is None, reason="ripgrep is not installed")
def test_the_ripgrep_engine_and_the_in_process_engine_rank_the_same_catalog_alike(
    tmp_path: Path,
) -> None:
    alpha, beta = alpha_and_beta()
    listing = listing_of(alpha, beta)
    catalog = write_catalog(tmp_path / "catalog", listing)
    stamp = stamp_of(listing)
    question = "quokkaword rigging cacti tropical c++ -v"

    with_ripgrep = rank(catalog, stamp, question, NO_FLOOR)
    in_process = rank(catalog, stamp, question, NO_FLOOR, in_process=True)

    assert len(with_ripgrep.entries) == 4
    assert in_process == with_ripgrep


def test_the_module_reaches_the_search_the_catalog_the_configuration_and_the_errors_only() -> None:
    source = Path(coverage.__file__).read_text("utf-8")

    imported = {
        line.split()[1] for line in source.splitlines() if line.startswith(("from ", "import "))
    }

    assert all(
        name == "__future__"
        or name.startswith(("knotica.search", "knotica.core.catalog"))
        or name in {"knotica.core.config", "knotica.core.errors"}
        or name in {"dataclasses", "math", "pathlib"}
        for name in imported
    ), imported
