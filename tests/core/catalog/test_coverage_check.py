"""The check: its arguments, a catalog that is absent or cannot be read, and how current it is.

``check`` refuses a question that breaks its rule and a machine with no knowledge vault; with no
catalog registered, or one that cannot be read, it answers that there is no catalog and never
refuses; otherwise it answers from the catalog as it stands and says how current that catalog is.
It reads each knowledge vault's tip and nothing else of it, writes nothing and asks no model.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from knotica.core.catalog.coverage import (
    Answered,
    CannotBeRead,
    Covered,
    Entry,
    Found,
    NoneBuilt,
    NoTopic,
    Uncovered,
    check,
    levels,
    verdict,
)
from knotica.core.catalog.listing import (
    Chartered,
    CharterCoverage,
    ListedTopic,
    Listing,
    ReadVault,
    UnreadableVault,
    folder_of,
)
from knotica.core.catalog.offer import offer_payload, propose_offer
from knotica.core.catalog.render import render
from knotica.core.catalog.stamp import STAMP_PATH, ReadEntry, Stamp, stamp_of
from knotica.core.catalog.state import CatalogProblem, CatalogRead, CatalogState, Freshness
from knotica.core.catalog.thresholds import THRESHOLDS, Thresholds
from knotica.core.config import ConfigProblem, ConfiguredVaults, VaultProblem, configured_vaults
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage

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
T1_WORDS = tuple(f"floorword{n}" for n in range(10))
ALPHA_WORDS = tuple(f"alphaword{n}" for n in range(10))
NOWHERE_WORDS = tuple(f"nowhereword{n}" for n in range(10))
T1_QUESTION = " ".join(T1_WORDS)
ALPHA_QUESTION = " ".join(ALPHA_WORDS)
NOWHERE_QUESTION = " ".join(NOWHERE_WORDS)
QUESTION_FIX = "1 to 1,000 characters"
#: What the answer may weigh at the bounds, as its projection on the wire.
ANSWER_BYTES_AT_MOST = 8 * 1024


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


def listed(world: World, *, alpha_topics: int = 0) -> Listing:
    """``alpha`` and ``beta`` at their tips; alpha has ``alpha_topics`` more, each with a word."""
    many = tuple((f"many{n:02d}", f"manyword{n:02d} and more") for n in range(alpha_topics))
    alpha = a_vault(
        "alpha",
        tip_of(world.vaults["alpha"]),
        ALPHA_QUESTION,
        ("t1", T1_QUESTION),
        ("t2", "cacti and succulents"),
        *many,
    )
    beta = a_vault(
        "beta", tip_of(world.vaults["beta"]), "ships at sea", ("b1", "rigging and sails")
    )
    listing = Listing.of((alpha, beta))
    assert isinstance(listing, Listing), listing
    return listing


def built(seed: Path, root: Path, *, alpha_topics: int = 0) -> World:
    """A machine whose catalog's newest commit is a build listing alpha and beta at their tips."""
    world = catalogued_machine(seed, root, {"alpha": {}, "beta": {}}, CATALOG)
    for path, text in render(listed(world, alpha_topics=alpha_topics)).items():
        (world.catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (world.catalog / path).write_text(text, encoding="utf-8")
    build_commit(world.catalog, world.stamp, REBUILT_AT)
    return world


@pytest.fixture
def world(vault_seed: Path, tmp_path: Path) -> World:
    return built(vault_seed, tmp_path / "machine")


def configured(world: World) -> ConfiguredVaults:
    found = configured_vaults(world.config)
    assert isinstance(found, ConfiguredVaults), found
    return found


def answered(world: World, question: str) -> Answered:
    answer = check(configured(world), question)
    assert isinstance(answer, Answered), answer
    return answer


def footprint(*folders: Path) -> dict[str, str]:
    """Every file under ``folders``, its git folder included, by path and the hash of its bytes."""
    return {
        str(path): hashlib.sha256(path.read_bytes()).hexdigest()
        for folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def every_folder(world: World) -> tuple[Path, ...]:
    return (*world.vaults.values(), world.catalog)


def refused(configured: ConfiguredVaults | ConfigProblem, question: str) -> KnoticaError:
    with pytest.raises(KnoticaError) as raised:
        check(configured, question)
    return raised.value


# --- the question's rules -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "rule"),
    [
        ("", "is empty"),
        ("   ", "holds only spaces"),
        (" \t\n ", "holds only spaces"),
        ("q" * 1001, "is 1,001 characters, at most 1,000"),
        ("\U0001f600" * 1001, "is 1,001 characters, at most 1,000"),
    ],
    ids=["empty", "spaces", "white-space", "1001-letters", "1001-code-points"],
)
def test_a_question_breaking_its_rule_is_refused_naming_the_rule_and_its_fix(
    world: World, question: str, rule: str
) -> None:
    error = refused(configured(world), question)

    assert error.code is ErrorCode.INVALID_ARGUMENT
    assert error.message == f"vault action=coverage failed because the question {rule}."
    assert QUESTION_FIX in error.fix


@pytest.mark.parametrize("question", ["q" * 1000, "\U0001f600" * 1000], ids=["letters", "emoji"])
def test_a_question_of_a_thousand_code_points_is_answered(world: World, question: str) -> None:
    assert isinstance(check(configured(world), question), Answered)


def test_the_question_rules_are_applied_before_anything_is_read(tmp_path: Path) -> None:
    nothing = configured_vaults(tmp_path / "absent.toml")

    assert refused(nothing, "").code is ErrorCode.INVALID_ARGUMENT


def test_a_question_holding_a_nul_character_is_answered_without_a_child_process(
    world: World,
) -> None:
    answer = answered(world, f"{T1_QUESTION} odd\x00word")

    assert answer.verdict == Covered("alpha", "t1")


# --- no vault configured ------------------------------------------------------------------------


def test_with_no_configuration_file_the_check_refuses_not_configured_with_its_cause(
    tmp_path: Path,
) -> None:
    error = refused(configured_vaults(tmp_path / "absent.toml"), T1_QUESTION)

    assert (error.code, error.not_configured_cause) == (
        ErrorCode.NOT_CONFIGURED,
        NotConfiguredCause.NO_FILE,
    )


def test_with_a_configuration_naming_no_vault_the_check_refuses_not_configured(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config.toml"
    configure(config, {}, default="")

    error = refused(configured_vaults(config), T1_QUESTION)

    assert (error.code, error.not_configured_cause) == (
        ErrorCode.NOT_CONFIGURED,
        NotConfiguredCause.NO_VAULT,
    )


def test_with_only_the_catalog_configured_there_is_no_vault_to_check(world: World) -> None:
    configure(world.config, {CATALOG: world.catalog}, default="", catalog=CATALOG)

    error = refused(configured(world), T1_QUESTION)

    assert (error.code, error.not_configured_cause) == (
        ErrorCode.NOT_CONFIGURED,
        NotConfiguredCause.NO_VAULT,
    )


# --- no catalog, or one that cannot be read -----------------------------------------------------


def test_with_no_catalog_registered_the_check_answers_the_builds_offer_and_no_verdict(
    world: World,
) -> None:
    configure(world.config, world.vaults, default="alpha")
    vaults = configured(world)
    offer = propose_offer(vaults)
    assert offer is not None

    answer = check(vaults, T1_QUESTION)

    assert answer == NoneBuilt(offer)
    assert (answer.reason, offer_payload(answer.offer)) == ("not_built", offer_payload(offer))
    assert not hasattr(answer, "verdict") and not hasattr(answer, "entries")


def test_with_no_catalog_and_no_vault_folder_to_sit_beside_the_offer_is_absent(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config.toml"
    configure(config, {"alpha": None}, default="alpha")

    assert check(configured_vaults(config), T1_QUESTION) == NoneBuilt(None)


def test_with_the_registered_folder_removed_the_catalog_cannot_be_read(world: World) -> None:
    shutil.rmtree(world.catalog)

    answer = check(configured(world), T1_QUESTION)

    assert answer == CannotBeRead(CATALOG, VaultProblem.MISSING)
    assert answer.reason == "unreadable"


def _stamp_replaced(world: World, text: str) -> None:
    (world.catalog / STAMP_PATH).write_text(text, encoding="utf-8")
    commit_all(world.catalog, "the stamp, by hand")


@pytest.mark.parametrize(
    ("stamp", "problem"),
    [
        ("{not json", CatalogProblem.STAMP_UNREADABLE),
        (json.dumps({"schema_version": 1, "layout": 2, "vaults": []}), CatalogProblem.NEWER_STAMP),
        (json.dumps({"schema_version": 2, "layout": 1, "vaults": []}), CatalogProblem.NEWER_STAMP),
    ],
    ids=["malformed", "newer-layout", "newer-version"],
)
def test_a_stamp_that_cannot_be_read_or_is_newer_makes_the_catalog_unreadable(
    world: World, stamp: str, problem: CatalogProblem
) -> None:
    _stamp_replaced(world, stamp)

    assert check(configured(world), T1_QUESTION) == CannotBeRead(CATALOG, problem)


def test_a_registered_folder_whose_tip_holds_no_stamp_cannot_be_read(world: World) -> None:
    (world.catalog / STAMP_PATH).unlink()
    commit_all(world.catalog, "the stamp removed, by hand")

    assert check(configured(world), T1_QUESTION) == CannotBeRead(CATALOG, CatalogProblem.NO_STAMP)


# --- answered from the catalog as it stands -----------------------------------------------------


@pytest.mark.parametrize(
    ("question", "kind"),
    [(T1_QUESTION, Covered), (ALPHA_QUESTION, NoTopic), (NOWHERE_QUESTION, Uncovered)],
    ids=["covered", "home", "nothing"],
)
def test_a_current_catalog_answers_the_verdict_with_nothing_to_refresh(
    world: World, question: str, kind: type
) -> None:
    answer = answered(world, question)

    assert isinstance(answer.verdict, kind), answer.verdict
    assert answer.freshness.state is CatalogState.CURRENT
    assert answer.freshness_message is None


def test_a_question_only_t1_covers_is_covered_by_t1_of_alpha(world: World) -> None:
    assert answered(world, T1_QUESTION).verdict == Covered("alpha", "t1")


def test_the_answer_states_the_thresholds_it_applied(world: World) -> None:
    assert answered(world, T1_QUESTION).thresholds == THRESHOLDS


def test_a_question_of_dropped_words_alone_is_covered_by_nothing_with_no_nearest_vault(
    world: World,
) -> None:
    answer = answered(world, "how is it that this is so")

    assert (answer.entries, answer.further) == ((), 0)
    assert isinstance(answer.verdict, Uncovered) and answer.verdict.nearest is None


def test_dropped_words_case_and_edge_punctuation_leave_the_answers_entries_and_verdict(
    world: World,
) -> None:
    plain = answered(world, "rigging sails cacti")
    dressed = answered(world, "What is the RIGGING of 'Sails', and how is it with cacti?")

    assert plain.entries
    assert (dressed.entries, dressed.verdict.message) == (plain.entries, plain.verdict.message)


def test_the_answer_names_the_catalog_and_its_newest_build(world: World) -> None:
    answer = answered(world, T1_QUESTION)

    assert (answer.catalog, answer.freshness.built_commit) == (CATALOG, tip_of(world.catalog))
    assert answer.freshness.built_at == REBUILT_AT


def test_more_than_twenty_entries_list_twenty_and_count_the_rest(
    vault_seed: Path, tmp_path: Path
) -> None:
    world = built(vault_seed, tmp_path / "machine", alpha_topics=25)

    answer = answered(world, " ".join(f"manyword{n:02d}" for n in range(25)))

    assert (len(answer.entries), answer.further) == (20, 5)


def test_after_a_commit_an_added_vault_and_a_removed_one_the_answer_is_as_built_and_says_so(
    world: World, vault_seed: Path
) -> None:
    question = f"{T1_QUESTION} rigging sails"
    before = answered(world, question)
    (world.vaults["alpha"] / "later.md").write_text("# Later\n", encoding="utf-8")
    commit_all(world.vaults["alpha"], "a page, later")
    delta = knowledge_vault(vault_seed, world.catalog.parent, "delta")
    configure(
        world.config,
        {"alpha": world.vaults["alpha"], "delta": delta, CATALOG: world.catalog},
        default="alpha",
        catalog=CATALOG,
    )

    after = answered(world, question)

    def scored(answer: Answered) -> list[tuple[str, str | None, str, float, float]]:
        return [(e.vault, e.topic, e.level, e.score, e.share) for e in answer.entries]

    assert scored(after) == scored(before)
    assert {e.vault for e in after.entries if not e.configured} == {"beta"}
    lists = after.freshness.freshness
    assert (lists.listed_older, lists.not_listed, lists.no_longer_configured) == (
        ("alpha",),
        ("delta",),
        ("beta",),
    )
    assert after.freshness.state is CatalogState.STALE
    assert after.freshness_message == (
        "The catalog lists alpha at an older commit, does not list delta and lists beta, which"
        " the configuration no longer names. A build would refresh them:"
        " vault action=catalog_build mode=apply."
    )


def test_the_vaults_a_build_would_refresh_are_named_in_name_order(
    world: World, vault_seed: Path
) -> None:
    added = {
        name: knowledge_vault(vault_seed, world.catalog.parent, name) for name in ("zed", "eta")
    }
    configure(
        world.config, {**world.vaults, **added, CATALOG: world.catalog}, "alpha", catalog=CATALOG
    )

    answer = answered(world, T1_QUESTION)

    assert answer.freshness.freshness.not_listed == ("eta", "zed")
    assert answer.freshness_message is not None
    assert "does not list eta and zed." in answer.freshness_message


def test_a_catalog_changed_by_hand_is_answered_as_it_is_and_says_so(world: World) -> None:
    before = answered(world, T1_QUESTION)
    hand_commit(world.catalog, HAND_AT)

    answer = answered(world, T1_QUESTION)

    assert (answer.verdict, answer.entries) == (before.verdict, before.entries)
    assert answer.freshness.state is CatalogState.CHANGED_BY_HAND
    assert answer.freshness_message == (
        "The catalog was changed by hand since its newest build; the next build restores it."
    )


# --- vaults the build could not read -----------------------------------------------------------

#: Configured vaults whose folders are missing, so the build lists each as a hole with its name
#: alone: ``rigging`` shares a word with beta's ``b1``, ``wrecks`` shares none.
HOLES = ("rigging", "wrecks")


def built_with_holes(seed: Path, root: Path) -> World:
    """``built``'s machine, its newest build also listing the ``HOLES``, which it could not read."""
    world = catalogued_machine(seed, root, {"alpha": {}, "beta": {}}, CATALOG)
    holes = tuple(UnreadableVault(n, folder_of(n), VaultProblem.MISSING) for n in HOLES)
    listing = Listing.of((*listed(world).vaults, *holes))
    assert isinstance(listing, Listing), listing
    for path, text in render(listing).items():
        (world.catalog / path).parent.mkdir(parents=True, exist_ok=True)
        (world.catalog / path).write_text(text, encoding="utf-8")
    build_commit(world.catalog, stamp_of(listing), REBUILT_AT)
    missing = {name: root / name for name in HOLES}
    configure(world.config, {**world.vaults, **missing, CATALOG: world.catalog}, "alpha", CATALOG)
    return world


def test_an_unread_vault_nearest_the_question_is_listed_and_passed_over_for_a_read_one(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Alone, "rigging" is the whole of the question and b1 covers it; two words no page holds
    # take its share below the cut, and a lower close threshold leaves both entries close.
    monkeypatch.setattr("knotica.core.catalog.coverage.THRESHOLDS", Thresholds(0.6, 1.0))
    question = f"rigging {NOWHERE_WORDS[0]} {NOWHERE_WORDS[1]}"

    answer = answered(built_with_holes(vault_seed, tmp_path / "machine"), question)

    assert [(e.vault, e.topic, e.unreadable) for e in answer.entries] == [
        ("rigging", None, VaultProblem.MISSING),
        ("beta", "b1", None),
    ]
    assert isinstance(answer.verdict, Uncovered) and answer.verdict.nearest == "beta"
    assert (answer.verdict.report.vault, answer.verdict.report.topic) == ("beta", "b1")
    assert "rigging, which is nearer, could not be read" in answer.verdict.message


def test_a_question_only_an_unread_vault_is_close_to_has_no_nearest_vault(
    vault_seed: Path, tmp_path: Path
) -> None:
    answer = answered(built_with_holes(vault_seed, tmp_path / "machine"), "wrecks")

    assert [(e.vault, e.unreadable) for e in answer.entries] == [("wrecks", VaultProblem.MISSING)]
    assert isinstance(answer.verdict, Uncovered) and answer.verdict.nearest is None
    assert (answer.verdict.report.vault, answer.verdict.report.topic) == (None, None)


# --- what a call costs --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question", [T1_QUESTION, NOWHERE_QUESTION, ""], ids=["covered", "nothing", "refused"]
)
def test_a_call_changes_no_file_ref_or_index_of_any_vault_or_the_catalog(
    world: World, question: str
) -> None:
    before = footprint(*every_folder(world))

    try:
        check(configured(world), question)
    except KnoticaError:
        pass

    assert footprint(*every_folder(world)) == before


def test_with_no_catalog_a_call_changes_no_file_of_any_vault(world: World) -> None:
    configure(world.config, world.vaults, default="alpha")
    before = footprint(*every_folder(world))

    check(configured(world), T1_QUESTION)

    assert footprint(*every_folder(world)) == before


def test_the_check_asks_no_model(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLLMClient(Completion(text="{}", usage=TokenUsage(0, 0)))
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient", lambda *_a, **_k: fake)

    answered(world, T1_QUESTION)
    answered(world, NOWHERE_QUESTION)

    assert fake.calls == []


def test_two_calls_on_unchanged_vaults_give_the_same_answer(world: World) -> None:
    assert answered(world, ALPHA_QUESTION) == answered(world, ALPHA_QUESTION)


# --- the answer at its bounds -------------------------------------------------------------------


def _wire(answer: Answered) -> bytes:
    """The answer as the interface projects it, for its weight only."""
    lists = answer.freshness.freshness
    report = getattr(answer.verdict, "report", None)
    shape = {
        "message": answer.verdict.message,
        "entries": [
            {"vault": e.vault, "topic": e.topic, "level": e.level, "score": round(e.score, 4)}
            | {"share": e.share, "configured": e.configured}
            for e in answer.entries
        ],
        "further_entries": answer.further,
        "thresholds": {
            "cover_share": answer.thresholds.cover_share,
            "close": answer.thresholds.close,
        },
        "catalog": {
            "name": answer.catalog,
            "state": answer.freshness.state,
            "built_at": answer.freshness.built_at,
            "commit": answer.freshness.built_commit,
            "listed_older": lists.listed_older,
            "not_listed": lists.not_listed,
            "no_longer_configured": lists.no_longer_configured,
            "message": answer.freshness_message,
        },
        "gap_report": None if report is None else _report_fields(report),
        "next": {"act": answer.verdict.next.act, "message": answer.verdict.next.message},
    }
    return json.dumps(shape, ensure_ascii=False).encode("utf-8")


def _report_fields(report: object) -> dict[str, object]:
    return {name: getattr(report, name) for name in ("vault", "topic", "question", "reason")}


def test_an_answer_at_the_bounds_weighs_under_eight_kilobytes() -> None:
    question = ("question " * 112)[:1000]
    names = [f"team-vault-{n:02d}" for n in range(60)]
    found = tuple(
        Found(Entry(names[n % 3], f"a-topic-{n:02d}", 0.9), 0.5432, 0, True, None)
        for n in range(25)
    )
    thresholds = Thresholds(cover_share=0.6, close=0.5)
    leveled = levels(found, thresholds)
    stamp = Stamp(tuple(ReadEntry(n, folder_of(n), "f" * 40) for n in sorted(names[:40])))
    read = CatalogRead(
        stamp,
        True,
        Freshness(tuple(names[:20]), tuple(names[40:]), tuple(names[20:40])),
        "2026-12-01T10:00:00Z",
        "e" * 40,
    )
    answer = Answered(
        verdict(leveled, question), leveled.listed, leveled.further, thresholds, CATALOG, read
    )
    assert len(answer.entries) == 20 and len(question) == 1000

    assert len(_wire(answer)) < ANSWER_BYTES_AT_MOST
