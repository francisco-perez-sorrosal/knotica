"""The diagnostic's reader against a scratch vault with real git history.

Each test commits what an evaluation leaves in a vault (the topic's pages and its
frozen golden set at one commit, then a generation's ``manifest.json`` naming that
commit) and reads it back, so every git read runs against git itself. A spy on
``VaultVcs._run`` counts the processes a read starts, because the reader's cost is a
claim of its design and is asserted here, not assumed.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import TopicNotFoundError, page_path
from knotica.core.retrieval_diagnostics import Window
from knotica.core.retrieval_diagnostics_read import (
    DEFAULT_DIAGNOSTICS_LIMIT,
    MAX_DIAGNOSTICS_LIMIT,
    read_diagnostics,
    refused_argument,
)
from knotica.core.vcs import VaultVcs
from knotica.evals.golden import golden_dataset_path
from knotica.store import LocalFSStore
from support.diagnostic_history import (
    TOPIC,
    Corpus,
    commit_all,
    commit_corpus,
    diagnosed,
    entry,
    golden_text,
    manifest,
    new_vault,
    read,
    record,
    record_simple,
    skip_reason,
    window,
    write_file,
)
from support.vault import git_head_sha, git_status_porcelain, run_git

LACKING_COMMIT = "0123456789abcdef0123456789abcdef01234567"
#: Far past what ``json`` parses before it raises ``RecursionError``, whatever the limit is set to.
BEYOND_RECURSION_LIMIT = 200_000
NESTED = "[" * BEYOND_RECURSION_LIMIT + "]" * BEYOND_RECURSION_LIMIT
#: Every character ``str.splitlines`` takes for a line break, but the newline itself.
LINE_BREAKS_BUT_NEWLINE = ["\r", "\f", "\v", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]


# --- the scratch vault and what a read costs ----------------------------------


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    return new_vault(tmp_path)


@pytest.fixture
def git_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The git subcommand of every process ``VaultVcs`` starts, in order."""
    calls: list[str] = []
    original = VaultVcs._run

    def spy(self: VaultVcs, arguments: Sequence[str], **options: Any) -> Any:
        calls.append(_subcommand(arguments))
        return original(self, arguments, **options)

    monkeypatch.setattr(VaultVcs, "_run", spy)
    return calls


def _subcommand(arguments: Sequence[str]) -> str:
    """The git subcommand, past every ``-c <setting>`` pair before it."""
    settings = 0
    while arguments[settings] == "-c":
        settings += 2
    return arguments[settings]


# --- the arguments ------------------------------------------------------------


@pytest.mark.parametrize(
    ("generation", "limit", "refused"),
    [
        pytest.param(None, None, None, id="defaults"),
        pytest.param(None, 1, None, id="limit-1"),
        pytest.param(None, MAX_DIAGNOSTICS_LIMIT, None, id="limit-max"),
        pytest.param(None, 0, "limit", id="limit-0"),
        pytest.param(None, MAX_DIAGNOSTICS_LIMIT + 1, "limit", id="limit-over"),
        pytest.param(1, None, None, id="generation-1"),
        pytest.param(0, None, "generation", id="generation-0"),
        pytest.param(-3, None, "generation", id="generation-negative"),
        pytest.param(3, 5, "generation_and_limit", id="both"),
        pytest.param(0, 500, "generation_and_limit", id="both-and-each-out-of-range"),
    ],
)
def test_refused_argument_names_the_one_argument_a_call_gets_wrong(
    generation: int | None, limit: int | None, refused: str | None
) -> None:
    assert refused_argument(generation, limit) == refused


def test_the_window_defaults_to_the_newest_hundred_generations() -> None:
    assert (DEFAULT_DIAGNOSTICS_LIMIT, MAX_DIAGNOSTICS_LIMIT) == (100, 100)


@pytest.mark.parametrize("limit", [0, MAX_DIAGNOSTICS_LIMIT + 1])
def test_a_limit_outside_its_bounds_is_a_programming_error(vault: Path, limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        read(vault, limit=limit)


# --- the window ---------------------------------------------------------------


def test_generations_are_ordered_by_number_not_by_folder_name(vault: Path) -> None:
    record_simple(vault, 10, 2, 9)

    assert [e.generation for e in window(vault).entries] == [2, 9, 10]


def test_folders_not_named_as_a_generation_are_not_listed(vault: Path) -> None:
    corpus = record_simple(vault, 1)
    for name in ("gen-0", "gen-007", "gen-", "baseline", "gen-1a"):
        record(vault, name, manifest(corpus, [entry("q1", ["alpha"])]))

    assert [e.generation for e in window(vault).entries] == [1]


def test_the_window_keeps_the_newest_generations_and_says_older_ones_exist(vault: Path) -> None:
    record_simple(vault, 2, 9, 10)

    answer = window(vault, limit=2)

    assert ([e.generation for e in answer.entries], answer.has_more) == ([9, 10], True)


def test_a_window_holding_every_generation_has_nothing_more(vault: Path) -> None:
    record_simple(vault, 2, 9, 10)

    answer = window(vault, limit=3)

    assert ([e.generation for e in answer.entries], answer.has_more) == ([2, 9, 10], False)


def test_a_topic_with_no_eval_runs_folder_is_an_empty_window(vault: Path) -> None:
    assert window(vault) == Window(topic=TOPIC, entries=(), has_more=False)


def test_a_topic_the_vault_does_not_hold_is_refused(vault: Path) -> None:
    with pytest.raises(TopicNotFoundError):
        read_diagnostics(LocalFSStore(vault), VaultVcs(vault), "elsewhere")


def test_one_unreadable_generation_does_not_hide_the_others(vault: Path) -> None:
    record_simple(vault, 1, 3)
    record(vault, 2, "{not json")

    entries = window(vault).entries

    assert [type(e).__name__ for e in entries] == ["Diagnosed", "Skipped", "Diagnosed"]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(NESTED, id="nested-at-the-top"),
        pytest.param(f'{{"per_example": [{{"pages": {NESTED}}}]}}', id="nested-in-a-trace"),
    ],
)
def test_a_manifest_nested_beyond_the_interpreter_limit_hides_no_other_generation(
    vault: Path, text: str
) -> None:
    corpus = record_simple(vault, 1)
    record(vault, 2, text)
    record(vault, 3, manifest(corpus, [entry("q1", ["alpha"])]))

    entries = window(vault).entries

    assert [type(e).__name__ for e in entries] == ["Diagnosed", "Skipped", "Diagnosed"]
    assert skip_reason(vault, 2) == "manifest_unreadable"


def test_a_golden_set_nested_beyond_the_interpreter_limit_hides_no_other_generation(
    vault: Path,
) -> None:
    record_simple(vault, 1)
    nested = commit_corpus(vault, {}, golden=(NESTED + "\n").encode("utf-8"))
    record(vault, 2, manifest(nested, [entry("q1")]))

    entries = window(vault).entries

    assert [type(e).__name__ for e in entries] == ["Diagnosed", "Skipped"]
    assert skip_reason(vault, 2) == "golden_set_unavailable"


# --- one generation whose files or objects cannot be read ------------------------

ONLY_HERE = "only-here"


@pytest.fixture
def permissions_to_restore() -> Iterator[list[Path]]:
    """Paths whose permissions a test takes away, given back when it ends."""
    taken: list[Path] = []
    yield taken
    for path in taken:
        path.chmod(0o755)


def _permissions_bind() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("the process runs as root, for whom permissions do not bind")


def _loose_object(repo: Path, sha: str) -> Path:
    stored = repo / ".git" / "objects" / sha[:2] / sha[2:]
    if not stored.is_file():
        pytest.skip(f"git keeps object {sha} in a pack here, so it cannot be damaged alone")
    return stored


def _unsearchable_folder(repo: Path, corpus: Corpus, taken: list[Path]) -> None:
    _permissions_bind()
    record(repo, 2, manifest(corpus, [entry("q1", ["alpha"])]))
    folder = repo / f"{TOPIC}/.knotica/eval-runs/gen-2"
    taken.append(folder)
    folder.chmod(0o600)


def _unreadable_manifest(repo: Path, corpus: Corpus, taken: list[Path]) -> None:
    _permissions_bind()
    record(repo, 2, manifest(corpus, [entry("q1", ["alpha"])]))
    stored = repo / f"{TOPIC}/.knotica/eval-runs/gen-2/manifest.json"
    taken.append(stored)
    stored.chmod(0o000)


def _damaged_commit(repo: Path, corpus: Corpus, taken: list[Path]) -> None:
    write_file(repo, f"{TOPIC}/{ONLY_HERE}.md", "# only in this commit\n")
    named = commit_corpus(repo, {"q1": ["alpha"]})
    record(repo, 2, manifest(named, [entry("q1", ["alpha"])]))
    stored = _loose_object(repo, named.sha)
    stored.chmod(0o644)
    stored.write_bytes(b"this is not a compressed git object\n")


def _object_missing_below_the_topic(repo: Path, corpus: Corpus, taken: list[Path]) -> None:
    named = commit_corpus(repo, {"q1": ["alpha"]}, pages=[f"{ONLY_HERE}/page"])
    record(repo, 2, manifest(named, [entry("q1", ["alpha"])]))
    tree = run_git(repo, "rev-parse", f"{named.sha}:{TOPIC}/{ONLY_HERE}").strip()
    _loose_object(repo, tree).unlink()


Unreadable = Callable[[Path, Corpus, list[Path]], None]

ONE_GENERATION_UNREADABLE = [
    pytest.param(_unsearchable_folder, "manifest_unreadable", id="a-folder-it-may-not-search"),
    pytest.param(_unreadable_manifest, "manifest_unreadable", id="a-manifest-it-may-not-read"),
    pytest.param(_damaged_commit, "commit_unavailable", id="a-damaged-commit"),
    pytest.param(
        _object_missing_below_the_topic, "commit_unavailable", id="an-object-missing-below"
    ),
]


@pytest.mark.parametrize(("unreadable", "reason"), ONE_GENERATION_UNREADABLE)
def test_a_generation_that_cannot_be_read_is_skipped_for_its_reason_and_hides_no_other(
    vault: Path, permissions_to_restore: list[Path], unreadable: Unreadable, reason: str
) -> None:
    corpus = record_simple(vault, 1, 3)
    unreadable(vault, corpus, permissions_to_restore)

    entries = window(vault).entries

    assert [(e.generation, type(e).__name__, getattr(e, "reason", None)) for e in entries] == [
        (1, "Diagnosed", None),
        (2, "Skipped", reason),
        (3, "Diagnosed", None),
    ]


def test_a_tree_that_cannot_be_listed_reads_commit_unavailable_whatever_the_golden_set_holds(
    vault: Path,
) -> None:
    named = commit_corpus(vault, {"q1": ["alpha"]}, pages=[f"{ONLY_HERE}/page"])
    record(vault, 1, manifest(named, [entry("q1", ["alpha"])], dataset_sha256="0" * 64))
    tree = run_git(vault, "rev-parse", f"{named.sha}:{TOPIC}/{ONLY_HERE}").strip()
    _loose_object(vault, tree).unlink()

    assert skip_reason(vault, 1) == "commit_unavailable"


@pytest.mark.parametrize(("unreadable", "reason"), ONE_GENERATION_UNREADABLE)
def test_an_answer_listing_a_generation_that_cannot_be_read_holds_no_path_of_the_machine(
    vault: Path, permissions_to_restore: list[Path], unreadable: Unreadable, reason: str
) -> None:
    corpus = record_simple(vault, 1)
    unreadable(vault, corpus, permissions_to_restore)

    answers = [window(vault), read(vault, generation=2)]

    assert str(vault) not in repr(answers)
    assert str(vault.resolve()) not in repr(answers)


# --- the detail form ----------------------------------------------------------


def test_a_named_generation_is_read_alone_with_a_row_per_question(vault: Path) -> None:
    corpus = commit_corpus(vault, {"q1": ["alpha"], "q2": ["beta"]}, pages=["alpha", "beta"])
    record(vault, 1, manifest(corpus, [entry("q1", ["alpha"]), entry("q2", ["gamma"], qa=0.5)]))
    record_simple(vault, 2)

    found = diagnosed(vault, 1)

    assert [(row.entry.id, row.outcome) for row in found.rows] == [
        ("q1", "full_marks"),
        ("q2", "not_retrieved"),
    ]


def test_a_named_generation_with_no_folder_is_refused_naming_it(vault: Path) -> None:
    record_simple(vault, 1)

    with pytest.raises(KnoticaError) as refused:
        read(vault, generation=7)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert "generation 7" in refused.value.message and TOPIC in refused.value.message
    assert "without generation" in refused.value.fix


def test_a_named_generation_of_a_topic_with_no_eval_runs_is_refused(vault: Path) -> None:
    with pytest.raises(KnoticaError) as refused:
        read(vault, generation=1)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT


def test_a_named_generation_that_cannot_be_read_answers_its_reason(vault: Path) -> None:
    record(vault, 4, "{not json")

    assert skip_reason(vault, 4) == "manifest_unreadable"


# --- each reason a generation is skipped ----------------------------------------


def test_a_folder_with_no_manifest_is_unreadable(vault: Path) -> None:
    record(vault, 1, None)

    assert skip_reason(vault, 1) == "manifest_unreadable"


def test_a_manifest_holding_no_trace_is_no_trace(vault: Path) -> None:
    corpus = record_simple(vault)
    record(vault, 1, manifest(corpus, [entry("q1", ["alpha"])], manifest_schema_version=1))

    assert skip_reason(vault, 1) == "no_trace"


def test_a_commit_the_repository_lacks_is_commit_unavailable(vault: Path) -> None:
    corpus = record_simple(vault)
    record(vault, 1, manifest(corpus, [entry("q1")], corpus_ref=f"git:{LACKING_COMMIT}"))

    assert skip_reason(vault, 1) == "commit_unavailable"


def test_a_corpus_ref_naming_a_tree_is_commit_unavailable(vault: Path) -> None:
    corpus = record_simple(vault)
    tree = run_git(vault, "rev-parse", f"{corpus.sha}^{{tree}}").strip()
    record(vault, 1, manifest(corpus, [entry("q1")], corpus_ref=f"git:{tree}"))

    assert skip_reason(vault, 1) == "commit_unavailable"


def test_a_commit_without_a_golden_set_is_golden_set_unavailable(vault: Path) -> None:
    corpus = record_simple(vault)
    record(vault, 1, manifest(corpus, [entry("q1")], corpus_ref=f"git:{_scaffold(vault)}"))

    assert skip_reason(vault, 1) == "golden_set_unavailable"


def test_a_golden_set_whose_digest_differs_is_golden_set_unavailable(vault: Path) -> None:
    corpus = record_simple(vault)
    record(vault, 1, manifest(corpus, [entry("q1")], dataset_sha256="0" * 64))

    assert skip_reason(vault, 1) == "golden_set_unavailable"


def test_a_golden_line_that_is_not_a_record_is_golden_set_unavailable(vault: Path) -> None:
    corpus = commit_corpus(vault, {}, golden=b'{"id": "q1"}\n')
    record(vault, 1, manifest(corpus, [entry("q1")]))

    assert skip_reason(vault, 1) == "golden_set_unavailable"


def test_a_golden_set_that_is_not_utf8_text_is_golden_set_unavailable(vault: Path) -> None:
    corpus = commit_corpus(vault, {}, golden=b"\xff\xfe not text\n")
    record(vault, 1, manifest(corpus, [entry("q1")]))

    assert skip_reason(vault, 1) == "golden_set_unavailable"


def test_when_two_reasons_apply_the_first_listed_is_given(vault: Path) -> None:
    corpus = record_simple(vault)
    lacking = {"corpus_ref": f"git:{LACKING_COMMIT}", "dataset_sha256": "0" * 64}
    record(vault, 1, manifest(corpus, [entry("q1")], **lacking))
    record(vault, 2, manifest(corpus, [entry("q1")], manifest_schema_version=1, **lacking))

    assert (skip_reason(vault, 1), skip_reason(vault, 2)) == ("commit_unavailable", "no_trace")


# --- read at the generation's own commit ---------------------------------------


def test_a_golden_set_frozen_again_later_does_not_change_an_earlier_generation(
    vault: Path,
) -> None:
    corpus = commit_corpus(vault, {"q1": ["alpha"]}, pages=["alpha", "beta"])
    record(vault, 1, manifest(corpus, [entry("q1", ["beta"], qa=0.5)]))
    commit_corpus(vault, {"q1": ["beta"]})

    (row,) = diagnosed(vault, 1).rows

    assert (row.cited_pages, row.outcome) == (("alpha",), "not_retrieved")


def test_a_page_ingested_after_an_evaluation_is_still_absent_at_its_commit(vault: Path) -> None:
    corpus = commit_corpus(vault, {"q1": ["alpha"]})
    record(vault, 1, manifest(corpus, [entry("q1", ["other"], qa=0.0)]))
    write_file(vault, page_path(TOPIC, "alpha"), "# alpha\n")
    commit_all(vault, "ingest alpha")

    (row,) = diagnosed(vault, 1).rows

    assert (row.absent_pages, row.outcome) == (("alpha",), "knowledge_absent")


def test_non_ascii_golden_text_verifies_and_names_its_pages(vault: Path) -> None:
    corpus = commit_corpus(vault, {"qé": ["café", "日本"]}, pages=["café"])
    record(vault, 1, manifest(corpus, [entry("qé", ["日本"], cite=0.5)]))

    (row,) = diagnosed(vault, 1).rows

    assert (row.cited_pages, row.absent_pages, row.outcome) == (
        ("café", "日本"),
        ("日本",),
        "synthesis_wrong",
    )


def test_a_cited_name_that_cannot_be_a_page_is_absent(vault: Path) -> None:
    corpus = commit_corpus(vault, {"q1": ["../escape", ".hidden", "line\nbreak"]})
    record(vault, 1, manifest(corpus, [entry("q1", [], qa=0.0)]))

    (row,) = diagnosed(vault, 1).rows

    assert (row.absent_pages, row.outcome) == (row.cited_pages, "knowledge_absent")


@pytest.mark.parametrize("character", LINE_BREAKS_BUT_NEWLINE)
def test_a_cited_name_holding_a_line_break_other_than_newline_is_absent_and_hides_nothing(
    vault: Path, character: str
) -> None:
    name = f"odd{character}name"
    # The harness's loader splits a golden file on every line break, so the character
    # reaches the name only as the JSON escape for it.
    escaped = golden_text({"q1": ["alpha", name]}).replace(character, f"\\u{ord(character):04x}")
    corpus = commit_corpus(vault, {}, pages=["alpha"], golden=escaped.encode("utf-8"))
    record(vault, 1, manifest(corpus, [entry("q1", ["alpha"])]))
    record(vault, 2, manifest(corpus, [entry("q1", ["alpha"])]))

    (row,) = diagnosed(vault, 1).rows

    assert [type(e).__name__ for e in window(vault).entries] == ["Diagnosed", "Diagnosed"]
    assert row.absent_pages == (name,)


def test_a_cited_name_no_utf8_text_can_hold_is_absent_and_hides_no_generation(
    vault: Path,
) -> None:
    name = "pa\ud800ge"
    first = commit_corpus(vault, {"q1": ["alpha"]}, pages=["alpha"])
    record(vault, 1, manifest(first, [entry("q1", ["alpha"])]))
    # The harness's loader accepts the JSON escape of a lone surrogate, never the character.
    escaped = golden_text({"q1": ["alpha", name]}).replace(name, "pa\\ud800ge")
    second = commit_corpus(vault, {}, golden=escaped.encode("utf-8"))
    record(vault, 2, manifest(second, [entry("q1", ["alpha"])]))

    entries = window(vault).entries
    (row,) = diagnosed(vault, 2).rows

    assert [type(found).__name__ for found in entries] == ["Diagnosed", "Diagnosed"]
    assert row.absent_pages == (name,)


def test_a_cited_name_holding_a_nul_is_absent_though_the_page_before_it_exists(
    vault: Path,
) -> None:
    corpus = commit_corpus(vault, {"q1": ["alpha\0beyond"]}, pages=["alpha"])
    record(vault, 1, manifest(corpus, [entry("q1", [], qa=0.0)]))

    (row,) = diagnosed(vault, 1).rows

    assert (row.absent_pages, row.outcome) == (("alpha\0beyond",), "knowledge_absent")


#: Names holding each kind of line break; the first of each pair is committed, the other not.
NAMES_WITH_LINE_BREAKS = [
    "held\nlf",
    "gone\nlf",
    "held\rcr",
    "gone\rcr",
    "held\r\ncrlf",
    "gone\r\ncrlf",
]


@pytest.fixture
def cites_names_with_line_breaks(vault: Path) -> Path:
    cites = {f"q{index}": [name] for index, name in enumerate(NAMES_WITH_LINE_BREAKS)}
    held = [name for name in NAMES_WITH_LINE_BREAKS if name.startswith("held")]
    corpus = commit_corpus(vault, cites, pages=held)
    record(vault, 1, manifest(corpus, [entry(question, [], qa=0.0) for question in cites]))
    return vault


def test_a_cited_name_holding_a_line_break_is_judged_like_any_other(
    cites_names_with_line_breaks: Path,
) -> None:
    rows = diagnosed(cites_names_with_line_breaks, 1).rows

    assert [(row.cited_pages, row.outcome) for row in rows] == [
        (("held\nlf",), "not_retrieved"),
        (("gone\nlf",), "knowledge_absent"),
        (("held\rcr",), "not_retrieved"),
        (("gone\rcr",), "knowledge_absent"),
        (("held\r\ncrlf",), "not_retrieved"),
        (("gone\r\ncrlf",), "knowledge_absent"),
    ]


def test_names_with_line_breaks_cost_one_golden_read_and_one_listing(
    cites_names_with_line_breaks: Path, git_calls: list[str]
) -> None:
    diagnosed(cites_names_with_line_breaks, 1)

    assert git_calls == ["cat-file", "ls-tree"]


# --- a topic spelled in another Unicode form than its folder ------------------------

FOLDER_TOPIC = "caf\u00e9"
ASKED_TOPIC = "cafe\u0301"


def _golden_set_under_a_precomposed_topic(repo: Path) -> None:
    """A committed evaluation of ``FOLDER_TOPIC`` whose cited page exists at its commit."""
    golden = golden_text({"q1": ["alpha"]}).encode("utf-8")
    write_file(repo, page_path(FOLDER_TOPIC, "alpha"), "# alpha\n")
    folder_golden = repo / golden_dataset_path(FOLDER_TOPIC)
    folder_golden.parent.mkdir(parents=True, exist_ok=True)
    folder_golden.write_bytes(golden)
    commit_all(repo, "evaluated corpus")
    corpus = Corpus(git_head_sha(repo), hashlib.sha256(golden).hexdigest())
    for number in (1, 2):
        text = json.dumps(manifest(corpus, [entry("q1", ["alpha"])]))
        write_file(repo, f"{FOLDER_TOPIC}/.knotica/eval-runs/gen-{number}/manifest.json", text)
    commit_all(repo, "record generations")


def test_a_topic_asked_in_another_unicode_form_than_its_folder_is_never_diagnosed(
    vault: Path,
) -> None:
    _golden_set_under_a_precomposed_topic(vault)
    folds = (vault / ASKED_TOPIC).exists()  # the filesystem treats both spellings as one folder
    store, history = LocalFSStore(vault), VaultVcs(vault)

    if not folds:  # Linux: the topic is simply not there
        with pytest.raises(TopicNotFoundError):
            read_diagnostics(store, history, ASKED_TOPIC)
        return
    answer = read_diagnostics(store, history, ASKED_TOPIC)
    assert isinstance(answer, Window)
    assert [(type(found).__name__, getattr(found, "reason", None)) for found in answer.entries] == [
        ("Skipped", "golden_set_unavailable")
    ] * 2


# --- a golden set whose lines end in carriage returns ---------------------------------

LINE_ENDINGS = [
    pytest.param("\r\n", id="carriage-return-line-feed"),
    pytest.param("\r", id="lone-carriage-return"),
    pytest.param("mixed", id="mixed"),
]


def _golden_with_endings(ending: str) -> bytes:
    lines = golden_text({"q1": ["alpha"], "q2": ["beta"], "q3": ["alpha", "beta"]}).splitlines()
    mixed = ["\r\n", "\r", "\n"]
    joined = "".join(
        line + (mixed[i % 3] if ending == "mixed" else ending) for i, line in enumerate(lines)
    )
    return joined.encode("utf-8")


def _text_as_the_evaluation_read_it(data: bytes) -> str:
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


@pytest.mark.parametrize("ending", LINE_ENDINGS)
def test_a_golden_set_with_carriage_returns_is_diagnosed_against_the_digest_of_its_text(
    vault: Path, ending: str
) -> None:
    data = _golden_with_endings(ending)
    corpus = commit_corpus(vault, {}, pages=["alpha"], golden=data)
    read_as_scored = _text_as_the_evaluation_read_it(data).encode("utf-8")
    scored = replace(corpus, golden_sha256=hashlib.sha256(read_as_scored).hexdigest())
    record(vault, 1, manifest(scored, [entry("q1", ["alpha"]), entry("q2", ["beta"], qa=0.0)]))

    found = diagnosed(vault, 1)

    assert [(row.entry.id, row.outcome) for row in found.rows] == [
        ("q1", "full_marks"),
        ("q2", "knowledge_absent"),
    ]


@pytest.mark.parametrize("ending", LINE_ENDINGS)
def test_a_golden_set_with_carriage_returns_is_unavailable_against_the_digest_of_its_bytes(
    vault: Path, ending: str
) -> None:
    data = _golden_with_endings(ending)
    corpus = commit_corpus(vault, {}, pages=["alpha"], golden=data)
    assert corpus.golden_sha256 == hashlib.sha256(data).hexdigest()
    record(vault, 1, manifest(corpus, [entry("q1", ["alpha"])]))

    assert skip_reason(vault, 1) == "golden_set_unavailable"


# --- what a read costs and never does -------------------------------------------


def test_each_generation_costs_one_golden_read_and_one_listing(
    vault: Path, git_calls: list[str]
) -> None:
    record_simple(vault, 1, 2, 3)

    window(vault)

    assert git_calls == ["cat-file", "ls-tree"] * 3


def test_a_failed_golden_read_costs_one_process_more(vault: Path, git_calls: list[str]) -> None:
    corpus = record_simple(vault)
    record(vault, 1, manifest(corpus, [entry("q1")], corpus_ref=f"git:{LACKING_COMMIT}"))
    record(vault, 2, manifest(corpus, [entry("q1")], corpus_ref=f"git:{_scaffold(vault)}"))
    git_calls.clear()

    window(vault)

    assert git_calls == ["cat-file", "cat-file"] * 2


def test_a_generation_citing_no_page_still_lists_its_tree_once(
    vault: Path, git_calls: list[str]
) -> None:
    corpus = commit_corpus(vault, {"q1": []})
    record(vault, 1, manifest(corpus, [entry("q1", ["alpha"]), entry("q2")]))
    git_calls.clear()

    found = diagnosed(vault, 1)

    assert (git_calls, found.recall) == (["cat-file", "ls-tree"], None)


def test_a_skip_before_the_golden_read_starts_no_process(vault: Path, git_calls: list[str]) -> None:
    record(vault, 1, "{not json")
    record(vault, 2, None)
    git_calls.clear()

    window(vault)

    assert git_calls == []


def test_reading_makes_no_commit_and_changes_no_file(vault: Path) -> None:
    record_simple(vault, 1, 2)
    head, status = git_head_sha(vault), git_status_porcelain(vault)

    window(vault)
    read(vault, generation=1)

    assert (git_head_sha(vault), git_status_porcelain(vault)) == (head, status)


def _scaffold(repo: Path) -> str:
    """The first commit, which holds the topic and no golden set."""
    return run_git(repo, "rev-list", "--max-parents=0", "HEAD").strip()
