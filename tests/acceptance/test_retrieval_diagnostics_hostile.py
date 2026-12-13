"""Acceptance: hostile vault data never fails a call, closes a session or depends on the machine.

Four guarantees hold by how the diagnostic reads, not by a list of odd cases:

- Text that cannot be encoded as UTF-8 (a lone surrogate, which a JSON record holds as
  an escape) is carried as the six characters of its escape written out, in every
  field and in the text form of the answer alike, over MCP's real stdio transport,
  and the session goes on answering; the command prints the same.
- A failure to read one generation's files or objects is that generation's reason,
  never the call's failure, and the answer holds no path of the machine.
- Whether a cited page exists is read from one listing of the topic's tree at the
  commit, so a name holding a line break is judged like any other and costs no git
  process of its own; a tree git cannot list in full as UTF-8 text makes its
  generation unavailable.
- Git's text and the golden set are read as UTF-8 whatever the locale of the process.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from drivers.diagnostics import (
    ASCII_LOCALE,
    EVAL_RUNS,
    Corpus,
    Question,
    TreeEntry,
    call_over_stdio,
    commit_corpus_holding,
    commit_generation,
    diagnose_from_cli,
    diagnostics,
    diagnostics_request,
    everything_a_call_brings_back,
    git_processes_started,
    golden_set_text_escaped,
    manifest,
    record_generation,
    rows_by_id,
    source,
    stdio_answer,
    stdio_text_answer,
)
from drivers.entry_points import TOPIC
from drivers.evaluations import command_text
from drivers.vault_damage import (
    commit_corpus_holding_a_name_not_utf8,
    commit_corpus_off_the_branch,
    damage_commit_object,
    remove_an_object_below_the_topics_tree,
)

ELSEWHERE = (source("elsewhere"),)


def lost_marks_citing(question_id: str, *names: str) -> Question:
    """A question that lost marks and whose trace holds none of the pages it cites."""
    return Question(question_id, cites=names, trace=ELSEWHERE, qa_accuracy=0.5)


def holds_no_path_of_the_machine(text: str, tmp_path: Path) -> bool:
    """No spelling of the test's folder, where the vault and the home lie, appears in ``text``."""
    return all(spelling not in text for spelling in {str(tmp_path), str(tmp_path.resolve())})


# ---------------------------------------------------------------------------
# Text no transport can carry, over the real stdio transport and on the command line
# ---------------------------------------------------------------------------

SURROGATE = "\udcff"
#: The six characters a lone surrogate is written out as: a backslash, u, four hex digits.
ESCAPED = "\\udcff"
ODD_QUESTION = f"Is {SURROGATE} carried?"

SURROGATE_QUESTIONS = [
    Question("in-the-question", cites=("page-a",), trace=("page-a",)),
    Question(f"in-the-id-{SURROGATE}", cites=("page-a",), trace=("page-a",)),
    Question("in-the-trace", cites=("page-a",), trace=(f"page-{SURROGATE}", "page-a")),
    lost_marks_citing("in-a-cited-page", f"page-{SURROGATE}"),
]

#: What each row carries, every lone surrogate written out as its escape.
CARRIED_ROWS: list[dict[str, Any]] = [
    {
        "id": "in-the-question",
        "question": f"Is {ESCAPED} carried?",
        "cited_pages": ["page-a"],
        "absent_pages": [],
        "trace": ["page-a"],
        "rank": 1,
        "outcome": "full_marks",
    },
    {
        "id": f"in-the-id-{ESCAPED}",
        "question": f"What does the wiki say about in-the-id-{ESCAPED}?",
        "cited_pages": ["page-a"],
        "absent_pages": [],
        "trace": ["page-a"],
        "rank": 1,
        "outcome": "full_marks",
    },
    {
        "id": "in-the-trace",
        "question": "What does the wiki say about in-the-trace?",
        "cited_pages": ["page-a"],
        "absent_pages": [],
        "trace": [f"page-{ESCAPED}", "page-a"],
        "rank": 2,
        "outcome": "full_marks",
    },
    {
        "id": "in-a-cited-page",
        "question": "What does the wiki say about in-a-cited-page?",
        "cited_pages": [f"page-{ESCAPED}"],
        "absent_pages": [f"page-{ESCAPED}"],
        "trace": [source("elsewhere")],
        "rank": None,
        "outcome": "knowledge_absent",
    },
]


@pytest.fixture
def records_holding_lone_surrogates(vault_config: Path, template_vault: Path) -> Path:
    """Generation 1, whose golden set and manifest hold lone surrogates as JSON escapes."""
    corpus = commit_corpus_holding(
        template_vault,
        SURROGATE_QUESTIONS,
        [TreeEntry("page-a.md", "file")],
        golden_text=golden_set_text_escaped(SURROGATE_QUESTIONS),
    )
    body = manifest(1, SURROGATE_QUESTIONS, corpus)
    body["per_example"][0]["question"] = ODD_QUESTION
    commit_generation(template_vault, 1, body)
    return template_vault


def carried(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The fields of each row this scenario writes odd text into, escapes read in one case."""
    rows = answer["generations"][0]["per_question"]
    return [{field: _lower_escapes(row[field]) for field in CARRIED_ROWS[0]} for row in rows]


def _lower_escapes(value: Any) -> Any:
    """The same value with the hexadecimal digits of every written-out escape in lower case."""
    if isinstance(value, str):
        return re.sub(r"\\u[0-9A-Fa-f]{4}", lambda found: found.group(0).lower(), value)
    if isinstance(value, list):
        return [_lower_escapes(item) for item in value]
    return value


def test_over_stdio_a_named_generation_carries_each_lone_surrogate_as_its_escape_written_out(
    records_holding_lone_surrogates: Path, tmp_path: Path
) -> None:
    (detail,) = call_over_stdio([diagnostics_request(generation=1)], tmp_path)

    assert carried(stdio_answer(detail)) == CARRIED_ROWS


def test_over_stdio_the_text_form_of_the_answer_carries_the_same_escapes(
    records_holding_lone_surrogates: Path, tmp_path: Path
) -> None:
    (detail,) = call_over_stdio([diagnostics_request(generation=1)], tmp_path)

    assert carried(stdio_text_answer(detail)) == CARRIED_ROWS


def test_over_stdio_the_session_answers_a_later_call_after_one_carrying_such_text(
    records_holding_lone_surrogates: Path, tmp_path: Path
) -> None:
    _, later = call_over_stdio([diagnostics_request(generation=1), diagnostics_request()], tmp_path)

    assert [entry["status"] for entry in stdio_answer(later)["generations"]] == ["diagnosed"]


def test_the_commands_json_once_parsed_equals_the_answer_mcp_gives_over_stdio(
    records_holding_lone_surrogates: Path, tmp_path: Path
) -> None:
    (detail,) = call_over_stdio([diagnostics_request(generation=1)], tmp_path)
    printed = diagnose_from_cli("--topic", TOPIC, "--generation", "1", "--json")

    assert printed.exit_code == 0, command_text(printed)
    assert json.loads(printed.stdout) == stdio_answer(detail)


def test_the_commands_table_writes_a_lone_surrogate_out_as_its_escape(
    records_holding_lone_surrogates: Path,
) -> None:
    table = diagnose_from_cli("--topic", TOPIC, "--generation", "1")

    assert table.exit_code == 0, command_text(table)
    assert f"in-the-id-{ESCAPED}" in _lower_escapes(table.stdout), command_text(table)


# ---------------------------------------------------------------------------
# One generation's files or objects that cannot be read
# ---------------------------------------------------------------------------

QUESTIONS = [
    Question("first", cites=("page-a",), trace=("page-a", "page-b")),
    Question("second", cites=("page-b",), trace=("page-c",), qa_accuracy=0.5),
]
GEN_2 = f"{EVAL_RUNS}/gen-2"


@pytest.fixture
def permissions_to_restore() -> Any:
    """Paths whose permissions a scenario takes away, given back when it ends."""
    taken: list[Path] = []
    yield taken
    for path in taken:
        path.chmod(0o755)


def requires_permissions_that_bind() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("the process runs as root, for whom permissions do not bind")


def _a_folder_the_process_may_not_search(vault: Path, corpus: Corpus, taken: list[Path]) -> None:
    requires_permissions_that_bind()
    commit_generation(vault, 2, manifest(2, QUESTIONS, corpus))
    taken.append(vault / GEN_2)
    (vault / GEN_2).chmod(0o600)


def _a_manifest_the_process_may_not_read(vault: Path, corpus: Corpus, taken: list[Path]) -> None:
    requires_permissions_that_bind()
    commit_generation(vault, 2, manifest(2, QUESTIONS, corpus))
    taken.append(vault / GEN_2 / "manifest.json")
    (vault / GEN_2 / "manifest.json").chmod(0o000)


def _a_damaged_commit(vault: Path, corpus: Corpus, taken: list[Path]) -> None:
    named = commit_corpus_off_the_branch(vault, QUESTIONS)
    commit_generation(vault, 2, manifest(2, QUESTIONS, named))
    damage_commit_object(vault, named)


def _a_tree_with_an_object_missing_below_the_topic(
    vault: Path, corpus: Corpus, taken: list[Path]
) -> None:
    named = commit_corpus_off_the_branch(vault, QUESTIONS)
    commit_generation(vault, 2, manifest(2, QUESTIONS, named))
    remove_an_object_below_the_topics_tree(vault, named)


def _a_tree_holding_a_name_not_utf8(vault: Path, corpus: Corpus, taken: list[Path]) -> None:
    named = commit_corpus_holding_a_name_not_utf8(vault, QUESTIONS)
    commit_generation(vault, 2, manifest(2, QUESTIONS, named))


Unreadable = Callable[[Path, Corpus, list[Path]], None]

ONE_GENERATION_UNREADABLE = [
    pytest.param(_a_folder_the_process_may_not_search, "manifest_unreadable", id="unsearchable"),
    pytest.param(_a_manifest_the_process_may_not_read, "manifest_unreadable", id="unreadable"),
    pytest.param(_a_damaged_commit, "commit_unavailable", id="a-damaged-commit"),
    pytest.param(
        _a_tree_with_an_object_missing_below_the_topic,
        "commit_unavailable",
        id="a-tree-with-an-object-missing-below-the-topic",
    ),
    pytest.param(
        _a_tree_holding_a_name_not_utf8, "commit_unavailable", id="a-tree-holding-a-name-not-utf8"
    ),
]


@pytest.mark.parametrize(("unreadable", "reason"), ONE_GENERATION_UNREADABLE)
def test_one_generation_that_cannot_be_read_is_skipped_and_the_others_are_diagnosed(
    unreadable: Unreadable,
    reason: str,
    vault_config: Path,
    template_vault: Path,
    permissions_to_restore: list[Path],
) -> None:
    corpus = record_generation(template_vault, 1, QUESTIONS)
    commit_generation(template_vault, 3, manifest(3, QUESTIONS, corpus))
    unreadable(template_vault, corpus, permissions_to_restore)

    listed = [
        (entry["generation"], entry["status"], entry.get("reason"))
        for entry in diagnostics()["generations"]
    ]

    assert listed == [(1, "diagnosed", None), (2, "skipped", reason), (3, "diagnosed", None)]


@pytest.mark.parametrize(("unreadable", "reason"), ONE_GENERATION_UNREADABLE)
def test_an_answer_listing_a_generation_that_cannot_be_read_holds_no_path_of_the_machine(
    unreadable: Unreadable,
    reason: str,
    vault_config: Path,
    template_vault: Path,
    permissions_to_restore: list[Path],
    tmp_path: Path,
) -> None:
    corpus = record_generation(template_vault, 1, QUESTIONS)
    unreadable(template_vault, corpus, permissions_to_restore)

    reply = everything_a_call_brings_back()

    assert holds_no_path_of_the_machine(reply, tmp_path), reply


# ---------------------------------------------------------------------------
# Existence by one listing: names holding line breaks, and the git processes a call starts
# ---------------------------------------------------------------------------

LINE_BREAKS = ("\n", "\r", "\r\n")
#: Names holding a line break of each kind in turn; the even ones are committed, the odd ones not.
BROKEN_NAMES = [f"page{LINE_BREAKS[index % 3]}{index}" for index in range(24)]
COMMITTED = BROKEN_NAMES[::2]
GENERATIONS = 3
#: A generation starts at most three git processes, whatever its golden set cites.
GIT_PROCESSES_PER_GENERATION = 3


def citing_one_name_each(names: list[str]) -> list[Question]:
    return [lost_marks_citing(f"citing-{index}", name) for index, name in enumerate(names)]


def judged_as_any_other_name() -> dict[str, tuple[list[str], str]]:
    """Present (not retrieved) when its file is committed, absent (knowledge absent) otherwise."""
    present: tuple[list[str], str] = ([], "not_retrieved")
    absent = "knowledge_absent"
    return {
        f"citing-{index}": present if name in COMMITTED else ([name], absent)
        for index, name in enumerate(BROKEN_NAMES)
    }


@pytest.fixture
def generations_citing_names_with_line_breaks(vault_config: Path, template_vault: Path) -> Path:
    questions = citing_one_name_each(BROKEN_NAMES)
    entries = [TreeEntry(f"{name}.md", "file") for name in COMMITTED]
    corpus = commit_corpus_holding(template_vault, questions, entries)
    for generation in range(1, GENERATIONS + 1):
        commit_generation(template_vault, generation, manifest(generation, questions, corpus))
    return template_vault


def test_names_holding_line_breaks_are_judged_present_or_absent_like_any_other(
    generations_citing_names_with_line_breaks: Path,
) -> None:
    judged = {
        question_id: (row["absent_pages"], row["outcome"])
        for question_id, row in rows_by_id(1).items()
    }

    assert judged == judged_as_any_other_name()


def test_a_window_citing_many_names_with_line_breaks_starts_at_most_three_git_processes_a_generation(
    generations_citing_names_with_line_breaks: Path,
) -> None:
    with git_processes_started() as started:
        answer = diagnostics()

    assert [entry["status"] for entry in answer["generations"]] == ["diagnosed"] * GENERATIONS
    assert len(started) <= GIT_PROCESSES_PER_GENERATION * GENERATIONS, started


# ---------------------------------------------------------------------------
# The locale of the process
# ---------------------------------------------------------------------------

ACCENTED = unicodedata.normalize("NFC", "café-page")
NEVER_WRITTEN = unicodedata.normalize("NFC", "naïve-page")
LOCALE_QUESTIONS = [
    lost_marks_citing("cites-a-page-the-commit-holds", ACCENTED),
    lost_marks_citing("cites-a-page-the-commit-lacks", NEVER_WRITTEN),
]


@pytest.fixture
def non_ascii_names_and_golden_text(vault_config: Path, template_vault: Path) -> Path:
    """A golden set whose bytes hold non-ASCII text, and a page whose name holds a non-ASCII letter."""
    corpus = commit_corpus_holding(
        template_vault, LOCALE_QUESTIONS, [TreeEntry(f"{ACCENTED}.md", "file")]
    )
    commit_generation(template_vault, 1, manifest(1, LOCALE_QUESTIONS, corpus))
    return template_vault


def test_with_a_locale_that_is_not_utf8_a_non_ascii_page_is_found_and_the_golden_set_verifies(
    non_ascii_names_and_golden_text: Path,
) -> None:
    printed = diagnose_from_cli(
        "--topic", TOPIC, "--generation", "1", "--json", locale=ASCII_LOCALE
    )

    assert printed.exit_code == 0, command_text(printed)
    (generation,) = json.loads(printed.stdout)["generations"]
    assert generation["status"] == "diagnosed", generation
    assert {
        row["id"]: (row["cited_pages"], row["absent_pages"], row["outcome"])
        for row in generation["per_question"]
    } == {
        "cites-a-page-the-commit-holds": ([ACCENTED], [], "not_retrieved"),
        "cites-a-page-the-commit-lacks": ([NEVER_WRITTEN], [NEVER_WRITTEN], "knowledge_absent"),
    }
