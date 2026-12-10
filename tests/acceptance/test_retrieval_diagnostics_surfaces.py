"""Acceptance: the diagnostic over MCP and on the command line, and the two never disagree.

Over MCP it is ``improve action=diagnostics_read`` with a ``topic`` and optionally
``vault``, ``generation`` or ``limit``: a window of the newest generations in
ascending order (100 when ``limit`` is omitted) with ``has_more``, or one named
generation with its rows. On the command line it is ``knotica improve diagnose``,
whose ``--json`` prints exactly the object the MCP call answers, whose table prints one
line per generation or per question, and whose exit statuses are 0, 1, 2 and 3.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drivers.diagnostics import (
    Question,
    diagnose_from_cli,
    diagnose_help,
    diagnose_over_mcp,
    diagnostics,
    error_code,
    error_text,
    commit_generation,
    manifest,
    record_generation,
    record_many_generations,
    source,
)
from drivers.entry_points import TOPIC, _data
from drivers.evaluations import command_text

QUESTIONS = [
    Question("q-zulu", cites=("page-a",), trace=("page-b", "page-a", source("one"))),
    Question("q-alpha", cites=("page-b", "page-c"), trace=("page-b",), qa_accuracy=0.5),
    Question(
        "q-mike", cites=("page-c",), trace=("page-a", "page-b", "page-c"), citation_validity=0.5
    ),
]

SUMMARY_FIELDS = {
    "generation",
    "status",
    "corpus_ref",
    "dataset_sha256",
    "k",
    "questions",
    "recall",
    "mean_reciprocal_rank",
    "lost_marks",
    "causes",
    "shares",
    "missed_without_loss",
}
ROW_FIELDS = {
    "id",
    "question",
    "cited_pages",
    "absent_pages",
    "trace",
    "recall",
    "rank",
    "reciprocal_rank",
    "qa_accuracy",
    "citation_validity",
    "outcome",
}
MANY = 102
WINDOW = 100


@pytest.fixture
def two_generations(vault_config: Path, template_vault: Path) -> Path:
    """Generation 1 diagnosed, generation 2 skipped (its manifest is not JSON)."""
    record_generation(template_vault, 1, QUESTIONS)
    commit_generation(template_vault, 2, "{not json")
    return template_vault


@pytest.fixture
def many_generations(vault_config: Path, template_vault: Path) -> Path:
    record_many_generations(template_vault, range(1, MANY + 1), QUESTIONS)
    return template_vault


def numbers(answer: dict[str, Any]) -> list[int]:
    return [entry["generation"] for entry in answer["generations"]]


# ---------------------------------------------------------------------------
# Over MCP: the window
# ---------------------------------------------------------------------------


def test_the_answer_names_the_topic_and_holds_generations_and_has_more(
    two_generations: Path,
) -> None:
    answer = diagnostics()

    assert answer["topic"] == TOPIC
    assert {"generations", "has_more"} <= set(answer), sorted(answer)


def test_a_diagnosed_generation_in_the_window_carries_its_summary_and_no_rows(
    two_generations: Path,
) -> None:
    entry = diagnostics()["generations"][0]

    assert SUMMARY_FIELDS <= set(entry), sorted(SUMMARY_FIELDS - set(entry))
    assert "per_question" not in entry


def test_without_a_limit_the_window_holds_the_newest_100_generations_oldest_first(
    many_generations: Path,
) -> None:
    answer = diagnostics()

    assert numbers(answer) == list(range(MANY - WINDOW + 1, MANY + 1))
    assert answer["has_more"] is True


def test_a_limit_takes_the_newest_generations_and_says_older_ones_exist(
    many_generations: Path,
) -> None:
    answer = diagnostics(limit=5)

    assert (numbers(answer), answer["has_more"]) == (list(range(98, 103)), True)


def test_a_window_wider_than_the_history_holds_every_generation_and_nothing_more(
    two_generations: Path,
) -> None:
    answer = diagnostics(limit=5)

    assert (numbers(answer), answer["has_more"]) == ([1, 2], False)


def test_generations_are_ordered_by_their_number_not_by_their_folder_names_text(
    vault_config: Path, template_vault: Path
) -> None:
    corpus = record_generation(template_vault, 2, QUESTIONS)
    commit_generation(template_vault, 10, manifest(10, QUESTIONS, corpus))
    commit_generation(template_vault, 9, manifest(9, QUESTIONS, corpus))

    assert numbers(diagnostics()) == [2, 9, 10]


def test_a_topic_with_no_evaluation_answers_an_empty_window(vault_config: Path) -> None:
    answer = diagnostics()

    assert (answer["generations"], answer["has_more"]) == ([], False)


# ---------------------------------------------------------------------------
# Over MCP: one generation
# ---------------------------------------------------------------------------


def test_a_named_generation_carries_one_row_per_question_in_the_manifests_order(
    two_generations: Path,
) -> None:
    answer = diagnostics(generation=1)

    (entry,) = answer["generations"]
    assert [row["id"] for row in entry["per_question"]] == ["q-zulu", "q-alpha", "q-mike"]
    assert answer["has_more"] is False


def test_each_row_of_a_named_generation_carries_every_field_of_a_question(
    two_generations: Path,
) -> None:
    (entry,) = diagnostics(generation=1)["generations"]

    assert [sorted(ROW_FIELDS - set(row)) for row in entry["per_question"]] == [[], [], []]


def test_a_rows_question_and_grades_are_the_manifests_own(two_generations: Path) -> None:
    (entry,) = diagnostics(generation=1)["generations"]
    row = entry["per_question"][2]

    assert (row["question"], row["qa_accuracy"], row["citation_validity"]) == (
        QUESTIONS[2].text,
        1.0,
        0.5,
    )


def test_a_named_skipped_generation_carries_its_reason_and_no_rows(
    two_generations: Path,
) -> None:
    answer = diagnostics(generation=2)

    assert answer["generations"] == [
        {"generation": 2, "status": "skipped", "reason": "manifest_unreadable"}
    ]


# ---------------------------------------------------------------------------
# Over MCP: refusals
# ---------------------------------------------------------------------------


def test_a_topic_the_vault_does_not_hold_is_refused_as_topic_not_found(
    two_generations: Path,
) -> None:
    assert error_code(diagnose_over_mcp("no-such-topic")) == "TOPIC_NOT_FOUND"


@pytest.mark.parametrize(
    ("arguments", "named"),
    [
        pytest.param({"limit": 0}, "limit", id="limit-0"),
        pytest.param({"limit": 101}, "limit", id="limit-101"),
        pytest.param({"generation": 0}, "generation", id="generation-0"),
        pytest.param({"generation": 1, "limit": 5}, "limit", id="generation-with-limit"),
    ],
)
def test_an_argument_out_of_its_range_is_refused_as_an_invalid_argument_naming_it(
    arguments: dict[str, Any], named: str, two_generations: Path
) -> None:
    result = diagnose_over_mcp(**arguments)

    assert error_code(result) == "INVALID_ARGUMENT", result.payload
    assert named in error_text(result), result.payload


def test_a_generation_with_no_folder_is_refused_naming_it_and_the_call_that_lists_them(
    two_generations: Path,
) -> None:
    result = diagnose_over_mcp(generation=7)

    assert error_code(result) == "INVALID_ARGUMENT", result.payload
    assert "7" in error_text(result) and "generation" in error_text(result), result.payload


def test_with_no_vault_configured_the_call_answers_not_configured(unconfigured_env: Path) -> None:
    assert error_code(diagnose_over_mcp()) == "NOT_CONFIGURED"


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------

SAME_ARGUMENTS = [
    pytest.param(("--topic", TOPIC), {}, id="defaults"),
    pytest.param(("--topic", TOPIC, "--limit", "1"), {"limit": 1}, id="limit"),
    pytest.param(("--topic", TOPIC, "--generation", "1"), {"generation": 1}, id="generation"),
    pytest.param(("--topic", TOPIC, "--vault", "main"), {"vault": "main"}, id="named-vault"),
]


@pytest.mark.parametrize(("flags", "arguments"), SAME_ARGUMENTS)
def test_json_prints_exactly_the_object_the_mcp_call_answers_for_the_same_arguments(
    flags: tuple[str, ...], arguments: dict[str, Any], two_generations: Path
) -> None:
    printed = diagnose_from_cli(*flags, "--json")
    answered = diagnose_over_mcp(**arguments)
    assert not answered.is_error, answered.payload

    assert printed.exit_code == 0, command_text(printed)
    assert json.loads(printed.stdout) == _data(answered.payload)


def line_holding(text: str, *tokens: str) -> str | None:
    """The first line of ``text`` that holds every token, if one does."""
    return next((line for line in text.splitlines() if all(t in line for t in tokens)), None)


def test_the_table_prints_a_generations_means_to_three_decimals_on_its_line(
    two_generations: Path,
) -> None:
    table = diagnose_from_cli("--topic", TOPIC)
    # q-zulu: recall 1, rank 2; q-alpha: recall 0.5, rank 1; q-mike: recall 1, rank 3.
    recall, mrr = f"{(1 + 0.5 + 1) / 3:.3f}", f"{(0.5 + 1 + 1 / 3) / 3:.3f}"

    assert line_holding(table.stdout, recall, mrr) is not None, command_text(table)


def test_the_table_prints_a_skipped_generation_as_skipped_with_its_reason(
    two_generations: Path,
) -> None:
    table = diagnose_from_cli("--topic", TOPIC)

    assert line_holding(table.stdout, "2", "skipped", "manifest_unreadable") is not None, (
        command_text(table)
    )


@pytest.mark.parametrize(
    ("question_id", "outcome"),
    [("q-zulu", "full_marks"), ("q-alpha", "synthesis_wrong"), ("q-mike", "synthesis_wrong")],
)
def test_the_table_of_a_named_generation_prints_each_question_with_its_outcome(
    question_id: str, outcome: str, two_generations: Path
) -> None:
    table = diagnose_from_cli("--topic", TOPIC, "--generation", "1")

    assert line_holding(table.stdout, question_id, outcome) is not None, command_text(table)


def test_an_answer_that_lists_a_skipped_generation_exits_0(two_generations: Path) -> None:
    run = diagnose_from_cli("--topic", TOPIC)

    assert run.exit_code == 0, command_text(run)


@pytest.mark.parametrize(
    ("flags", "named"),
    [
        pytest.param(("--limit", "0"), "--limit", id="limit-0"),
        pytest.param(("--limit", "101"), "--limit", id="limit-101"),
        pytest.param(("--generation", "0"), "--generation", id="generation-0"),
        pytest.param(("--generation", "1", "--limit", "5"), "--limit", id="both"),
    ],
)
def test_a_flag_out_of_its_range_exits_2_naming_it(
    flags: tuple[str, ...], named: str, two_generations: Path
) -> None:
    run = diagnose_from_cli("--topic", TOPIC, *flags)

    assert (run.exit_code, named in run.stderr) == (2, True), command_text(run)


@pytest.mark.parametrize(
    ("flags", "named"),
    [
        pytest.param(("--topic", "no-such-topic"), "no-such-topic", id="unknown-topic"),
        pytest.param(("--topic", TOPIC, "--generation", "7"), "7", id="generation-with-no-folder"),
    ],
)
def test_what_the_vault_does_not_hold_exits_1_with_its_message_on_standard_error(
    flags: tuple[str, ...], named: str, two_generations: Path
) -> None:
    run = diagnose_from_cli(*flags)

    assert (run.exit_code, run.stdout, named in run.stderr) == (1, "", True), command_text(run)


def test_with_no_vault_configured_the_command_exits_3(unconfigured_env: Path) -> None:
    run = diagnose_from_cli("--topic", TOPIC)

    assert run.exit_code == 3, command_text(run)


def test_a_vault_flag_naming_no_configured_vault_exits_3(two_generations: Path) -> None:
    run = diagnose_from_cli("--topic", TOPIC, "--vault", "no-such-vault")

    assert run.exit_code == 3, command_text(run)


def test_the_help_lists_every_flag_of_the_command(isolated_home: Path) -> None:
    exit_code, entries = diagnose_help()

    assert exit_code == 0
    assert {"--topic", "--vault", "--generation", "--limit", "--json"} <= {e.flag for e in entries}


@pytest.mark.parametrize("flag", ["--vault", "--generation", "--limit", "--json"])
def test_the_help_states_the_default_of_each_optional_flag(flag: str, isolated_home: Path) -> None:
    _, entries = diagnose_help()
    texts = {entry.flag: entry.text for entry in entries}

    assert "default" in texts.get(flag, "").lower(), texts


def test_the_help_states_the_window_of_100_generations_as_the_limits_default(
    isolated_home: Path,
) -> None:
    _, entries = diagnose_help()

    assert "100" in {entry.flag: entry.text for entry in entries}.get("--limit", ""), entries
