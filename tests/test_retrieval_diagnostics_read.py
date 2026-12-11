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
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.page import TopicNotFoundError, page_path
from knotica.core.records import QARecord
from knotica.core.retrieval_diagnostics import Detail, Diagnosed, Skipped, Window
from knotica.core.retrieval_diagnostics_read import (
    DEFAULT_DIAGNOSTICS_LIMIT,
    MAX_DIAGNOSTICS_LIMIT,
    read_diagnostics,
    refused_argument,
)
from knotica.core.vcs import VaultVcs
from knotica.evals.golden import golden_dataset_path
from knotica.store import LocalFSStore
from support.vault import git_head_sha, git_status_porcelain, run_git

TOPIC = "topic"
GOLDEN = f"{TOPIC}/.knotica/datasets/golden.jsonl"
EVAL_RUNS = f"{TOPIC}/.knotica/eval-runs"
LACKING_COMMIT = "0123456789abcdef0123456789abcdef01234567"
#: Far past what ``json`` parses before it raises ``RecursionError``, whatever the limit is set to.
BEYOND_RECURSION_LIMIT = 200_000
NESTED = "[" * BEYOND_RECURSION_LIMIT + "]" * BEYOND_RECURSION_LIMIT
#: Every character ``str.splitlines`` takes for a line break, but the newline itself.
LINE_BREAKS_BUT_NEWLINE = ["\r", "\f", "\v", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]


# --- building a recorded history ---------------------------------------------


@dataclass(frozen=True)
class Corpus:
    """The commit a generation evaluated and the digest of the golden set it holds."""

    sha: str
    golden_sha256: str


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    repo = tmp_path / "vault"
    (repo / TOPIC).mkdir(parents=True)
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    _write(repo, f"{TOPIC}/index.md", "# topic\n")
    _commit(repo, "scaffold")
    return repo


def golden_text(cites: Mapping[str, Sequence[str]]) -> str:
    """One golden record per question id, citing the pages given."""
    lines = [
        QARecord(
            id=question_id,
            topic=TOPIC,
            created="2026-12-09",
            query=f"What does the wiki say about {question_id}?",
            pages_used=tuple(pages),
            answer="A reference answer.",
            citations=(),
            verdict="good",
            corrected_answer=None,
            source="curate_example",
            model="test-worker-snapshot-00000000",
        ).to_json_line()
        for question_id, pages in cites.items()
    ]
    return "".join(line + "\n" for line in lines)


def commit_corpus(
    repo: Path,
    cites: Mapping[str, Sequence[str]],
    *,
    pages: Sequence[str] = (),
    golden: bytes | None = None,
) -> Corpus:
    """Write ``pages`` and the golden set (``cites``, or the raw ``golden`` bytes), then commit."""
    for page in pages:
        _write(repo, page_path(TOPIC, page), f"# {page}\n")
    data = golden if golden is not None else golden_text(cites).encode("utf-8")
    target = repo / GOLDEN
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    _commit(repo, "evaluated corpus")
    return Corpus(git_head_sha(repo), hashlib.sha256(data).hexdigest())


def entry(
    question_id: str, trace: Sequence[str] = (), qa: float = 1.0, cite: float = 1.0
) -> dict[str, Any]:
    return {
        "id": question_id,
        "question": f"What does the wiki say about {question_id}?",
        "pages": list(trace),
        "qa_accuracy": qa,
        "citation_validity": cite,
    }


def manifest(corpus: Corpus, entries: Sequence[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "manifest_schema_version": 2,
        "corpus_ref": f"git:{corpus.sha}",
        "dataset_sha256": corpus.golden_sha256,
        "per_example": list(entries),
    }
    body.update(overrides)
    return body


def record(repo: Path, folder: str | int, content: Mapping[str, Any] | str | None) -> None:
    """Commit a generation folder holding ``content`` (``None``: a folder with no manifest)."""
    name = folder if isinstance(folder, str) else f"gen-{folder}"
    if content is None:
        _write(repo, f"{EVAL_RUNS}/{name}/notes.txt", "not a manifest\n")
    else:
        text = content if isinstance(content, str) else json.dumps(content)
        _write(repo, f"{EVAL_RUNS}/{name}/manifest.json", text)
    _commit(repo, f"record {name}")


def record_simple(repo: Path, *generations: int) -> Corpus:
    """One corpus where ``q1`` cites ``alpha`` and finds it, and a generation per number."""
    corpus = commit_corpus(repo, {"q1": ["alpha"]}, pages=["alpha"])
    for generation in generations:
        record(repo, generation, manifest(corpus, [entry("q1", ["alpha"])]))
    return corpus


def read(repo: Path, **arguments: Any) -> Window | Detail:
    return read_diagnostics(LocalFSStore(repo), VaultVcs(repo), TOPIC, **arguments)


def window(repo: Path, **arguments: Any) -> Window:
    answer = read(repo, **arguments)
    assert isinstance(answer, Window), answer
    return answer


def detail(repo: Path, generation: int) -> Diagnosed | Skipped:
    answer = read(repo, generation=generation)
    assert isinstance(answer, Detail), answer
    return answer.entry


def diagnosed(repo: Path, generation: int) -> Diagnosed:
    found = detail(repo, generation)
    assert isinstance(found, Diagnosed), found
    return found


def skip_reason(repo: Path, generation: int) -> str:
    found = detail(repo, generation)
    assert isinstance(found, Skipped), found
    return found.reason


@pytest.fixture
def git_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The git subcommand of every process ``VaultVcs`` starts, in order."""
    calls: list[str] = []
    original = VaultVcs._run

    def spy(self: VaultVcs, arguments: Sequence[str], **options: Any) -> Any:
        calls.append(arguments[2] if arguments[0] == "-c" else arguments[0])  # past `-c <setting>`
        return original(self, arguments, **options)

    monkeypatch.setattr(VaultVcs, "_run", spy)
    return calls


def _write(repo: Path, relative: str, text: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> None:
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", message)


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
    for name in ("gen-007", "gen-", "baseline", "gen-1a"):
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
    _write(vault, page_path(TOPIC, "alpha"), "# alpha\n")
    _commit(vault, "ingest alpha")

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


# --- a topic spelled in another Unicode form than its folder ------------------------

FOLDER_TOPIC = "caf\u00e9"
ASKED_TOPIC = "cafe\u0301"


def _golden_set_under_a_precomposed_topic(repo: Path) -> None:
    """A committed evaluation of ``FOLDER_TOPIC`` whose cited page exists at its commit."""
    golden = golden_text({"q1": ["alpha"]}).encode("utf-8")
    _write(repo, page_path(FOLDER_TOPIC, "alpha"), "# alpha\n")
    folder_golden = repo / golden_dataset_path(FOLDER_TOPIC)
    folder_golden.parent.mkdir(parents=True, exist_ok=True)
    folder_golden.write_bytes(golden)
    _commit(repo, "evaluated corpus")
    corpus = Corpus(git_head_sha(repo), hashlib.sha256(golden).hexdigest())
    for number in (1, 2):
        text = json.dumps(manifest(corpus, [entry("q1", ["alpha"])]))
        _write(repo, f"{FOLDER_TOPIC}/.knotica/eval-runs/gen-{number}/manifest.json", text)
    _commit(repo, "record generations")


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


# --- what a generation entry is -------------------------------------------------


def _link(repo: Path, relative: str, target: str | Path) -> None:
    link = repo / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)


def test_a_file_named_for_a_generation_is_listed_unreadable_and_hides_no_other(
    vault: Path,
) -> None:
    record_simple(vault, 1)
    _write(vault, f"{EVAL_RUNS}/gen-2", "not a folder\n")

    kinds = {e.generation: type(e).__name__ for e in window(vault).entries}

    assert (kinds, skip_reason(vault, 2)) == (
        {1: "Diagnosed", 2: "Skipped"},
        "manifest_unreadable",
    )


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="the platform has no named pipes")
def test_a_manifest_that_is_a_pipe_is_unreadable_and_the_call_still_returns(vault: Path) -> None:
    record_simple(vault, 1)
    pipe = vault / EVAL_RUNS / "gen-2" / "manifest.json"
    pipe.parent.mkdir(parents=True)
    os.mkfifo(pipe)
    answers: list[Window] = []
    # A read that waits for a writer must fail the test, never hang the suite.
    caller = threading.Thread(target=lambda: answers.append(window(vault)), daemon=True)
    caller.start()
    caller.join(timeout=30)

    assert not caller.is_alive(), "the call waited for a writer on the manifest"
    (answer,) = answers
    assert [(found.generation, type(found).__name__) for found in answer.entries] == [
        (1, "Diagnosed"),
        (2, "Skipped"),
    ]
    assert answer.entries[1].reason == "manifest_unreadable"


def test_a_link_named_for_a_generation_is_never_read_through(vault: Path) -> None:
    record_simple(vault, 1)
    _link(vault, f"{EVAL_RUNS}/gen-2", "gen-1")

    assert (diagnosed(vault, 1).generation, skip_reason(vault, 2)) == (1, "manifest_unreadable")


def test_a_link_named_for_a_generation_that_points_out_of_the_vault_is_unreadable(
    vault: Path, tmp_path: Path
) -> None:
    record_simple(vault, 1)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "manifest.json").write_text("{}", encoding="utf-8")
    _link(vault, f"{EVAL_RUNS}/gen-2", outside)

    assert skip_reason(vault, 2) == "manifest_unreadable"


def test_a_link_to_nowhere_named_for_a_generation_is_unreadable(vault: Path) -> None:
    record_simple(vault, 1)
    _link(vault, f"{EVAL_RUNS}/gen-2", "nowhere")

    assert skip_reason(vault, 2) == "manifest_unreadable"


@pytest.mark.parametrize("target", ["../gen-1/manifest.json", "nowhere.json"])
def test_a_manifest_that_is_a_link_is_never_read(vault: Path, target: str) -> None:
    record_simple(vault, 1)
    _link(vault, f"{EVAL_RUNS}/gen-2/manifest.json", target)

    assert skip_reason(vault, 2) == "manifest_unreadable"


def test_a_manifest_that_is_a_folder_is_unreadable(vault: Path) -> None:
    record_simple(vault)
    (vault / EVAL_RUNS / "gen-1" / "manifest.json").mkdir(parents=True)

    assert skip_reason(vault, 1) == "manifest_unreadable"


def test_a_call_naming_a_generation_whose_entry_is_a_file_or_a_link_answers_it_skipped(
    vault: Path,
) -> None:
    record_simple(vault, 1)
    _write(vault, f"{EVAL_RUNS}/gen-2", "not a folder\n")
    _link(vault, f"{EVAL_RUNS}/gen-3", "gen-1")

    assert (skip_reason(vault, 2), skip_reason(vault, 3)) == ("manifest_unreadable",) * 2


def test_a_call_naming_a_generation_with_no_entry_is_refused_beside_one_that_is_a_file(
    vault: Path,
) -> None:
    record_simple(vault, 1)
    _write(vault, f"{EVAL_RUNS}/gen-2", "not a folder\n")

    with pytest.raises(KnoticaError) as refusal:
        read(vault, generation=3)

    assert refusal.value.code is ErrorCode.INVALID_ARGUMENT


def _a_generation_held_in(folder: Path) -> Path:
    """A folder holding ``gen-1`` with a manifest, outside the topic's own ``eval-runs``."""
    (folder / "gen-1").mkdir(parents=True)
    (folder / "gen-1" / "manifest.json").write_text("{}", encoding="utf-8")
    return folder


def _eval_runs_a_file(repo: Path, tmp_path: Path) -> None:
    _write(repo, EVAL_RUNS, "not a folder\n")


def _eval_runs_a_link_inside_the_vault(repo: Path, tmp_path: Path) -> None:
    held = _a_generation_held_in(repo / TOPIC / "held")
    _link(repo, EVAL_RUNS, held)


def _eval_runs_a_link_out_of_the_vault(repo: Path, tmp_path: Path) -> None:
    _link(repo, EVAL_RUNS, _a_generation_held_in(tmp_path / "elsewhere"))


def _machine_folder_a_link(repo: Path, tmp_path: Path) -> None:
    machine = tmp_path / "machine"
    _a_generation_held_in(machine / "eval-runs")
    _link(repo, f"{TOPIC}/.knotica", machine)


EVAL_RUNS_THAT_IS_NOT_A_REAL_FOLDER = [
    pytest.param(_eval_runs_a_file, id="a-file"),
    pytest.param(_eval_runs_a_link_inside_the_vault, id="a-link-inside-the-vault"),
    pytest.param(_eval_runs_a_link_out_of_the_vault, id="a-link-out-of-the-vault"),
    pytest.param(_machine_folder_a_link, id="under-a-machine-folder-that-is-a-link"),
]


@pytest.mark.parametrize("build", EVAL_RUNS_THAT_IS_NOT_A_REAL_FOLDER)
def test_an_eval_runs_that_is_not_a_real_folder_holds_no_generation(
    vault: Path, tmp_path: Path, build: Any
) -> None:
    build(vault, tmp_path)

    found = window(vault)

    assert (found.entries, found.has_more) == ((), False)


@pytest.mark.parametrize("build", EVAL_RUNS_THAT_IS_NOT_A_REAL_FOLDER)
def test_a_generation_named_under_an_eval_runs_that_is_not_a_real_folder_is_refused(
    vault: Path, tmp_path: Path, build: Any
) -> None:
    build(vault, tmp_path)

    with pytest.raises(KnoticaError) as refusal:
        read(vault, generation=1)

    assert refusal.value.code is ErrorCode.INVALID_ARGUMENT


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


def test_each_generation_costs_at_most_two_git_processes(vault: Path, git_calls: list[str]) -> None:
    record_simple(vault, 1, 2, 3)

    window(vault)

    assert git_calls == ["show", "cat-file"] * 3


def test_a_failed_golden_read_costs_one_process_more(vault: Path, git_calls: list[str]) -> None:
    corpus = record_simple(vault)
    record(vault, 1, manifest(corpus, [entry("q1")], corpus_ref=f"git:{LACKING_COMMIT}"))
    record(vault, 2, manifest(corpus, [entry("q1")], corpus_ref=f"git:{_scaffold(vault)}"))
    git_calls.clear()

    window(vault)

    assert git_calls == ["show", "cat-file"] * 2


def test_a_generation_citing_no_page_asks_git_nothing_about_pages(
    vault: Path, git_calls: list[str]
) -> None:
    corpus = commit_corpus(vault, {"q1": []})
    record(vault, 1, manifest(corpus, [entry("q1", ["alpha"]), entry("q2")]))
    git_calls.clear()

    found = diagnosed(vault, 1)

    assert (git_calls, found.recall) == (["show"], None)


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
