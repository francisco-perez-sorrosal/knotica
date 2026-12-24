"""The verdict, the nearest vault and the gap report ready to file.

A question is covered when a topic's entry covers it; a vault is its home when no topic covers it
and a vault's own entry does; otherwise nothing covers it, and the nearest vault is the vault of
the first listed entry when one is close. Every verdict but covered carries a ready report in the
form ``gap_report`` takes, and says that filing is a separate write on a person's go-ahead and that
creating a topic or a vault is a person's act. A verdict that names a vault says to search it first;
one that names none says that the question is not answered here.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from knotica.core.catalog.coverage import (
    NEW_TOPIC,
    NEW_TOPIC_OR_VAULT,
    NOTHING_WANTED,
    Covered,
    Entry,
    Found,
    NoTopic,
    ReadyGapReport,
    Uncovered,
    Verdict,
    assess,
    levels,
    verdict,
)
from knotica.core.catalog.listing import (
    Chartered,
    CharterCoverage,
    ListedTopic,
    Listing,
    ReadVault,
    folder_of,
)
from knotica.core.catalog.render import render
from knotica.core.catalog.stamp import stamp_of
from knotica.core.catalog.thresholds import Thresholds
from knotica.core.gap_classifier import gaps_path
from knotica.core.page import TopicNotFoundError
from knotica.core.records import parse_gaps_jsonl
from knotica.store import LocalFSStore
from support import bound
from support.vault import git_commit_count, git_status_porcelain

#: A built entry scoring this or more holds every word of the question, so it covers it.
COVERING_SCORE = 2.0
TWO = Thresholds(cover_share=0.6, close=1.0)
#: No score of a searched world is close, and only a whole share covers.
HIGH = Thresholds(cover_share=1.0, close=1000.0)
QUESTION = "how do orchids bloom"
TEN_WORDS = tuple(f"floorword{n}" for n in range(10))
ELSEWHERE = tuple(f"nowhereword{n}" for n in range(10))
ALPHA_QUESTION = " ".join(f"alphaword{n}" for n in range(10))
TEMPLATE_TOPIC = "agentic-systems"

NOT_ANSWERED_HERE = "not answered here"
SEPARATE_WRITE = "separate write"
GO_AHEAD = "go-ahead"
PERSONS_ACT = "person's act"

SEARCH_ALPHA_FIRST = (
    "Search alpha before telling the user this question is not answered: pass vault=alpha to"
    " search or query, and answer only from what its pages hold."
)
FILE_THE_READY_REPORT = (
    f"{SEARCH_ALPHA_FIRST} If they do not answer it, tell the user so and offer the ready gap"
    " report. File it with gap_report, passing its four fields, only on the user's go-ahead:"
    " filing is a separate write. Creating a topic or a vault is a person's act."
)
ASK_FOR_A_TOPIC = (
    f"{SEARCH_ALPHA_FIRST} If they do not answer it, tell the user so, offer the ready gap report"
    " and say that a new topic in alpha is wanted. Creating a topic or a vault is a person's act;"
    " once the person names an existing topic or creates one, file the report with gap_report, a"
    " separate write, on their go-ahead."
)
ASK_FOR_A_TOPIC_OR_VAULT = (
    "Tell the user this question is not answered here: nothing knotica holds covers it, and a new"
    " topic or a new vault is wanted. Creating either is a person's act. Nothing can be filed"
    " until a person names a topic; filing then is a separate write with gap_report, on their"
    " go-ahead."
)


# --- builders -----------------------------------------------------------------------------------


def share_at(score: float) -> float:
    return 1.0 if score >= COVERING_SCORE else 0.0


def at(vault: str, topic: str | None, score: float, *, unique_words: int = 0) -> Found:
    return Found(Entry(vault, topic, score), share_at(score), unique_words, True, None)


def verdict_of(*found: Found, thresholds: Thresholds = TWO, question: str = QUESTION) -> Verdict:
    return verdict(levels(found, thresholds), question)


def report_of(answer: Verdict) -> ReadyGapReport:
    assert isinstance(answer, NoTopic | Uncovered), answer
    return answer.report


def a_vault(name: str, covers: tuple[str, ...], *topics: tuple[str, tuple[str, ...]]) -> ReadVault:
    listed = tuple(
        ListedTopic(topic, folder_of(topic), CharterCoverage(f"About {topic}", words), None, (), ())
        for topic, words in topics
    )
    charter = Chartered("subject", f"What {name} holds", covers, ())
    return ReadVault(name, folder_of(name), charter, None, "c0ffee", listed)


def asked(tmp_path: Path, question: str) -> Verdict:
    alpha = a_vault(
        "alpha",
        (ALPHA_QUESTION,),
        ("t1", (" ".join(TEN_WORDS),)),
        ("t2", ("cacti and succulents",)),
    )
    beta = a_vault("beta", ("ships at sea",), ("b1", ("rigging and sails",)))
    listing = Listing.of((alpha, beta))
    assert isinstance(listing, Listing)
    catalog = tmp_path / "catalog"
    for path, text in render(listing).items():
        (catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (catalog / path).write_text(text, encoding="utf-8")
    names = frozenset({"alpha", "beta"})
    return verdict(assess(catalog, stamp_of(listing), question, HIGH, names), question)


# --- the three rows of the rule, over the search ------------------------------------------------


def test_words_in_no_coverage_text_are_covered_by_nothing_with_no_nearest_vault(
    tmp_path: Path,
) -> None:
    question = " ".join(ELSEWHERE)

    answer = asked(tmp_path, question)

    assert answer == Uncovered(
        None,
        ReadyGapReport(
            None, None, question, "vault coverage: nothing covers it, and no vault is close."
        ),
    )
    assert report_of(answer).wanted is NEW_TOPIC_OR_VAULT


def test_ten_words_found_only_in_a_topics_covers_are_covered_by_that_topic(
    tmp_path: Path,
) -> None:
    assert asked(tmp_path, " ".join(TEN_WORDS)) == Covered("alpha", "t1")


def test_ten_words_found_only_in_a_vaults_own_covers_make_it_their_home(tmp_path: Path) -> None:
    question = ALPHA_QUESTION

    answer = asked(tmp_path, question)

    assert answer == NoTopic(
        "alpha",
        ReadyGapReport(
            "alpha",
            None,
            question,
            "vault coverage: alpha is its home and no topic of it covers it.",
        ),
    )
    assert report_of(answer).wanted is NEW_TOPIC


# --- covered ------------------------------------------------------------------------------------


def test_covered_names_the_first_covering_topic_even_below_a_covering_vault() -> None:
    answer = verdict_of(at("alpha", None, 9.0), at("beta", "b1", 3.0), at("alpha", "t1", 2.5))

    assert answer == Covered("beta", "b1")


def test_a_topic_covered_by_the_floor_alone_makes_the_question_covered() -> None:
    answer = verdict_of(at("alpha", None, 1.5), at("beta", "b1", 0.01, unique_words=10))

    assert answer == Covered("beta", "b1")


def test_covered_offers_no_report_and_its_next_act_opens_the_topic() -> None:
    answer = Covered("alpha", "t1")

    assert not hasattr(answer, "report")
    assert (answer.next.act, answer.next.message) == (
        "open",
        "Open alpha for this question: pass vault=alpha and topic=t1 to search or query.",
    )
    assert answer.message == "t1 of alpha covers this question."


# --- a vault is its home ------------------------------------------------------------------------


def test_the_home_is_the_vault_of_the_first_covering_vault_entry() -> None:
    answer = verdict_of(at("alpha", None, 1.5), at("beta", None, 3.0), at("gamma", None, 2.5))

    assert isinstance(answer, NoTopic) and answer.home == "beta"


def test_the_home_report_names_the_homes_first_listed_close_topic() -> None:
    answer = verdict_of(
        at("alpha", None, 3.0),
        at("beta", "b1", 1.9),
        at("alpha", "t2", 1.2),
        at("alpha", "t1", 1.1),
    )

    report = report_of(answer)
    assert (report.vault, report.topic, report.wanted) == ("alpha", "t2", NOTHING_WANTED)
    assert answer.next.act == "search_first"


def test_the_home_report_names_no_topic_when_only_another_vaults_topic_is_close() -> None:
    answer = verdict_of(at("alpha", None, 3.0), at("beta", "b1", 1.9))

    report = report_of(answer)
    assert (report.vault, report.topic, report.wanted) == ("alpha", None, NEW_TOPIC)
    assert answer.next.act == "search_first"
    assert "a new topic in alpha is wanted" in answer.next.message


def test_the_home_verdict_says_what_holds_and_to_search_the_home_first() -> None:
    answer = verdict_of(at("alpha", None, 3.0))

    assert answer.message == (
        "alpha is this question's home, and none of its topics covers it. Search alpha first."
    )


# --- nothing covers it --------------------------------------------------------------------------


def test_the_nearest_vault_is_the_vault_of_the_first_listed_close_entry() -> None:
    answer = verdict_of(at("beta", "b1", 1.2), at("alpha", None, 1.9), at("alpha", "t1", 1.0))

    assert isinstance(answer, Uncovered) and answer.nearest == "alpha"
    report = report_of(answer)
    assert (report.vault, report.topic, report.wanted) == ("alpha", "t1", NOTHING_WANTED)
    assert report.reason == "vault coverage: nothing covers it; the nearest vault is alpha."


def test_the_nearest_vaults_report_names_no_topic_when_none_of_its_topics_is_close() -> None:
    answer = verdict_of(at("alpha", None, 1.9), at("beta", "b1", 1.2))

    report = report_of(answer)
    assert (report.vault, report.topic, report.wanted) == ("alpha", None, NEW_TOPIC)


def test_with_nothing_close_there_is_no_nearest_vault_and_a_new_topic_or_vault_is_wanted() -> None:
    answer = verdict_of(at("alpha", "t1", 0.5))

    assert answer == Uncovered(
        None,
        ReadyGapReport(
            None, None, QUESTION, "vault coverage: nothing covers it, and no vault is close."
        ),
    )
    assert answer.next.act == "offer_new_vault"


@pytest.mark.parametrize(
    ("found", "message"),
    [
        (
            (at("alpha", "t1", 1.5),),
            "Nothing covers this question. The nearest vault is alpha. Search alpha first.",
        ),
        (
            (),
            "Nothing covers this question, and no vault is close. It is not answered here: do not"
            " answer it from a vault as if it were covered.",
        ),
    ],
    ids=["near", "none-close"],
)
def test_the_uncovered_message_names_the_nearest_vault_or_that_none_is_close(
    found: tuple[Found, ...], message: str
) -> None:
    answer = verdict_of(*found)

    assert answer.message == message


def _generated(seed: int) -> tuple[Found, ...]:
    """Between one and eight close entries over three vaults, each vault's entry or a topic."""
    draw = random.Random(seed)
    picks = {
        (draw.choice(("alpha", "beta", "gamma")), draw.choice((None, "t1", "t2", "t3"))): round(
            draw.uniform(1.0, 1.99), 2
        )
        for _ in range(draw.randint(1, 8))
    }
    return tuple(at(vault, topic, score) for (vault, topic), score in picks.items())


@pytest.mark.parametrize("seed", range(20))
def test_every_uncovered_verdict_names_the_first_entrys_vault_and_its_first_listed_topic(
    seed: int,
) -> None:
    found = _generated(seed)
    listed = levels(found, TWO).listed
    first = listed[0].vault
    expected_topic = next((e.topic for e in listed if e.vault == first and e.topic), None)

    answer = verdict_of(*found)

    assert isinstance(answer, Uncovered)
    assert (answer.nearest, answer.report.vault, answer.report.topic) == (
        first,
        first,
        expected_topic,
    )


# --- the ready report ---------------------------------------------------------------------------


def test_a_ready_report_cannot_name_a_topic_and_no_vault() -> None:
    with pytest.raises(ValueError, match="names a topic"):
        ReadyGapReport(None, "t1", QUESTION, "vault coverage: nothing covers it.")


@pytest.mark.parametrize(
    ("vault", "topic", "wanted"),
    [("alpha", "t1", NOTHING_WANTED), ("alpha", None, NEW_TOPIC), (None, None, NEW_TOPIC_OR_VAULT)],
)
def test_what_a_ready_report_wants_follows_from_what_it_names(
    vault: str | None, topic: str | None, wanted: object
) -> None:
    assert ReadyGapReport(vault, topic, QUESTION, "reason").wanted is wanted


def test_the_three_wants_are_spelled_as_the_answer_spells_them() -> None:
    assert [want.word for want in (NOTHING_WANTED, NEW_TOPIC, NEW_TOPIC_OR_VAULT)] == [
        "none",
        "new_topic",
        "new_topic_or_vault",
    ]


def test_the_question_is_carried_verbatim() -> None:
    question = "  Where is it, really?  "

    assert report_of(verdict_of(question=question)).question == question


NOT_COVERED = {
    "home-with-topic": (at("alpha", None, 3.0), at("alpha", "t1", 1.5)),
    "home-no-topic": (at("alpha", None, 3.0),),
    "near-topic": (at("alpha", "t1", 1.5),),
    "near-vault": (at("alpha", None, 1.5),),
    "none-close": (),
}


@pytest.mark.parametrize(
    ("case", "named", "act", "message"),
    [
        ("home-with-topic", ("alpha", "t1"), "search_first", FILE_THE_READY_REPORT),
        ("home-no-topic", ("alpha", None), "search_first", ASK_FOR_A_TOPIC),
        ("near-topic", ("alpha", "t1"), "search_first", FILE_THE_READY_REPORT),
        ("near-vault", ("alpha", None), "search_first", ASK_FOR_A_TOPIC),
        ("none-close", (None, None), "offer_new_vault", ASK_FOR_A_TOPIC_OR_VAULT),
    ],
)
def test_a_named_vault_is_searched_first_and_with_none_the_reports_own_act_stands(
    case: str, named: tuple[str | None, str | None], act: str, message: str
) -> None:
    answer = verdict_of(*NOT_COVERED[case])

    report = report_of(answer)
    assert (report.vault, report.topic, report.question) == (*named, QUESTION)
    assert (answer.next.act, answer.next.message) == (act, message)


@pytest.mark.parametrize("case", NOT_COVERED)
def test_every_verdict_but_covered_says_the_two_things_a_person_must_know(case: str) -> None:
    message = verdict_of(*NOT_COVERED[case]).next.message

    assert SEPARATE_WRITE in message and GO_AHEAD in message
    assert PERSONS_ACT in message


@pytest.mark.parametrize("case", NOT_COVERED)
def test_a_verdict_says_the_question_is_not_answered_here_only_when_it_names_no_vault(
    case: str,
) -> None:
    answer = verdict_of(*NOT_COVERED[case])

    names_none = report_of(answer).vault is None
    assert (NOT_ANSWERED_HERE in answer.message) is names_none
    assert (NOT_ANSWERED_HERE in answer.next.message) is names_none


# --- filing through the landed operation --------------------------------------------------------


def _gaps(store: LocalFSStore, topic: str) -> list[object]:
    path = gaps_path(topic)
    return list(parse_gaps_jsonl(store.read_text(path))) if store.exists(path) else []


def test_filing_a_ready_report_files_one_open_reported_gap_in_one_commit(
    template_vault: Path,
) -> None:
    answer = verdict_of(at("kb", None, 1.5), at("kb", TEMPLATE_TOPIC, 1.2))
    report = report_of(answer)
    assert report.topic == TEMPLATE_TOPIC
    store = LocalFSStore(template_vault)
    commits = git_commit_count(template_vault)

    bound.report_gap(store, template_vault, report.topic, report.question, reason=report.reason)

    gaps = parse_gaps_jsonl(store.read_text(gaps_path(TEMPLATE_TOPIC)))
    assert [(g.status, g.origin, g.question) for g in gaps] == [("open", "reported", QUESTION)]
    assert git_commit_count(template_vault) == commits + 1


def test_a_report_naming_no_topic_is_refused_and_no_topic_is_created(template_vault: Path) -> None:
    report = report_of(verdict_of(at("kb", None, 1.5)))
    assert report.topic is None
    store = LocalFSStore(template_vault)
    commits = git_commit_count(template_vault)

    with pytest.raises(TopicNotFoundError):
        bound.report_gap(store, template_vault, "no-such-topic", report.question)

    assert git_commit_count(template_vault) == commits
    assert not (template_vault / "no-such-topic").exists()
    assert git_status_porcelain(template_vault) == ""


def test_asking_leaves_every_vaults_gap_records_as_they_were(
    template_vault: Path, tmp_path: Path
) -> None:
    store = LocalFSStore(template_vault)
    before = (_gaps(store, TEMPLATE_TOPIC), git_commit_count(template_vault))

    asked(tmp_path, " ".join(ELSEWHERE))
    asked(tmp_path / "again", ALPHA_QUESTION)

    assert (_gaps(store, TEMPLATE_TOPIC), git_commit_count(template_vault)) == before
    assert git_status_porcelain(template_vault) == ""


# --- a vault the build could not read -----------------------------------------------------------

UNREAD_REASON = "missing"


def unread(vault: str, score: float, *, unique_words: int = 0) -> Found:
    """The entry of a vault the build could not read: its own, never a topic's."""
    return Found(Entry(vault, None, score), share_at(score), unique_words, True, UNREAD_REASON)


def test_an_unread_vault_listed_first_is_passed_over_for_the_nearest_vault_and_its_report() -> None:
    found = (unread("gone", 1.9), at("beta", "b1", 1.5))

    answer = verdict_of(*found)

    assert isinstance(answer, Uncovered) and answer.nearest == "beta"
    report = report_of(answer)
    assert (report.vault, report.topic, report.wanted) == ("beta", "b1", NOTHING_WANTED)
    assert report.reason == "vault coverage: nothing covers it; the nearest vault is beta."
    assert [(e.vault, e.topic, e.unreadable) for e in levels(found, TWO).listed] == [
        ("gone", None, UNREAD_REASON),
        ("beta", "b1", None),
    ]


def test_with_only_unread_vaults_close_there_is_no_nearest_vault_and_the_report_names_none() -> (
    None
):
    answer = verdict_of(unread("gone", 1.9), unread("lost", 1.2))

    assert isinstance(answer, Uncovered) and answer.nearest is None
    assert answer.report == ReadyGapReport(
        None, None, QUESTION, "vault coverage: nothing covers it, and no vault is close."
    )
    assert answer.report.wanted is NEW_TOPIC_OR_VAULT
    assert answer.next.act == "offer_new_vault"


def test_an_unread_vault_scoring_past_cover_with_ten_unique_words_is_never_a_home() -> None:
    answer = verdict_of(unread("gone", 9.0, unique_words=12), at("beta", "b1", 1.5))

    assert isinstance(answer, Uncovered) and answer.nearest == "beta"


@pytest.mark.parametrize(
    ("found", "message"),
    [
        (
            (unread("gone", 1.9), at("beta", "b1", 1.5)),
            "Nothing covers this question. The nearest vault is beta; gone, which is nearer,"
            " could not be read. Search beta first.",
        ),
        (
            (unread("gone", 1.9),),
            "Nothing covers this question, and no vault is close but gone, which could not be"
            " read. It is not answered here: do not answer it from a vault as if it were covered.",
        ),
    ],
    ids=["a-read-vault-further", "only-unread-close"],
)
def test_the_uncovered_message_names_the_nearer_vault_that_could_not_be_read(
    found: tuple[Found, ...], message: str
) -> None:
    answer = verdict_of(*found)

    assert answer.message == message


def _generated_with_unread(seed: int) -> tuple[Found, ...]:
    """Close entries over three read vaults, mixed with up to three unread vaults' own entries."""
    draw = random.Random(seed)
    holes = tuple(
        unread(name, round(draw.uniform(1.0, 1.99), 2))
        for name in draw.sample(("delta", "eta", "zed"), draw.randint(1, 3))
    )
    return (*_generated(seed), *holes)


@pytest.mark.parametrize("seed", range(20))
def test_no_uncovered_verdict_names_an_unread_vault_as_nearest_or_as_its_reports_vault(
    seed: int,
) -> None:
    found = _generated_with_unread(seed)
    listed = levels(found, TWO).listed
    read = [e.vault for e in listed if e.unreadable is None]

    answer = verdict_of(*found)

    assert isinstance(answer, Uncovered)
    assert answer.nearest == answer.report.vault == (read[0] if read else None)


def test_a_report_passing_over_an_unread_vault_files_into_the_read_vaults_topic(
    template_vault: Path,
) -> None:
    report = report_of(verdict_of(unread("gone", 1.9), at("kb", TEMPLATE_TOPIC, 1.2)))
    assert (report.vault, report.topic) == ("kb", TEMPLATE_TOPIC)
    store = LocalFSStore(template_vault)
    commits = git_commit_count(template_vault)

    bound.report_gap(store, template_vault, report.topic, report.question, reason=report.reason)

    gaps = parse_gaps_jsonl(store.read_text(gaps_path(TEMPLATE_TOPIC)))
    assert [(g.status, g.origin, g.question) for g in gaps] == [("open", "reported", QUESTION)]
    assert git_commit_count(template_vault) == commits + 1
