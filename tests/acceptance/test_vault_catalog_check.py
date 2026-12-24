"""Acceptance: the answerability check, and filing what nothing covers.

The check answers, from the catalog alone through the existing search, which vaults and
topics cover a question and how well, a verdict, and a gap report ready to file when nothing
covers it. It never files, never asks a model and writes nothing. With no catalog it says so
rather than "nothing covers"; from a catalog that is not current it says what is out of date.

An entry covers a question by the share of the question's content words its coverage text
holds; its score orders the entries and says which of the others are close. A vault the check
names without a topic that covers the question is searched first.

Every answer read through ``asked`` is held to the scoring rules (the cover share, the close
threshold, the levels, the order, at most twenty entries), to the verdict and the ready report
its entries give, and to the next act and the sentences of its verdict.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import footprint
from drivers.entry_points import McpClient, _data
from drivers.goals_world import completion, model_replaced
from drivers.vault_catalog_acts import (
    AN_AGENT,
    CATALOG,
    CLI,
    EVERY_KIND,
    approved,
    asked,
    catalog_created,
    check,
    policy_granting_only_read,
)
from drivers.vault_catalog_answers import (
    CANNOT_BE_READ,
    CLOSE,
    COVERED,
    COVERS,
    HOME_VAULT,
    NEW_TOPIC,
    NEW_TOPIC_OR_VAULT,
    NONE_BUILT,
    NOTHING_COVERS,
    checked,
    listing_texts,
)
from drivers.vault_catalog_world import (
    ALPHA,
    add_to_config,
    remove_from_config,
    ALPHA_COVERS_WORDS,
    ALPHA_LEAVES_OUT_WORDS,
    ALPHA_OWNER_WORDS_WORDS,
    BETA,
    BETA_TOPICS,
    DELTA,
    GAMMA,
    T1,
    T1_COVERS_WORDS,
    T1_LEAVES_OUT_WORDS,
    T2,
    T2_PAGE_ENTRY_WORDS,
    T3,
    UNCOVERED_WORDS,
    Machine,
    alpha_charter,
    commit_page,
    knowledge_vault,
    machine_written,
    many_topics,
    three_vaults,
    twin_charter,
    twin_vaults,
)


@pytest.fixture
def machine(vault_config: Path, vault_seed: Path, tmp_path: Path) -> Machine:
    (tmp_path / "vaults").mkdir()
    return three_vaults(vault_config, vault_seed, tmp_path / "vaults")


def _catalogued(machine: Machine) -> Path:
    approved(ALPHA, alpha_charter())
    folder = machine.root / CATALOG
    catalog_created(folder)
    return folder


def _written(machine: Machine) -> Any:
    return machine_written(machine.config, {**machine.vaults, CATALOG: machine.root / CATALOG})


def _everything(machine: Machine) -> dict[str, Any]:
    """Every file on disk of each vault and the catalog, ignored files included."""
    folders = {**machine.vaults, CATALOG: machine.root / CATALOG}
    return {
        name: footprint(path) for name, path in folders.items() if path and (path / ".git").exists()
    }


def _fake() -> Any:
    from knotica.evals.llm import FakeLLMClient

    return FakeLLMClient(completion("unused", []))


T1_QUESTION = " ".join(T1_COVERS_WORDS)
ALPHA_QUESTION = " ".join(ALPHA_COVERS_WORDS)
UNCOVERED_QUESTION = " ".join(UNCOVERED_WORDS)


# --- asking -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question", [T1_QUESTION, ALPHA_QUESTION, UNCOVERED_QUESTION], ids=["t1", "alpha", "none"]
)
def test_the_command_lines_json_holds_the_same_fields_and_values_as_the_tools_answer(
    question: str, machine: Machine
) -> None:
    _catalogued(machine)

    on_the_tool, on_the_line = check(question), check(question, surface=CLI)

    assert checked(on_the_line).answer == checked(on_the_tool).answer


def _state_current(machine: Machine) -> None:
    _catalogued(machine)


def _state_stale(machine: Machine) -> None:
    _catalogued(machine)
    commit_page(machine.path(ALPHA), T2, "later")


def _state_no_catalog(machine: Machine) -> None:
    approved(ALPHA, alpha_charter())


def _state_catalog_removed(machine: Machine) -> None:
    shutil.rmtree(_catalogued(machine))


def _state_changed_by_hand(machine: Machine) -> None:
    from drivers.vault_catalog_world import commit_all

    folder = _catalogued(machine)
    (folder / "by-hand.md").write_text("By hand.\n", encoding="utf-8")
    commit_all(folder, "by hand")


STATES = [
    pytest.param(_state_current, id="current"),
    pytest.param(_state_stale, id="stale"),
    pytest.param(_state_no_catalog, id="no-catalog"),
    pytest.param(_state_catalog_removed, id="catalog-removed"),
    pytest.param(_state_changed_by_hand, id="changed-by-hand"),
]


@pytest.mark.parametrize("state", STATES)
def test_the_check_writes_nothing_asks_no_model_and_records_no_spend_in_every_state(
    state: Any, machine: Machine
) -> None:
    state(machine)
    written, everything = _written(machine), _everything(machine)

    with model_replaced(_fake()) as fake:
        asked(T1_QUESTION)

    assert (_written(machine), _everything(machine)) == (written, everything)
    assert fake.calls == []


@pytest.mark.parametrize("declaration", EVERY_KIND, ids=lambda d: d.kind)
def test_a_principal_of_every_kind_gets_the_checks_answer(
    declaration: Any, machine: Machine
) -> None:
    _catalogued(machine)

    assert asked(T1_QUESTION, declaration=declaration).verdict == COVERED


def test_a_principal_under_a_policy_granting_only_read_gets_the_checks_answer(
    machine: Machine,
) -> None:
    _catalogued(machine)

    with policy_granting_only_read():
        answered = asked(T1_QUESTION, declaration=AN_AGENT)

    assert answered.verdict == COVERED


def test_two_calls_at_different_times_on_unchanged_vaults_give_the_same_answer(
    machine: Machine,
) -> None:
    _catalogued(machine)

    first = checked(check(ALPHA_QUESTION))
    second = checked(check(ALPHA_QUESTION))

    assert first == second


@pytest.mark.parametrize("question", ["", "   ", "q" * 1001], ids=["empty", "only-spaces", "1001"])
def test_a_question_breaking_its_rule_is_refused_invalid_argument_naming_rule_and_fix(
    question: str, machine: Machine
) -> None:
    from drivers.session_answers import refusal

    _catalogued(machine)
    before = _written(machine)

    reply = check(question)

    message, fix = refusal(reply)
    assert reply.code == "INVALID_ARGUMENT" and message.strip() and fix.strip()
    assert _written(machine) == before


def test_a_question_of_a_thousand_code_points_is_answered(machine: Machine) -> None:
    _catalogued(machine)

    reply = check("\U0001f600" * 1000)

    assert not reply.refused, reply.text


def test_with_no_vault_configured_the_check_answers_not_configured(unconfigured_env: Path) -> None:
    reply = check(T1_QUESTION)

    assert (reply.refused, reply.code) == (True, "NOT_CONFIGURED")


# --- how well an entry covers a question --------------------------------------------------------


def test_more_than_twenty_entries_list_twenty_and_count_the_rest(
    vault_config: Path, vault_seed: Path, tmp_path: Path
) -> None:
    many_topics(vault_config, vault_seed, tmp_path, count=25)
    catalog_created(tmp_path / CATALOG)

    answered = asked("lantern trade lanterns")

    assert (len(answered.entries), answered.further) == (20, 5)


def test_equal_scores_order_by_vault_name_then_the_vault_before_its_topics_then_by_topic(
    vault_config: Path, vault_seed: Path, tmp_path: Path
) -> None:
    twin_vaults(vault_config, vault_seed, tmp_path, ["north", "south"])
    charter = twin_charter()
    approved("north", charter)
    approved("south", charter)
    catalog_created(tmp_path / CATALOG)

    answered = asked("estuary fjord")

    keys = [(e.vault, e.topic or "") for e in answered.entries]
    assert keys == [("north", ""), ("north", "lakes"), ("north", "rivers"),
                    ("south", ""), ("south", "lakes"), ("south", "rivers")]  # fmt: skip


@pytest.mark.parametrize(
    "words",
    [ALPHA_LEAVES_OUT_WORDS, ALPHA_OWNER_WORDS_WORDS, T1_LEAVES_OUT_WORDS],
    ids=["alpha-leaves-out", "alpha-owner-words", "t1-leaves-out"],
)
def test_words_found_only_in_what_alpha_leaves_out_or_its_owner_words_list_no_entry_of_alpha(
    words: tuple[str, ...], machine: Machine
) -> None:
    _catalogued(machine)

    answered = asked(" ".join(words))

    assert [e for e in answered.entries if e.vault == ALPHA] == []


def test_a_question_sharing_no_word_with_any_coverage_text_lists_no_entry(machine: Machine) -> None:
    _catalogued(machine)

    assert asked(UNCOVERED_QUESTION).entries == []


def test_words_found_only_in_t1s_covers_list_t1_above_every_entry_of_beta(machine: Machine) -> None:
    _catalogued(machine)

    entries = asked(" ".join(T1_COVERS_WORDS[:4])).entries

    t1 = next(e for e in entries if (e.vault, e.topic) == (ALPHA, T1))
    assert all(t1.score > e.score for e in entries if e.vault == BETA)


def test_words_found_only_in_t2s_page_entries_list_t2_first(machine: Machine) -> None:
    _catalogued(machine)

    (first, *_) = asked(" ".join(T2_PAGE_ENTRY_WORDS)).entries

    assert (first.vault, first.topic) == (ALPHA, T2)


def test_the_name_of_one_of_betas_topics_lists_that_topic(machine: Machine) -> None:
    _catalogued(machine)

    entries = asked(BETA_TOPICS[1]).entries

    assert (BETA, BETA_TOPICS[1]) in [(e.vault, e.topic) for e in entries]


def _holding(word: str) -> set[tuple[str, str | None]]:
    """The entries whose page of the catalog's listing holds ``word``."""
    return {entry for entry, text in listing_texts().items() if word in text.lower()}


def test_an_entry_states_the_weighted_share_of_the_questions_words_its_text_holds(
    machine: Machine,
) -> None:
    _catalogued(machine)
    held, unheld = T1_COVERS_WORDS[:3], UNCOVERED_WORDS[:2]
    listing = {
        (ALPHA, None), (ALPHA, T1), (ALPHA, T2), (ALPHA, T3),
        (BETA, None), (BETA, BETA_TOPICS[0]), (BETA, BETA_TOPICS[1]), (GAMMA, None),
    }  # fmt: skip
    assert set(listing_texts()) == listing
    assert [_holding(w) for w in (*held, *unheld)] == [{(ALPHA, T1)}] * 3 + [set()] * 2
    on_one_page_of_eight = math.log(1 + (8 - 1 + 0.5) / (1 + 0.5))
    on_no_page_of_eight = math.log(1 + (8 - 0 + 0.5) / (0 + 0.5))

    answered = asked(" ".join([*held, *unheld]))

    (t1,) = answered.entries
    share = 3 * on_one_page_of_eight / (3 * on_one_page_of_eight + 2 * on_no_page_of_eight)
    assert (t1.vault, t1.topic, t1.share) == (ALPHA, T1, pytest.approx(share, abs=5.1e-5))
    assert t1.level == (COVERS if share >= answered.cover_share else CLOSE)


def test_one_word_that_alphas_and_t1s_texts_alone_hold_is_covered_by_t1_whatever_its_score(
    machine: Machine,
) -> None:
    word = T1_COVERS_WORDS[0]
    charter = alpha_charter()
    approved(ALPHA, {**charter, "covers": [*charter["covers"], word]})
    catalog_created(machine.root / CATALOG)
    assert _holding(word) == {(ALPHA, None), (ALPHA, T1)}

    answered = asked(word)

    t1 = next(e for e in answered.entries if (e.vault, e.topic) == (ALPHA, T1))
    assert (answered.verdict, t1.level, t1.share) == (COVERED, COVERS, 1.0)
    assert t1.score < answered.close_threshold, "the world no longer scores t1 below close"


def test_one_word_of_six_found_in_t1s_covers_does_not_make_t1_cover_the_question(
    machine: Machine,
) -> None:
    _catalogued(machine)
    unheld = (*UNCOVERED_WORDS, "harpsichord")
    assert [_holding(w) for w in (T1_COVERS_WORDS[0], *unheld)] == [{(ALPHA, T1)}] + [set()] * 5

    answered = asked(" ".join([T1_COVERS_WORDS[0], *unheld]))

    assert answered.verdict == NOTHING_COVERS
    assert [e for e in answered.entries if e.level == COVERS] == []


def test_a_question_of_only_dropped_words_lists_nothing_and_has_no_nearest_vault(
    machine: Machine,
) -> None:
    _catalogued(machine)

    answered = asked("how is it that this is so")

    assert (answered.entries, answered.verdict, answered.nearest_vault) == (
        [],
        NOTHING_COVERS,
        None,
    )


def test_dropped_words_letter_case_and_punctuation_at_words_edges_change_nothing(
    machine: Machine,
) -> None:
    _catalogued(machine)
    first, second, third = T1_COVERS_WORDS[:3]
    unheld = UNCOVERED_WORDS[0]

    plain = asked(f"{first} {second} {third} {unheld}")
    dressed = asked(
        f'So, how is it that {first.upper()}, ({second.title()}) "{third}"; is {unheld}?'
    )

    assert plain.entries != []
    assert (dressed.entries, dressed.verdict) == (plain.entries, plain.verdict)


def test_a_vault_the_build_could_not_read_is_close_at_most_and_never_the_nearest(
    machine: Machine,
) -> None:
    _catalogued(machine)

    answered = asked(GAMMA)

    assert [(e.vault, e.topic, e.level, e.share) for e in answered.entries] == [
        (GAMMA, None, CLOSE, 1.0)
    ]
    assert (answered.verdict, answered.nearest_vault) == (NOTHING_COVERS, None)
    assert GAMMA in answered.answer["message"], "the verdict's sentence names no unread vault"


def test_a_vault_the_build_could_not_read_is_listed_with_the_builds_reason_on_both_surfaces(
    machine: Machine,
) -> None:
    _catalogued(machine)

    on_the_tool = checked(check(GAMMA)).answer["entries"]
    on_the_line = checked(check(GAMMA, surface=CLI)).answer["entries"]

    assert [(e["vault"], e["unread_reason"]) for e in on_the_tool] == [(GAMMA, "missing")]
    assert on_the_line == on_the_tool


def test_an_entry_of_a_vault_the_build_read_states_no_reason(machine: Machine) -> None:
    _catalogued(machine)

    entries = checked(check(T1_QUESTION)).answer["entries"]

    assert entries != []
    assert {e["unread_reason"] for e in entries} == {None}


# --- the verdict and the ready gap report -------------------------------------------------------


def test_words_in_no_coverage_text_are_covered_by_nothing_with_no_nearest_vault(
    machine: Machine,
) -> None:
    _catalogued(machine)

    answered = asked(UNCOVERED_QUESTION)

    assert (answered.verdict, answered.nearest_vault) == (NOTHING_COVERS, None)
    report = answered.report
    assert report is not None and (report.vault, report.topic, report.wants) == (
        None,
        None,
        NEW_TOPIC_OR_VAULT,
    )


def test_ten_words_found_only_in_t1s_covers_are_covered_by_t1_first_with_no_report(
    machine: Machine,
) -> None:
    _catalogued(machine)

    answered = asked(T1_QUESTION)

    assert (answered.verdict, answered.report) == (COVERED, None)
    assert (answered.entries[0].vault, answered.entries[0].topic) == (ALPHA, T1)


def test_ten_words_found_only_in_alphas_covers_make_alpha_their_home_with_a_report_in_alpha(
    machine: Machine,
) -> None:
    _catalogued(machine)

    answered = asked(ALPHA_QUESTION)

    report = answered.report
    assert (answered.verdict, answered.home) == (HOME_VAULT, ALPHA) and report is not None
    assert (report.vault, report.topic, report.wants) == (ALPHA, None, NEW_TOPIC)


def test_a_ready_report_holds_the_question_verbatim_and_a_reason_naming_the_verdict(
    machine: Machine,
) -> None:
    _catalogued(machine)
    question = f"  Where is {UNCOVERED_WORDS[0]}, really?  "

    answered = asked(question)

    assert answered.report is not None and answered.report.question == question
    assert answered.report.reason.strip(), answered.report


def _a_report_naming_a_topic() -> Any:
    """The first ready report naming a topic among questions mixing t1's words with words
    nothing covers, fewest t1 words first: some mix scores t1 close and not covering."""
    for count in range(1, len(T1_COVERS_WORDS)):
        words = [*T1_COVERS_WORDS[:count], *UNCOVERED_WORDS, *ALPHA_COVERS_WORDS[: 10 - count]]
        answered = asked(" ".join(words))
        if answered.report is not None and answered.report.topic is not None:
            return answered.report
    raise AssertionError("no question mixing t1's words names a topic in its ready report")


def test_filing_a_ready_report_through_gap_report_files_one_open_reported_gap_in_one_commit(
    machine: Machine,
) -> None:
    from drivers.vault_catalog_world import newest_commit
    from support.vault import run_git

    _catalogued(machine)
    report = _a_report_naming_a_topic()
    vault = machine.path(report.vault)
    gaps_before, before = _gaps(report.vault, report.topic), newest_commit(vault)

    filed = McpClient().call(
        "gap_report",
        {
            "topic": report.topic,
            "question": report.question,
            "reason": report.reason,
            "vault": report.vault,
        },
    )

    assert not filed.is_error, filed.payload
    assert len(run_git(vault, "rev-list", f"{before}..HEAD").split()) == 1
    new = [g for g in _gaps(report.vault, report.topic) if g not in gaps_before]
    assert [(g["status"], g["origin"], g["question"]) for g in new] == [
        ("open", "reported", report.question)
    ]


def _gaps(vault: str, topic: str) -> list[dict[str, Any]]:
    result = McpClient().call(
        "fill",
        {"action": "gaps_read", "topic": topic, "vault": vault, "status": "all", "limit": 50},
    )
    assert not result.is_error, result.payload
    return list(_data(result.payload)["gaps"])


def test_the_check_leaves_every_vaults_gap_records_as_they_were(machine: Machine) -> None:
    _catalogued(machine)
    before = _everything(machine)

    asked(UNCOVERED_QUESTION)
    asked(ALPHA_QUESTION)

    assert _everything(machine) == before


def test_a_report_naming_no_topic_cannot_be_filed_into_a_topic_that_does_not_exist(
    machine: Machine,
) -> None:
    _catalogued(machine)
    report = asked(ALPHA_QUESTION).report
    assert report is not None and report.vault == ALPHA and report.topic is None, report
    before = _written(machine)

    filed = McpClient().call(
        "gap_report", {"topic": "no-such-topic", "question": report.question, "vault": ALPHA}
    )

    from drivers.control_center import error_code

    assert error_code(filed) == "TOPIC_NOT_FOUND"
    assert _written(machine) == before


# --- no catalog, and a catalog that is not current ----------------------------------------------


def test_with_no_catalog_registered_the_check_says_none_is_built_names_the_act_offers_it_and_lists_nothing(
    machine: Machine,
) -> None:
    approved(ALPHA, alpha_charter())
    before = _written(machine)

    answered = checked(check(T1_QUESTION))

    assert (
        answered.catalog,
        answered.names_the_creating_act,
        answered.says_creating_is_a_persons_act,
    ) == (NONE_BUILT, True, True)
    assert (answered.entries, answered.verdict, answered.report) == ([], None, None)
    assert "offer" in answered.answer, answered.answer
    assert _written(machine) == before


def test_with_the_catalogs_folder_removed_the_check_says_the_catalog_cannot_be_read(
    machine: Machine,
) -> None:
    shutil.rmtree(_catalogued(machine))

    answered = checked(check(T1_QUESTION))

    assert (answered.catalog, answered.entries, answered.verdict, answered.report) == (
        CANNOT_BE_READ,
        [],
        None,
        None,
    )
    assert answered.names_the_creating_act and answered.says_creating_is_a_persons_act


def test_a_catalog_not_current_answers_as_built_and_names_what_a_build_would_refresh(
    machine: Machine, vault_seed: Path
) -> None:
    _catalogued(machine)
    question = " ".join([*T1_COVERS_WORDS[:4], "hive", "jesses"])
    before = [(e.vault, e.topic, e.level, e.score) for e in asked(question).entries]
    commit_page(machine.path(ALPHA), T2, "later")
    delta = knowledge_vault(vault_seed, machine.root, DELTA)
    add_to_config(machine.config, DELTA, delta)
    remove_from_config(machine.config, BETA)

    answered = asked(question)

    assert [(e.vault, e.topic, e.level, e.score) for e in answered.entries] == before
    assert {e.vault for e in answered.entries if e.no_longer_configured} == {BETA}
    assert (answered.older, answered.not_listed, answered.no_longer_configured) == (
        [ALPHA],
        [DELTA],
        [BETA],
    )
    assert answered.says_a_build_refreshes


def test_a_catalog_changed_by_hand_is_answered_as_it_is_saying_so(machine: Machine) -> None:
    _state_changed_by_hand(machine)

    assert checked(check(T1_QUESTION)).changed_by_hand is True
