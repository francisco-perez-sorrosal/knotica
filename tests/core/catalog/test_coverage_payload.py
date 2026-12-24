"""The check's answer, as the ``vault`` tool and the command line give it.

The answer is a union on ``state``: ``no_catalog`` (a machine with none, or one that cannot be
read) and ``answered``, whose fields come in the order the interface fixes. Each test builds a
machine of its own: knowledge vaults alpha and beta and a catalog whose newest commit is a build
listing them, then asks the real check, never a model. The configuration is a scratch file named
by ``KNOTICA_CONFIG``.
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from knotica.core.catalog import coverage
from knotica.core.catalog.coverage import Answered, Entry, Found, check, levels, verdict
from knotica.core.catalog.listing import (
    Chartered,
    CharterCoverage,
    ListedTopic,
    Listing,
    ReadVault,
    folder_of,
)
from knotica.core.catalog.offer import offer_payload, propose_offer
from knotica.core.catalog.render import render
from knotica.core.catalog.stamp import ReadEntry, Stamp
from knotica.core.catalog.state import CatalogRead, Freshness
from knotica.core.catalog.thresholds import THRESHOLDS, Thresholds
from knotica.core.config import ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.mcp_server import tools_dispatch_vault_catalog
from knotica.mcp_server.tools_dispatch_vault_catalog import coverage_payload

from .worlds import (
    World,
    build_commit,
    catalogued_machine,
    commit_all,
    configure,
    hand_commit,
    knowledge_vault,
    tip_of,
)

CATALOG = "knotica-catalog"
REBUILT_AT = "2026-12-03T10:00:00Z"
HAND_AT = "2026-12-04T10:00:00Z"
T1_QUESTION = " ".join(f"floorword{n}" for n in range(10))
ALPHA_QUESTION = " ".join(f"alphaword{n}" for n in range(10))
NOWHERE_QUESTION = " ".join(f"nowhereword{n}" for n in range(10))
# One word an entry holds beside two no page holds: close by its score, never covering by share.
T2_CLOSE_QUESTION = "cacti nowhereword0 nowhereword1"
ALPHA_CLOSE_QUESTION = "alpha nowhereword0 nowhereword1"
ANSWERED_FIELDS = [
    "state",
    "verdict",
    "message",
    "covered_by",
    "home",
    "nearest",
    "entries",
    "further_entries",
    "thresholds",
    "catalog",
]
NOT_ANSWERED = "It is not answered here: do not answer it from a vault as if it were covered."
SCOPE_ONE_VAULT = (
    "Call wiki_status(view='scope') to learn one vault's topics. Creating the catalog is a"
    " person's act: ask the person to run knotica vault catalog create --name NAME --path PATH."
)
ANSWER_BYTES_AT_MOST = 8 * 1024
MESSAGE_BYTES_AT_MOST = 1024


# --- the world ----------------------------------------------------------------------------------


def a_vault(name: str, commit: str, covers: str, *topics: tuple[str, str]) -> ReadVault:
    listed = tuple(
        ListedTopic(
            topic, folder_of(topic), CharterCoverage(f"About {topic}", (words,)), None, (), ()
        )
        for topic, words in sorted(topics)
    )
    charter = Chartered("subject", f"What {name} holds", (covers,), ())
    return ReadVault(name, folder_of(name), charter, None, commit, listed)


def listed(world: World) -> Listing:
    """``alpha`` and ``beta`` at their tips."""
    alpha = a_vault(
        "alpha",
        tip_of(world.vaults["alpha"]),
        ALPHA_QUESTION,
        ("t1", T1_QUESTION),
        ("t2", "cacti and succulents"),
    )
    beta = a_vault(
        "beta", tip_of(world.vaults["beta"]), "ships at sea", ("b1", "rigging and sails")
    )
    listing = Listing.of((alpha, beta))
    assert isinstance(listing, Listing), listing
    return listing


@pytest.fixture
def world(vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """A machine whose catalog's newest commit is a build listing alpha and beta at their tips."""
    made = catalogued_machine(vault_seed, tmp_path / "machine", {"alpha": {}, "beta": {}}, CATALOG)
    for path, text in render(listed(made)).items():
        (made.catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (made.catalog / path).write_text(text, encoding="utf-8")
    build_commit(made.catalog, made.stamp, REBUILT_AT)
    monkeypatch.setenv("KNOTICA_CONFIG", str(made.config))
    return made


def written(world: World) -> dict[str, bytes]:
    """Every file's bytes under the machine's folder, git's own included."""
    root = world.catalog.parent
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def refused(question: str) -> KnoticaError:
    with pytest.raises(KnoticaError) as raised:
        coverage_payload(question)
    return raised.value


# --- the three verdicts -------------------------------------------------------------------------


def test_a_covered_answer_names_the_topic_and_holds_no_report(world: World) -> None:
    answer = coverage_payload(T1_QUESTION)

    assert list(answer) == [*ANSWERED_FIELDS, "next"]
    assert answer["state"] == "answered"
    assert answer["verdict"] == "covered"
    assert answer["message"] == "t1 of alpha covers this question."
    assert (answer["covered_by"], answer["home"], answer["nearest"]) == (
        {"vault": "alpha", "topic": "t1"},
        None,
        None,
    )
    assert answer["next"] == {
        "act": "open",
        "message": "Open alpha for this question: pass vault=alpha and topic=t1 to search or query.",
    }


def test_a_covered_answer_holds_no_gap_report_and_no_wanted_key(world: World) -> None:
    answer = coverage_payload(T1_QUESTION)

    assert "gap_report" not in answer
    assert "wanted" not in answer


def test_a_vault_that_covers_with_no_topic_is_the_questions_home_with_a_report_ready(
    world: World,
) -> None:
    answer = coverage_payload(ALPHA_QUESTION)

    assert list(answer) == [*ANSWERED_FIELDS, "gap_report", "wanted", "next"]
    assert answer["verdict"] == "no_topic"
    assert (answer["covered_by"], answer["home"], answer["nearest"]) == (None, "alpha", None)
    assert answer["gap_report"] == {
        "vault": "alpha",
        "topic": None,
        "question": ALPHA_QUESTION,
        "reason": "vault coverage: alpha is its home and no topic of it covers it.",
    }
    assert (answer["wanted"], answer["next"]["act"]) == ("new_topic", "search_first")


@pytest.mark.parametrize(
    ("question", "nearest", "report", "wanted", "act"),
    [
        (T2_CLOSE_QUESTION, "alpha", ("alpha", "t2"), "none", "search_first"),
        (ALPHA_CLOSE_QUESTION, "alpha", ("alpha", None), "new_topic", "search_first"),
        (NOWHERE_QUESTION, None, (None, None), "new_topic_or_vault", "offer_new_vault"),
    ],
    ids=["topic-close", "vault-close", "nothing-close"],
)
def test_an_uncovered_question_names_the_nearest_vault_and_what_the_report_wants(
    world: World,
    question: str,
    nearest: str | None,
    report: tuple[str | None, str | None],
    wanted: str,
    act: str,
) -> None:
    answer = coverage_payload(question)

    assert list(answer) == [*ANSWERED_FIELDS, "gap_report", "wanted", "next"]
    assert answer["verdict"] == "uncovered"
    assert (answer["covered_by"], answer["home"], answer["nearest"]) == (None, None, nearest)
    assert list(answer["gap_report"]) == ["vault", "topic", "question", "reason"]
    assert (answer["gap_report"]["vault"], answer["gap_report"]["topic"]) == report
    assert answer["gap_report"]["question"] == question
    assert (answer["wanted"], answer["next"]["act"]) == (wanted, act)


@pytest.mark.parametrize("question", [ALPHA_QUESTION, T2_CLOSE_QUESTION], ids=["home", "nearest"])
def test_a_verdict_that_names_a_vault_sends_the_reader_to_search_it_first(
    world: World, question: str
) -> None:
    answer = coverage_payload(question)

    assert "not answered here" not in answer["message"]
    assert "alpha" in answer["next"]["message"]
    assert "search" in answer["next"]["message"].lower()


def test_the_reason_of_a_report_that_names_no_vault_says_none_is_close(world: World) -> None:
    answer = coverage_payload(NOWHERE_QUESTION)

    assert (
        answer["message"] == f"Nothing covers this question, and no vault is close. {NOT_ANSWERED}"
    )
    assert (
        answer["gap_report"]["reason"]
        == "vault coverage: nothing covers it, and no vault is close."
    )


# --- the entries and the thresholds -------------------------------------------------------------


def test_each_entry_holds_its_vault_topic_level_score_share_and_its_vaults_two_states(
    world: World,
) -> None:
    entries = coverage_payload(T1_QUESTION)["entries"]

    assert [list(entry) for entry in entries] == [
        ["vault", "topic", "level", "score", "share", "configured", "unread_reason"]
    ]
    (entry,) = entries
    assert (entry["vault"], entry["topic"], entry["level"], entry["configured"]) == (
        "alpha",
        "t1",
        "covers",
        True,
    )
    assert entry["unread_reason"] is None
    assert isinstance(entry["score"], float)
    assert entry["share"] == 1.0 >= THRESHOLDS.cover_share


def test_an_entry_states_the_weighted_share_of_the_questions_words_it_holds(
    world: World,
) -> None:
    (entry,) = coverage_payload(T2_CLOSE_QUESTION)["entries"]

    # Five listed pages: one holds "cacti", none holds the other two words.
    held, unheld = math.log(1 + 4.5 / 1.5), math.log(1 + 5.5 / 0.5)
    assert (entry["topic"], entry["level"]) == ("t2", "close")
    assert entry["share"] == round(held / (held + 2 * unheld), 4)


def test_a_vaults_own_entry_has_no_topic(world: World) -> None:
    (entry,) = coverage_payload("alpha")["entries"]

    assert (entry["vault"], entry["topic"], entry["level"]) == ("alpha", None, "covers")


def test_a_question_sharing_no_word_lists_no_entry_and_counts_none_further(world: World) -> None:
    answer = coverage_payload(NOWHERE_QUESTION)

    assert (answer["entries"], answer["further_entries"]) == ([], 0)


def test_the_cover_share_and_the_close_threshold_the_check_applied_are_stated(
    world: World,
) -> None:
    answer = coverage_payload(T1_QUESTION)

    assert answer["thresholds"] == {
        "cover_share": THRESHOLDS.cover_share,
        "close": THRESHOLDS.close,
    }


def test_a_vault_the_configuration_no_longer_names_is_marked_not_configured(
    world: World,
) -> None:
    configure(
        world.config, {"alpha": world.vaults["alpha"], CATALOG: world.catalog}, "alpha", CATALOG
    )

    entries = coverage_payload("rigging and sails")["entries"]

    assert [(e["vault"], e["configured"]) for e in entries] == [("beta", False)]


def test_an_entry_of_a_vault_the_build_could_not_read_states_the_builds_reason_as_plain_text(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    unread = Found(Entry("gamma", None, 2.0), 1.0, 0, True, VaultProblem.MISSING)
    thresholds = Thresholds(0.6, 0.5)
    leveled = levels((unread,), thresholds)
    read, _ = a_catalog_read(1, 0, 0)
    answered = Answered(
        verdict(leveled, "gamma"), leveled.listed, leveled.further, thresholds, CATALOG, read
    )

    (entry,) = answered_from(monkeypatch, answered)["entries"]

    assert (entry["vault"], entry["level"], entry["unread_reason"]) == ("gamma", "close", "missing")
    assert type(entry["unread_reason"]) is str


# --- the catalog's own state --------------------------------------------------------------------


def test_the_catalog_field_names_the_newest_build_and_holds_no_message_when_current(
    world: World,
) -> None:
    catalog = coverage_payload(T1_QUESTION)["catalog"]

    assert list(catalog) == [
        "name",
        "state",
        "built_at",
        "commit",
        "changed_by_hand",
        "listed_older",
        "not_listed",
        "no_longer_configured",
        "message",
    ]
    assert catalog == {
        "name": CATALOG,
        "state": "current",
        "built_at": REBUILT_AT,
        "commit": tip_of(world.catalog),
        "changed_by_hand": False,
        "listed_older": [],
        "not_listed": [],
        "no_longer_configured": [],
        "message": None,
    }


def test_a_catalog_that_is_stale_names_what_a_build_would_refresh(
    world: World, vault_seed: Path
) -> None:
    commit_all(world.vaults["alpha"], "a later commit")
    delta = knowledge_vault(vault_seed, world.catalog.parent, "delta")
    configure(
        world.config,
        {"alpha": world.vaults["alpha"], "delta": delta, CATALOG: world.catalog},
        "alpha",
        CATALOG,
    )

    catalog = coverage_payload(T1_QUESTION)["catalog"]

    assert catalog["state"] == "stale"
    assert (catalog["listed_older"], catalog["not_listed"], catalog["no_longer_configured"]) == (
        ["alpha"],
        ["delta"],
        ["beta"],
    )
    assert catalog["message"] == (
        "The catalog lists alpha at an older commit, does not list delta and lists beta, which"
        " the configuration no longer names. A build would refresh them:"
        " vault action=catalog_build mode=apply."
    )


def test_a_catalog_changed_by_hand_says_so_and_keeps_the_newest_builds_commit(
    world: World,
) -> None:
    built = tip_of(world.catalog)
    hand_commit(world.catalog, HAND_AT)

    catalog = coverage_payload(T1_QUESTION)["catalog"]

    assert (catalog["state"], catalog["changed_by_hand"], catalog["commit"]) == (
        "changed_by_hand",
        True,
        built,
    )
    assert catalog["message"] == (
        "The catalog was changed by hand since its newest build; the next build restores it."
    )


# --- the freshness message, bounded -------------------------------------------------------------


def a_catalog_read(older: int, absent: int, gone: int) -> tuple[CatalogRead, list[str]]:
    names = [f"team-vault-{n:014d}" for n in range(older + absent + gone)]
    assert {len(name) for name in names} == {25}
    lists = Freshness(
        tuple(names[:older]),
        tuple(names[older : older + absent]),
        tuple(names[older + absent :]),
    )
    stamp = Stamp(tuple(ReadEntry(n, folder_of(n), "f" * 40) for n in sorted(names[:older])))
    return CatalogRead(stamp, False, lists, REBUILT_AT, "e" * 40), names


def an_answer(read: CatalogRead, question: str = "question") -> Answered:
    found = tuple(
        Found(Entry(f"team-vault-{n % 3:014d}", f"a-topic-{n:02d}", 0.9), 0.0, 0, True, None)
        for n in range(25)
    )
    thresholds = Thresholds(0.6, 0.5)
    leveled = levels(found, thresholds)
    return Answered(
        verdict(leveled, question), leveled.listed, leveled.further, thresholds, CATALOG, read
    )


def answered_from(monkeypatch: pytest.MonkeyPatch, answered: Answered) -> dict[str, Any]:
    monkeypatch.setattr(tools_dispatch_vault_catalog, "check", lambda *_: answered)
    return coverage_payload("question")


@pytest.mark.parametrize(("older", "absent", "gone"), [(1, 0, 0), (0, 5, 0), (5, 5, 5), (2, 1, 3)])
def test_a_message_naming_at_most_five_vaults_a_list_is_the_cores_whole(
    older: int, absent: int, gone: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    read, _ = a_catalog_read(older, absent, gone)
    answered = an_answer(read)

    message = answered_from(monkeypatch, answered)["catalog"]["message"]

    assert message == answered.freshness_message


def test_a_list_past_five_names_the_first_five_and_counts_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read, names = a_catalog_read(0, 20, 0)

    message = answered_from(monkeypatch, an_answer(read))["catalog"]["message"]

    assert message == (
        f"The catalog does not list {', '.join(names[:5])} and 15 more vaults. {coverage._REFRESH}"
    )
    assert names[5] not in message


def test_the_three_lists_keep_every_name_whatever_the_message_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read, names = a_catalog_read(20, 20, 20)

    catalog = answered_from(monkeypatch, an_answer(read))["catalog"]

    assert (
        catalog["listed_older"] + catalog["not_listed"] + catalog["no_longer_configured"] == names
    )


@pytest.mark.parametrize("lists", [(20, 20, 20), (0, 60, 60), (60, 0, 0)])
def test_the_freshness_message_weighs_under_a_kilobyte_however_many_vaults_it_concerns(
    lists: tuple[int, int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    read, _ = a_catalog_read(*lists)

    message = answered_from(monkeypatch, an_answer(read))["catalog"]["message"]

    assert len(message.encode("utf-8")) < MESSAGE_BYTES_AT_MOST


def test_an_answer_with_sixty_vaults_of_twenty_five_characters_weighs_under_eight_kilobytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read, _ = a_catalog_read(20, 20, 20)
    question = ("question " * 112)[:1000]

    answer = answered_from(monkeypatch, an_answer(read, question))

    wire = json.dumps(answer, ensure_ascii=False).encode("utf-8")
    assert len(answer["entries"]) == 20 and len(wire) < ANSWER_BYTES_AT_MOST


# --- no catalog ---------------------------------------------------------------------------------


def test_with_no_catalog_registered_the_answer_says_so_offers_it_and_routes_to_one_vault(
    world: World,
) -> None:
    configure(world.config, world.vaults, default="alpha")
    configured = configured_vaults(world.config)
    assert isinstance(configured, ConfiguredVaults)
    offer = propose_offer(configured)
    assert offer is not None

    answer = coverage_payload(T1_QUESTION)

    assert list(answer) == ["state", "reason", "message", "offer", "next"]
    assert answer == {
        "state": "no_catalog",
        "reason": "not_built",
        "message": (
            "No catalog is built on this machine, so knotica cannot say which vault covers a"
            " question."
        ),
        "offer": offer_payload(offer),
        "next": {"act": "scope_one_vault", "message": SCOPE_ONE_VAULT},
    }


def test_with_no_vault_folder_to_sit_beside_the_answer_holds_no_offer(
    world: World,
) -> None:
    configure(world.config, {"alpha": None}, default="alpha")

    answer = coverage_payload(T1_QUESTION)

    assert list(answer) == ["state", "reason", "message", "next"]
    assert answer["reason"] == "not_built"


def test_a_catalog_whose_folder_is_gone_cannot_be_read_and_names_the_catalog(
    world: World,
) -> None:
    shutil.rmtree(world.catalog)

    answer = coverage_payload(T1_QUESTION)

    assert answer == {
        "state": "no_catalog",
        "reason": "unreadable",
        "catalog": CATALOG,
        "message": f"The registered catalog {CATALOG} cannot be read.",
        "next": {"act": "scope_one_vault", "message": SCOPE_ONE_VAULT},
    }


def test_an_answer_with_no_catalog_holds_no_verdict_entry_or_report(world: World) -> None:
    shutil.rmtree(world.catalog)

    answer = coverage_payload(T1_QUESTION)

    assert not {"verdict", "entries", "gap_report", "wanted", "thresholds"} & set(answer)


# --- refusals -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "rule"),
    [
        ("", "is empty"),
        ("   ", "holds only spaces"),
        ("q" * 1001, "is 1,001 characters, at most 1,000"),
    ],
    ids=["empty", "spaces", "too-long"],
)
def test_a_question_breaking_its_rule_is_refused_invalid_argument_naming_rule_and_fix(
    world: World, question: str, rule: str
) -> None:
    error = refused(question)

    assert error.code is ErrorCode.INVALID_ARGUMENT
    assert error.message == f"vault action=coverage failed because the question {rule}."
    assert "1 to 1,000 characters" in error.fix


def test_a_question_of_a_thousand_code_points_is_answered(world: World) -> None:
    assert coverage_payload("q" * 1000)["state"] == "answered"


def test_with_no_configuration_file_the_check_is_not_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KNOTICA_CONFIG", str(tmp_path / "absent.toml"))

    error = refused(T1_QUESTION)

    assert (error.code, error.not_configured_cause) == (
        ErrorCode.NOT_CONFIGURED,
        NotConfiguredCause.NO_FILE,
    )


def test_with_no_knowledge_vault_configured_the_check_is_not_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config.toml"
    configure(config, {}, default="")
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))

    error = refused(T1_QUESTION)

    assert (error.code, error.not_configured_cause) == (
        ErrorCode.NOT_CONFIGURED,
        NotConfiguredCause.NO_VAULT,
    )


# --- what the answer is -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [T1_QUESTION, ALPHA_QUESTION, T2_CLOSE_QUESTION, NOWHERE_QUESTION],
    ids=["covered", "no-topic", "uncovered-close", "uncovered-far"],
)
def test_every_answer_is_plain_json_and_the_same_on_a_second_call(
    world: World, question: str
) -> None:
    first = coverage_payload(question)

    assert json.loads(json.dumps(first)) == first
    assert coverage_payload(question) == first


@pytest.mark.parametrize("question", [T1_QUESTION, "cacti", NOWHERE_QUESTION])
def test_the_check_writes_nothing_in_any_vault_or_the_catalog(world: World, question: str) -> None:
    before = written(world)

    coverage_payload(question)

    assert written(world) == before


def test_the_payload_answers_what_the_core_check_decides(world: World) -> None:
    configured = configured_vaults(world.config)
    core = check(configured, ALPHA_QUESTION)
    assert isinstance(core, Answered)

    answer = coverage_payload(ALPHA_QUESTION)

    assert answer["message"] == core.verdict.message
    assert answer["next"] == {"act": core.verdict.next.act, "message": core.verdict.next.message}
    assert [(e["vault"], e["topic"], e["score"], e["share"]) for e in answer["entries"]] == [
        (e.vault, e.topic, e.score, e.share) for e in core.entries
    ]
