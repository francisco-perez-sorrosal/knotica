"""What the diagnostic's reader takes for a generation entry, against a scratch vault.

Only a real folder named for a generation, reached through no symbolic link, is read. A
file, a link or a named pipe standing where a generation or its manifest belongs is a hole
the reader lists and never reads through, and an ``eval-runs`` that is not a real folder
holds no generation.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.retrieval_diagnostics import Window
from support.diagnostic_history import (
    EVAL_RUNS,
    TOPIC,
    diagnosed,
    new_vault,
    read,
    record_simple,
    skip_reason,
    window,
    write_file,
)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    return new_vault(tmp_path)


def _link(repo: Path, relative: str, target: str | Path) -> None:
    link = repo / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)


def test_a_file_named_for_a_generation_is_listed_unreadable_and_hides_no_other(
    vault: Path,
) -> None:
    record_simple(vault, 1)
    write_file(vault, f"{EVAL_RUNS}/gen-2", "not a folder\n")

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
    write_file(vault, f"{EVAL_RUNS}/gen-2", "not a folder\n")
    _link(vault, f"{EVAL_RUNS}/gen-3", "gen-1")

    assert (skip_reason(vault, 2), skip_reason(vault, 3)) == ("manifest_unreadable",) * 2


def test_a_call_naming_a_generation_with_no_entry_is_refused_beside_one_that_is_a_file(
    vault: Path,
) -> None:
    record_simple(vault, 1)
    write_file(vault, f"{EVAL_RUNS}/gen-2", "not a folder\n")

    with pytest.raises(KnoticaError) as refusal:
        read(vault, generation=3)

    assert refusal.value.code is ErrorCode.INVALID_ARGUMENT


def _a_generation_held_in(folder: Path) -> Path:
    """A folder holding ``gen-1`` with a manifest, outside the topic's own ``eval-runs``."""
    (folder / "gen-1").mkdir(parents=True)
    (folder / "gen-1" / "manifest.json").write_text("{}", encoding="utf-8")
    return folder


def _eval_runs_a_file(repo: Path, tmp_path: Path) -> None:
    write_file(repo, EVAL_RUNS, "not a folder\n")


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
