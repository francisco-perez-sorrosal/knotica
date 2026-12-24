"""How well each entry covers a question: its level, the order, the twenty listed, the floor.

An entry covers when it holds at least the cover share of the question's content words by weight. One
that does not cover is close when its score is at or above the close threshold, and is not listed
below it. Whatever the cover share, an entry also covers when ten distinct content words of the
question occur in its coverage text and in no other entry's. An entry of a vault the catalog could
not read names its reason and never covers; an entry of a vault the configuration no longer names
says so.
"""

from __future__ import annotations

import math
import random
import shutil
from pathlib import Path

import pytest

from knotica.core.catalog.coverage import (
    Entry,
    Found,
    Leveled,
    Levels,
    assess,
    content_words,
    levels,
    unique_word_counts,
)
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
from knotica.core.catalog.stamp import stamp_of
from knotica.core.catalog.thresholds import Level, Thresholds
from knotica.core.config import VaultProblem

CUT = Thresholds(cover_share=0.6, close=1.0)
#: No score of these worlds is close, so an entry is listed only when it covers.
HIGH = Thresholds(cover_share=0.6, close=1000.0)
#: Every score is close and any share covers.
LOW = Thresholds(cover_share=0.001, close=0.001)
TEN_WORDS = tuple(f"floorword{n}" for n in range(10))
#: Words no page holds: ten of them beside ten held ones take the holder's share below the cut.
NOWHERE_WORDS = tuple(f"nowhereword{n}" for n in range(10))


# --- builders -----------------------------------------------------------------------------------


def found(
    vault: str,
    topic: str | None = None,
    score: float = 1.0,
    *,
    share: float = 0.0,
    unique_words: int = 0,
    configured: bool = True,
    unreadable: str | None = None,
) -> Found:
    return Found(Entry(vault, topic, score), share, unique_words, configured, unreadable)


def keys(result: Levels) -> list[tuple[str, str | None]]:
    return [(entry.vault, entry.topic) for entry in result.listed]


def a_topic(
    name: str,
    *,
    covers: tuple[str, ...] = (),
    leaves_out: tuple[str, ...] = (),
) -> ListedTopic:
    charter = CharterCoverage(f"About {name}", covers)
    return ListedTopic(name, folder_of(name), charter, None, (), leaves_out)


def a_vault(
    name: str,
    *topics: ListedTopic,
    covers: tuple[str, ...] = ("general matters",),
    leaves_out: tuple[str, ...] = (),
) -> ReadVault:
    charter = Chartered("subject", f"What {name} holds", covers, leaves_out)
    return ReadVault(name, folder_of(name), charter, None, "c0ffee", tuple(topics))


def write_catalog(catalog: Path, listing: Listing) -> Path:
    for path, text in render(listing).items():
        (catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (catalog / path).write_text(text, encoding="utf-8")
    return catalog


def assessed(
    tmp_path: Path,
    *vaults: ListedVault,
    question: str,
    thresholds: Thresholds,
    configured: frozenset[str] | None = None,
) -> Levels:
    listing = Listing.of(vaults)
    assert isinstance(listing, Listing)
    catalog = write_catalog(tmp_path / "catalog", listing)
    names = frozenset(vault.name for vault in vaults) if configured is None else configured
    return assess(catalog, stamp_of(listing), question, thresholds, names)


def alpha_and_beta(t1_covers: tuple[str, ...]) -> tuple[ReadVault, ReadVault]:
    alpha = a_vault(
        "alpha",
        a_topic("t1", covers=t1_covers),
        a_topic("t2", covers=("cacti and succulents",)),
        covers=("tropical plants",),
    )
    beta = a_vault("beta", a_topic("b1", covers=("rigging and sails",)))
    return alpha, beta


# --- the level of a share and a score -----------------------------------------------------------


@pytest.mark.parametrize(
    ("share", "score", "level"),
    [
        (0.6001, 1.5, Level.COVERS),
        (0.6, 1.5, Level.COVERS),
        (0.5999, 1.5, Level.CLOSE),
        (0.5999, 1000.0, Level.CLOSE),
        (0.0, 1.0001, Level.CLOSE),
        (0.0, 1.0, Level.CLOSE),
    ],
)
def test_an_entry_covers_by_its_share_and_is_otherwise_close_by_its_score(
    share: float, score: float, level: Level
) -> None:
    result = levels((found("alpha", "t1", score, share=share),), CUT)

    assert result.listed == (Leveled("alpha", "t1", level, score, share, True, None),)


def test_a_covering_entry_whose_score_is_below_the_close_threshold_is_listed_and_covers() -> None:
    result = levels((found("alpha", "t1", 0.01, share=0.6),), CUT)

    assert result.listed == (Leveled("alpha", "t1", Level.COVERS, 0.01, 0.6, True, None),)


def test_an_entry_just_below_the_close_threshold_is_not_listed() -> None:
    result = levels((found("alpha", "t1", 0.9999), found("alpha", "t2", 0.0)), CUT)

    assert (result.listed, result.further) == ((), 0)


def test_nothing_below_close_is_listed_among_entries_above_it() -> None:
    result = levels(
        (
            found("alpha", None, 3.0, share=1.0),
            found("alpha", "t1", 0.5),
            found("beta", "b1", 1.5),
        ),
        CUT,
    )

    assert [(entry.vault, entry.topic, entry.level) for entry in result.listed] == [
        ("alpha", None, Level.COVERS),
        ("beta", "b1", Level.CLOSE),
    ]


# --- the order ----------------------------------------------------------------------------------


def test_entries_are_ordered_by_score_highest_first() -> None:
    result = levels((found("a", "x", 1.2), found("b", "y", 5.0), found("c", "z", 2.5)), CUT)

    assert [entry.score for entry in result.listed] == [5.0, 2.5, 1.2]


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_equal_scores_order_by_vault_then_the_vault_before_its_topics_then_by_topic(
    seed: int,
) -> None:
    every = [
        found(vault, topic, 1.5)
        for vault in ("south", "north")
        for topic in ("rivers", None, "lakes")
    ]
    random.Random(seed).shuffle(every)

    result = levels(tuple(every), CUT)

    assert keys(result) == [
        ("north", None), ("north", "lakes"), ("north", "rivers"),
        ("south", None), ("south", "lakes"), ("south", "rivers"),
    ]  # fmt: skip


def test_a_higher_score_comes_before_a_vaults_own_entry_of_lower_score() -> None:
    result = levels((found("alpha", None, 1.5), found("alpha", "t1", 1.6)), CUT)

    assert keys(result) == [("alpha", "t1"), ("alpha", None)]


# --- twenty listed ------------------------------------------------------------------------------


def test_twenty_five_entries_at_or_above_close_list_twenty_and_count_five() -> None:
    every = tuple(found("big", f"topic-{n:02d}", 1.0 + n / 100) for n in range(25))

    result = levels(every, CUT)

    assert (len(result.listed), result.further) == (20, 5)
    assert result.listed[0].topic == "topic-24"


def test_twenty_entries_list_all_twenty_and_count_none_further() -> None:
    result = levels(tuple(found("big", f"topic-{n:02d}", 1.5) for n in range(20)), CUT)

    assert (len(result.listed), result.further) == (20, 0)


def test_entries_below_close_are_not_counted_as_further() -> None:
    above = tuple(found("big", f"above-{n:02d}", 1.5) for n in range(21))
    below = tuple(found("big", f"below-{n:02d}", 0.5) for n in range(9))

    result = levels(above + below, CUT)

    assert (len(result.listed), result.further) == (20, 1)


# --- configured and unreadable ------------------------------------------------------------------


def test_covering_entries_past_twenty_are_counted_as_further_though_their_scores_are_low() -> None:
    covering = tuple(found("big", f"topic-{n:02d}", 0.5, share=0.7) for n in range(23))

    result = levels(covering, CUT)

    assert (len(result.listed), result.further) == (20, 3)


def test_an_entry_of_a_vault_the_configuration_no_longer_names_is_marked() -> None:
    result = levels((found("alpha", None, 3.0), found("beta", "b1", 3.0, configured=False)), CUT)

    assert [(entry.vault, entry.configured) for entry in result.listed] == [
        ("alpha", True),
        ("beta", False),
    ]


def test_an_unreadable_vaults_entry_names_its_reason_and_is_close_however_high_it_scores() -> None:
    result = levels((found("gamma", None, 50.0, share=1.0, unreadable="missing"),), CUT)

    assert result.listed == (Leveled("gamma", None, Level.CLOSE, 50.0, 1.0, True, "missing"),)


def test_an_unreadable_vaults_entry_is_never_covered_by_its_share_or_the_floor() -> None:
    result = levels(
        (found("gamma", None, 0.5, share=1.0, unique_words=12, unreadable="not_git"),), CUT
    )

    assert result.listed == ()


# --- the floor of ten unique words: the count ---------------------------------------------------


def test_ten_unique_words_cover_an_entry_whose_share_and_score_are_below_every_threshold() -> None:
    result = levels((found("alpha", "t1", 0.01, share=0.1, unique_words=10),), HIGH)

    assert result.listed == (Leveled("alpha", "t1", Level.COVERS, 0.01, 0.1, True, None),)


def test_nine_unique_words_leave_the_level_to_the_share_and_the_score() -> None:
    result = levels((found("alpha", "t1", 0.01, unique_words=9),), HIGH)

    assert result.listed == ()


def test_a_word_counts_for_the_one_text_holding_it_and_for_no_text_when_two_hold_it() -> None:
    texts = ("# t1\nquokka wombat\n", "# t2\nwombat\n", "# t3\nnothing\n")

    assert unique_word_counts("quokka wombat absent", texts) == (1, 0, 0)


def test_a_word_repeated_or_in_another_case_counts_once() -> None:
    assert unique_word_counts("Quokka quokka QUOKKA", ("# t1\nquokka\n",)) == (1,)


def test_a_word_held_inside_another_texts_longer_word_is_shared_as_the_search_matches_it() -> None:
    assert unique_word_counts("cat", ("# t1\ncat\n", "# t2\ncategory\n")) == (0, 0)


# --- the floor of ten unique words: over the search ---------------------------------------------


@pytest.mark.parametrize("thresholds", [HIGH, LOW], ids=["none-close", "all-close"])
def test_a_question_of_ten_words_each_unique_to_one_entry_is_covered_by_it(
    tmp_path: Path, thresholds: Thresholds
) -> None:
    alpha, beta = alpha_and_beta(TEN_WORDS)

    result = assessed(tmp_path, alpha, beta, question=" ".join(TEN_WORDS), thresholds=thresholds)

    assert [(e.vault, e.topic, e.level) for e in result.listed] == [("alpha", "t1", Level.COVERS)]


def test_ten_unique_words_cover_their_entry_in_a_longer_question_its_share_does_not_reach(
    tmp_path: Path,
) -> None:
    alpha, beta = alpha_and_beta(TEN_WORDS)
    question = " ".join((*TEN_WORDS, *NOWHERE_WORDS))

    result = assessed(tmp_path, alpha, beta, question=question, thresholds=HIGH)

    assert [(e.vault, e.topic, e.level) for e in result.listed] == [("alpha", "t1", Level.COVERS)]
    assert result.listed[0].share < HIGH.cover_share


def test_nine_unique_words_and_one_shared_are_not_covered_by_the_floor(tmp_path: Path) -> None:
    words = (*TEN_WORDS[:9], "sharedword")
    alpha = a_vault("alpha", a_topic("t1", covers=words), a_topic("t2", covers=("sharedword",)))
    question = " ".join((*words, *NOWHERE_WORDS))

    result = assessed(tmp_path, alpha, question=question, thresholds=HIGH)

    assert result.listed == ()


def test_a_dropped_word_only_one_entry_holds_does_not_count_towards_the_floor(
    tmp_path: Path,
) -> None:
    alpha = a_vault("alpha", a_topic("t1", covers=(*TEN_WORDS[:9], "where")))
    question = " ".join((*TEN_WORDS[:9], "where", *NOWHERE_WORDS))

    result = assessed(tmp_path, alpha, question=question, thresholds=HIGH)

    assert result.listed == ()


# --- the content words and the share ------------------------------------------------------------


def weight(pages: int, holding: int) -> float:
    return math.log(1 + (pages - holding + 0.5) / (holding + 0.5))


def test_the_content_words_are_lower_cased_each_once_in_order_without_the_dropped_words() -> None:
    question = "How does the Rigging of a SHIP (the rigging?) differ from Sails"

    assert content_words(question) == ("rigging", "ship", "sails")


def test_an_entrys_share_is_the_weight_of_the_words_it_holds_over_that_of_every_word(
    tmp_path: Path,
) -> None:
    # Five pages: alpha, t1, t2, beta and b1. "tropical" is on alpha's and t1's, "orchids" on t1's
    # alone and "nowhere0" on none.
    alpha, beta = alpha_and_beta(("orchids", "tropical"))
    once, twice, never = weight(5, 1), weight(5, 2), weight(5, 0)

    result = assessed(tmp_path, alpha, beta, question="orchids tropical nowhere0", thresholds=LOW)

    total = once + twice + never
    assert {(e.vault, e.topic): e.share for e in result.listed} == {
        ("alpha", "t1"): round((once + twice) / total, 4),
        ("alpha", None): round(twice / total, 4),
    }


def test_a_word_a_page_writes_with_a_capital_weighs_as_a_word_that_page_holds(
    tmp_path: Path,
) -> None:
    # "Orchids" and "Bromeliads" stand capitalised on t1's page alone, of five; "nowhere0" on none.
    alpha, beta = alpha_and_beta(("Orchids and Bromeliads",))
    once, never = weight(5, 1), weight(5, 0)

    result = assessed(tmp_path, alpha, beta, question="orchids bromeliads nowhere0", thresholds=LOW)

    share = round(2 * once / (2 * once + never), 4)
    assert [(e.topic, e.share) for e in result.listed] == [("t1", share)]


def test_a_share_is_rounded_before_it_is_held_to_the_cover_share(tmp_path: Path) -> None:
    # Seven pages, each of five words on three of them: t1 holds three words, t2 and t3 all five,
    # b1 the other two. Three of five equal weights are the cover share, and the quotient of their
    # floating-point sums falls just under it.
    words = ("orchids", "bromeliads", "ferns", "mosses", "lichens")
    alpha = a_vault(
        "alpha",
        a_topic("t1", covers=words[:3]),
        a_topic("t2", covers=words),
        a_topic("t3", covers=words),
    )
    beta = a_vault("beta", a_topic("b1", covers=words[3:]), a_topic("b2", covers=("rigging",)))
    each = weight(7, 3)
    assert (each + each + each) / sum([each] * 5) < 0.6

    result = assessed(tmp_path, alpha, beta, question=" ".join(words), thresholds=HIGH)

    assert {(e.topic, e.level, e.share) for e in result.listed} == {
        ("t1", Level.COVERS, 0.6),
        ("t2", Level.COVERS, 1.0),
        ("t3", Level.COVERS, 1.0),
    }


def test_a_page_that_names_no_entry_still_counts_in_a_words_weight(tmp_path: Path) -> None:
    listing = Listing.of(alpha_and_beta(("orchids",)))
    assert isinstance(listing, Listing)
    catalog = write_catalog(tmp_path / "catalog", listing)
    stray = catalog / "vaults" / "alpha" / "topics" / "stray.md"
    stray.write_text("orchids with no heading\n", encoding="utf-8")

    result = assess(catalog, stamp_of(listing), "orchids nowhere0", LOW, frozenset({"alpha"}))

    held, never = weight(6, 2), weight(6, 0)
    assert [(e.topic, e.share) for e in result.listed] == [("t1", round(held / (held + never), 4))]


def test_one_word_an_entry_holds_covers_it_whatever_its_score(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta(("orchids", "tropical"))

    result = assessed(tmp_path, alpha, beta, question="What is tropical?", thresholds=HIGH)

    assert {(e.vault, e.topic, e.level, e.share) for e in result.listed} == {
        ("alpha", None, Level.COVERS, 1.0),
        ("alpha", "t1", Level.COVERS, 1.0),
    }


def test_a_question_of_dropped_words_alone_finds_no_entry(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta(("this and that",))

    result = assessed(tmp_path, alpha, beta, question="how is it that this is so", thresholds=LOW)

    assert (result.listed, result.further) == ((), 0)


def test_dropped_words_case_and_edge_punctuation_change_no_entry_score_share_or_level(
    tmp_path: Path,
) -> None:
    alpha, beta = alpha_and_beta(("orchids", "tropical"))
    dressed = 'What is the RIGGING of "Orchids", and how is it Tropical (tropical)?'

    plain = assessed(
        tmp_path / "a", alpha, beta, question="rigging orchids tropical", thresholds=LOW
    )
    other = assessed(tmp_path / "b", alpha, beta, question=dressed, thresholds=LOW)

    assert other == plain
    assert len(plain.listed) == 3


def test_ten_words_unique_to_a_topic_cover_the_topic_and_not_its_vault(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta(TEN_WORDS)

    result = assessed(tmp_path, alpha, beta, question=" ".join(TEN_WORDS), thresholds=HIGH)

    assert ("alpha", None) not in keys(result)
    assert keys(result) == [("alpha", "t1")]


def test_words_found_only_in_what_a_vault_or_a_topic_leaves_out_never_count(
    tmp_path: Path,
) -> None:
    alpha = a_vault(
        "alpha",
        a_topic("t1", covers=("orchids",), leaves_out=TEN_WORDS[:5]),
        covers=("tropical plants",),
        leaves_out=TEN_WORDS[5:],
    )

    result = assessed(tmp_path, alpha, question=" ".join(TEN_WORDS), thresholds=LOW)

    assert (result.listed, result.further) == ((), 0)


def test_a_vault_that_could_not_be_read_is_named_with_its_reason_and_never_covers(
    tmp_path: Path,
) -> None:
    name = " ".join(TEN_WORDS)
    alpha, beta = alpha_and_beta(("orchids",))
    broken = UnreadableVault(name, folder_of(name), VaultProblem.MISSING)

    result = assessed(tmp_path, alpha, beta, broken, question=name, thresholds=LOW)

    assert [(e.vault, e.topic, e.level, e.unreadable) for e in result.listed] == [
        (name, None, Level.CLOSE, "missing")
    ]


def test_an_entry_of_a_vault_no_longer_configured_is_marked_through_the_search(
    tmp_path: Path,
) -> None:
    alpha, beta = alpha_and_beta(("orchids",))

    result = assessed(
        tmp_path, alpha, beta, question="rigging", thresholds=LOW, configured=frozenset({"alpha"})
    )

    assert [(e.vault, e.topic, e.configured) for e in result.listed] == [("beta", "b1", False)]


def test_an_uncharted_vault_holding_the_ten_words_in_its_topic_is_covered_too(
    tmp_path: Path,
) -> None:
    plain = ReadVault(
        "plain",
        folder_of("plain"),
        Uncharted("absent"),
        None,
        "c0ffee",
        (ListedTopic("notes-a", folder_of("notes-a"), None, " ".join(TEN_WORDS), (), ()),),
    )
    alpha, _ = alpha_and_beta(("orchids",))

    result = assessed(tmp_path, alpha, plain, question=" ".join(TEN_WORDS), thresholds=HIGH)

    assert keys(result) == [("plain", "notes-a")]


@pytest.mark.skipif(shutil.which("rg") is None, reason="ripgrep is not installed")
def test_the_two_engines_give_the_same_levels(tmp_path: Path) -> None:
    alpha, beta = alpha_and_beta(TEN_WORDS)
    listing = Listing.of((alpha, beta))
    assert isinstance(listing, Listing)
    catalog = write_catalog(tmp_path / "catalog", listing)
    question = " ".join((*TEN_WORDS, "rigging", "tropical"))
    names = frozenset({"alpha", "beta"})

    with_ripgrep = assess(catalog, stamp_of(listing), question, LOW, names)
    in_process = assess(catalog, stamp_of(listing), question, LOW, names, in_process=True)

    assert in_process == with_ripgrep
    assert len(with_ripgrep.listed) == 3
