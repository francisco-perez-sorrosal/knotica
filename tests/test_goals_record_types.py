"""The goals record's and the charter's types, their one parser and their one renderer."""

from __future__ import annotations

import ast
import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from knotica.core.goals import record as goals_record
from knotica.core.goals.record import (
    SCHEMA_VERSION,
    Absent,
    Answered,
    Charter,
    CheckState,
    Closed,
    Current,
    Evidence,
    Goal,
    GoalsRecord,
    Malformed,
    NeverClosed,
    NotAnswered,
    Retired,
    Unreadable,
    charter_path,
    fold_text,
    goal_number,
    goals_path,
    mint_goal_id,
    parse_charter,
    parse_citation_key,
    parse_goal_id,
    parse_goal_text,
    parse_goals,
    render_charter,
    render_goals,
)
from knotica.core.principal import Principal

OWNER = Principal("human", "owner", "cli")
QUESTION = "What does the workflow memory store for each step?"
SIBLING = "Which per-step fields does the workflow memory keep, per its paper?"


def evidence(**changes: Any) -> Evidence:
    fields: dict[str, Any] = {
        "at": "2026-12-16T21:03:55Z",
        "asked_at_commit": "9f2b11e",
        "requested_by": OWNER,
        "model": "claude-test-model",
        "runner": "compiled",
        "answer": "It stores the step's state.",
        "answer_truncated": False,
        "cited": ("wang2024awm",),
        "pages_used": ("memory-core/awm.md",),
        "unresolved": (),
        "matched": ("wang2024awm",),
        "verdict": "pass",
        "reasons": (),
    }
    fields.update(changes)
    return Evidence(**fields)


def failing_evidence() -> Evidence:
    return evidence(verdict="fail", reasons=("must_cite_not_cited",), matched=())


def goal(number: int = 1, **changes: Any) -> Goal:
    fields: dict[str, Any] = {
        "id": mint_goal_id(number),
        "question": parse_goal_text(f"{QUESTION[:-1]} number {number}?"),
        "must_cite": (parse_citation_key("wang2024awm"),),
        "sibling": parse_goal_text(f"{SIBLING[:-1]} number {number}?"),
        "life": Current(),
        "check": CheckState(0, 0, None, NeverClosed()),
    }
    fields.update(changes)
    return Goal(**fields)


def charter(**changes: Any) -> Charter:
    fields: dict[str, Any] = {
        "schema_version": 1,
        "summary": "Agent memory systems; ask when comparing how agents remember.",
        "covers": ("workflow memory", "retrieval over episodes"),
        "leaves_out": ("model training",),
        "owner_words": "I keep this topic for the memory papers I read.",
        "approved_at": "2026-12-16T20:11:04Z",
        "approved_by": OWNER,
    }
    fields.update(changes)
    return Charter(**fields)


def sound_record() -> GoalsRecord:
    open_goal = goal(1, check=CheckState(1, 0, failing_evidence(), NeverClosed()))
    closed = goal(
        2,
        check=CheckState(1, 1, evidence(), Closed("2026-12-16T21:05:00Z", Answered(evidence()))),
    )
    unanswered = goal(
        3,
        check=CheckState(2, 1, evidence(), Closed("2026-12-16T21:06:00Z", NotAnswered())),
    )
    retired = goal(4, life=Retired("2026-12-16T22:00:00Z"))
    return GoalsRecord(1, 5, (open_goal, closed, unanswered, retired))


def damaged(damage: Callable[[dict[str, Any]], None]) -> str:
    data = json.loads(render_goals(sound_record()))
    damage(data)
    return json.dumps(data)


def assert_malformed(text: str) -> None:
    read = parse_goals(text)

    assert isinstance(read, Unreadable) and read.reason == "malformed"


# --- reading a sound record --------------------------------------------------------------


def test_a_missing_record_and_a_missing_charter_read_absent() -> None:
    assert parse_goals(None) == Absent()
    assert parse_charter(None) == Absent()


def test_a_sound_goals_record_reads_back_as_the_record_that_was_rendered() -> None:
    record = sound_record()

    assert parse_goals(render_goals(record)) == record


def test_a_sound_charter_reads_back_as_the_charter_that_was_rendered() -> None:
    assert parse_charter(render_charter(charter())) == charter()


def test_the_paths_of_the_two_records_sit_under_the_topics_machine_folder() -> None:
    assert goals_path("memory-core") == "memory-core/.knotica/goals.json"
    assert charter_path("memory-core") == "memory-core/.knotica/charter.json"


def test_the_renderer_writes_two_space_json_with_one_trailing_newline() -> None:
    text = render_goals(sound_record())

    assert text.endswith("}\n") and not text.endswith("\n\n")
    assert text.startswith('{\n  "schema_version": 1,\n  "next_id": 5,\n  "goals": [')


def test_a_goal_that_was_never_closed_renders_no_sibling_check() -> None:
    goals = json.loads(render_goals(sound_record()))["goals"]

    assert "sibling_check" not in goals[0]
    assert goals[0]["closed_at"] is None and goals[0]["passes"] is False
    assert goals[1]["sibling_check"]["verdict"] == "pass"
    assert goals[2]["sibling_check"] == "not_answered"
    assert goals[3]["retired_at"] == "2026-12-16T22:00:00Z"


def test_a_character_outside_the_basic_multilingual_plane_counts_once() -> None:
    astral = "\U0001f600" * 300

    assert parse_goal_text(astral) == astral
    with pytest.raises(Malformed):
        parse_goal_text("\U0001f600" * 301)


# --- generated records --------------------------------------------------------------------


def random_check(rng: random.Random) -> CheckState:
    run = rng.randint(0, 3)
    if run == 0:
        return CheckState(0, 0, None, NeverClosed())
    last = evidence() if rng.random() < 0.5 else failing_evidence()
    passed = rng.randint(1 if last.verdict == "pass" else 0, run)
    if passed == 0 or rng.random() < 0.5:
        return CheckState(run, passed, last, NeverClosed())
    outcome = NotAnswered() if rng.random() < 0.5 else Answered(evidence(model="sibling-model"))
    return CheckState(run, passed, last, Closed("2026-12-17T01:02:03Z", outcome))


def random_record(seed: int) -> GoalsRecord:
    rng = random.Random(seed)
    count = rng.randint(0, 6)
    goals = tuple(
        goal(
            number,
            check=random_check(rng),
            life=Retired("2026-12-17T02:00:00Z") if rng.random() < 0.3 else Current(),
            extra={"note": rng.choice(["a", 3, None, {"deep": [1, 2]}])}
            if rng.random() < 0.5
            else {},
        )
        for number in range(1, count + 1)
    )
    return GoalsRecord(1, count + rng.randint(1, 4), goals, extra={"added_later": rng.random()})


@pytest.mark.parametrize("seed", range(12))
def test_a_generated_record_survives_a_parse_and_a_render_byte_for_byte(seed: int) -> None:
    record = random_record(seed)
    text = render_goals(record)

    assert parse_goals(text) == record
    assert render_goals(parse_goals(text)) == text  # type: ignore[arg-type]


# --- fields this build does not know ------------------------------------------------------


def test_unknown_fields_ride_through_on_the_record_each_goal_and_each_check() -> None:
    def add_unknown(data: dict[str, Any]) -> None:
        data["later"] = {"kept": True}
        for item in data["goals"]:
            item["later_goal"] = [1, 2]
        data["goals"][1]["last_check"]["later_check"] = "x"
        data["goals"][1]["sibling_check"]["later_check"] = "y"

    text = damaged(add_unknown)
    again = json.loads(render_goals(parse_goals(text)))  # type: ignore[arg-type]

    assert again["later"] == {"kept": True}
    assert all(item["later_goal"] == [1, 2] for item in again["goals"])
    assert again["goals"][1]["last_check"]["later_check"] == "x"
    assert again["goals"][1]["sibling_check"]["later_check"] == "y"


def test_unknown_fields_are_rendered_after_the_known_ones() -> None:
    text = damaged(lambda data: data.update(aaa_first_alphabetically=1))

    keys = list(json.loads(render_goals(parse_goals(text))))  # type: ignore[arg-type]

    assert keys == ["schema_version", "next_id", "goals", "aaa_first_alphabetically"]


def test_a_charter_keeps_its_unknown_fields() -> None:
    data = json.loads(render_charter(charter()))
    data["kind"] = "subject"

    again = json.loads(render_charter(parse_charter(json.dumps(data))))  # type: ignore[arg-type]

    assert again["kind"] == "subject"


def test_a_record_of_a_higher_version_reads_for_its_known_fields_and_is_not_writable() -> None:
    text = damaged(lambda data: data.update(schema_version=SCHEMA_VERSION + 1))

    read = parse_goals(text)

    assert isinstance(read, GoalsRecord) and not read.writable
    assert len(read.goals) == 4
    assert parse_goals(render_goals(sound_record())).writable  # type: ignore[union-attr]


def test_a_charter_of_a_higher_version_reads_and_is_not_writable() -> None:
    data = json.loads(render_charter(charter()))
    data["schema_version"] = 2

    read = parse_charter(json.dumps(data))

    assert isinstance(read, Charter) and not read.writable


# --- a record that cannot be read ---------------------------------------------------------


@pytest.mark.parametrize("text", ["", "{not json", "[]", '"text"', "null"])
def test_text_that_is_not_a_json_object_reads_malformed(text: str) -> None:
    assert_malformed(text)
    assert isinstance(parse_charter(text), Unreadable)


def _closed_without_a_pass(data: dict[str, Any]) -> None:
    data["goals"][1].update(checks_passed=0)


def _more_passed_than_run(data: dict[str, Any]) -> None:
    data["goals"][0].update(checks_passed=2)


def _passes_without_a_passing_check(data: dict[str, Any]) -> None:
    data["goals"][0].update(passes=True)


def _passes_false_over_a_passing_check(data: dict[str, Any]) -> None:
    data["goals"][1].update(passes=False)


def _sibling_check_while_open(data: dict[str, Any]) -> None:
    data["goals"][0].update(sibling_check="not_answered")


def _closed_without_a_sibling_check(data: dict[str, Any]) -> None:
    del data["goals"][1]["sibling_check"]


def _an_id_twice(data: dict[str, Any]) -> None:
    data["goals"][1]["id"] = data["goals"][0]["id"]


def _an_id_not_yet_minted(data: dict[str, Any]) -> None:
    data["next_id"] = 4


def _a_verdict_that_disagrees_with_its_reasons(data: dict[str, Any]) -> None:
    data["goals"][1]["last_check"]["reasons"] = ["no_citations"]


def _a_failure_without_a_reason(data: dict[str, Any]) -> None:
    data["goals"][0]["last_check"]["reasons"] = []


def _a_reason_nobody_defined(data: dict[str, Any]) -> None:
    data["goals"][0]["last_check"]["reasons"] = ["because"]


def _checks_run_without_a_last_check(data: dict[str, Any]) -> None:
    data["goals"][0]["last_check"] = None


def _a_last_check_without_checks_run(data: dict[str, Any]) -> None:
    data["goals"][1].update(checks_run=0, checks_passed=0)


def _a_runner_nobody_defined(data: dict[str, Any]) -> None:
    data["goals"][0]["last_check"]["runner"] = "magic"


def _a_time_that_is_not_a_time(data: dict[str, Any]) -> None:
    data["goals"][0]["last_check"]["at"] = "2026-13-40T25:61:61Z"


def _a_principal_of_no_kind(data: dict[str, Any]) -> None:
    data["goals"][0]["last_check"]["requested_by"]["kind"] = "robot"


def _a_question_too_short(data: dict[str, Any]) -> None:
    data["goals"][0]["question"] = "Why?"


def _a_question_over_two_lines(data: dict[str, Any]) -> None:
    data["goals"][0]["question"] = "What does it store?\nAnd for what reason does it?"


def _a_sibling_equal_to_its_question(data: dict[str, Any]) -> None:
    data["goals"][0]["sibling"] = "  " + data["goals"][0]["question"].upper().replace(" ", "  ")


def _no_sources_to_cite(data: dict[str, Any]) -> None:
    data["goals"][0]["must_cite"] = []


def _a_source_cited_twice(data: dict[str, Any]) -> None:
    data["goals"][0]["must_cite"] = ["wang2024awm", "wang2024awm"]


def _a_key_that_is_a_path(data: dict[str, Any]) -> None:
    data["goals"][0]["must_cite"] = ["sources/wang2024awm"]


def _a_goals_list_that_is_not_a_list(data: dict[str, Any]) -> None:
    data["goals"] = {"g-001": {}}


def _a_missing_next_id(data: dict[str, Any]) -> None:
    del data["next_id"]


DAMAGE = [
    _closed_without_a_pass,
    _more_passed_than_run,
    _passes_without_a_passing_check,
    _passes_false_over_a_passing_check,
    _sibling_check_while_open,
    _closed_without_a_sibling_check,
    _an_id_twice,
    _an_id_not_yet_minted,
    _a_verdict_that_disagrees_with_its_reasons,
    _a_failure_without_a_reason,
    _a_reason_nobody_defined,
    _checks_run_without_a_last_check,
    _a_last_check_without_checks_run,
    _a_runner_nobody_defined,
    _a_time_that_is_not_a_time,
    _a_principal_of_no_kind,
    _a_question_too_short,
    _a_question_over_two_lines,
    _a_sibling_equal_to_its_question,
    _no_sources_to_cite,
    _a_source_cited_twice,
    _a_key_that_is_a_path,
    _a_goals_list_that_is_not_a_list,
    _a_missing_next_id,
]


@pytest.mark.parametrize("damage", DAMAGE, ids=lambda d: d.__name__.strip("_"))
def test_a_record_that_contradicts_itself_reads_malformed(
    damage: Callable[[dict[str, Any]], None],
) -> None:
    assert_malformed(damaged(damage))


def test_a_malformed_record_says_which_goal_and_field_were_wrong() -> None:
    read = parse_goals(damaged(_more_passed_than_run))

    assert isinstance(read, Unreadable)
    assert "goals[0]" in read.detail and "checks_passed" in read.detail


# --- limits of a goal ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("length", "accepted"), [(9, False), (10, True), (300, True), (301, False)]
)
def test_a_goals_text_holds_ten_to_three_hundred_characters(length: int, accepted: bool) -> None:
    if accepted:
        assert len(parse_goal_text("q" * length)) == length
    else:
        with pytest.raises(Malformed):
            parse_goal_text("q" * length)


@pytest.mark.parametrize(("count", "accepted"), [(0, False), (1, True), (8, True), (9, False)])
def test_a_goal_holds_one_to_eight_sources_to_cite(count: int, accepted: bool) -> None:
    keys = tuple(parse_citation_key(f"source{n}") for n in range(count))

    if accepted:
        assert goal(must_cite=keys).must_cite == keys
    else:
        with pytest.raises(Malformed):
            goal(must_cite=keys)


@pytest.mark.parametrize("raw", ["", "a/b", "a\\b", "a.md", ".hidden", "a\x00b", "a\nb"])
def test_a_citation_key_is_the_exact_name_of_a_stored_source_and_never_a_path(raw: str) -> None:
    with pytest.raises(Malformed):
        parse_citation_key(raw)


def test_two_citation_keys_differing_in_case_stay_two_keys() -> None:
    assert parse_citation_key("Wang2024") != parse_citation_key("wang2024")
    assert (
        len(
            goal(
                must_cite=(parse_citation_key("Wang2024"), parse_citation_key("wang2024"))
            ).must_cite
        )
        == 2
    )


def test_folding_lowers_case_and_collapses_runs_of_spaces() -> None:
    assert fold_text("  What   IS  it? ") == "what is it?"


# --- goal ids -----------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["g-001", "g-042", "g-1000"])
def test_a_goal_id_is_g_and_three_or_more_digits(raw: str) -> None:
    assert parse_goal_id(raw) == raw


@pytest.mark.parametrize("raw", ["g-01", "G-001", "g001", "g-0a1", "", "g-001 ", None, 5])
def test_text_that_is_not_a_goal_id_is_refused(raw: object) -> None:
    with pytest.raises(Malformed):
        parse_goal_id(raw)


def test_minting_and_numbering_agree() -> None:
    assert mint_goal_id(7) == "g-007"
    assert mint_goal_id(1234) == "g-1234"
    assert goal_number(parse_goal_id("g-042")) == 42


# --- the charter --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "accepted"),
    [
        ({"summary": "s" * 1024}, True),
        ({"summary": "s" * 1025}, False),
        ({"summary": ""}, False),
        ({"covers": tuple(f"area {n}" for n in range(12))}, True),
        ({"covers": tuple(f"area {n}" for n in range(13))}, False),
        ({"covers": ()}, False),
        ({"leaves_out": ()}, True),
        ({"leaves_out": tuple(f"area {n}" for n in range(13))}, False),
        ({"owner_words": "w" * 2000}, True),
        ({"owner_words": "w" * 2001}, False),
        ({"owner_words": ""}, False),
        ({"covers": ("a" * 120,)}, True),
        ({"covers": ("a" * 121,)}, False),
        ({"covers": ("",)}, False),
        ({"covers": ("one", "one")}, False),
        ({"covers": ("two\nlines",)}, False),
        ({"schema_version": 0}, False),
    ],
)
def test_a_charter_holds_to_the_limits_of_its_fields(
    changes: dict[str, Any], accepted: bool
) -> None:
    if accepted:
        assert charter(**changes)
    else:
        with pytest.raises(Malformed):
            charter(**changes)


def test_the_owners_words_are_kept_verbatim_with_their_line_breaks() -> None:
    words = "First sentence.\n\nSecond, with accents: café."

    assert parse_charter(render_charter(charter(owner_words=words))).owner_words == words  # type: ignore[union-attr]


def test_a_charter_that_lacks_a_field_or_names_a_bad_approver_reads_malformed() -> None:
    data = json.loads(render_charter(charter()))
    lacking = {key: value for key, value in data.items() if key != "approved_at"}
    forged = {**data, "approved_by": {"kind": "robot", "id": "x", "surface": "cli"}}

    assert isinstance(parse_charter(json.dumps(lacking)), Unreadable)
    assert isinstance(parse_charter(json.dumps(forged)), Unreadable)


# --- the module's imports -----------------------------------------------------------------


def test_the_record_module_imports_only_the_standard_library_and_the_principal() -> None:
    tree = ast.parse(Path(goals_record.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("knotica")
    }

    assert imported == {"knotica.core.principal"}
