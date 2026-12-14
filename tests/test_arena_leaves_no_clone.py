"""A race on the eval-backed scorer leaves no copy of the vault behind, on any exit.

``run_eval`` clones the vault into the temp directory and leaves the clone to its caller. The
arena's scorer reads one number from the result, so nothing else ever reads that clone: it must
be released the moment the number is read, whether the race scored, raised or was interrupted.
A clone of a vault holds the topic's frozen canary set, so a leftover is a copy of it outliving
the race. Every word planted here is invented.
"""

import dataclasses
import tempfile
from pathlib import Path
from typing import Any

import pytest

from knotica.evals.cache import ResponseCache
from knotica.evals.canary.seal import canary_set_path
from knotica.evals.harness import run as harness_run
from knotica.store import LocalFSStore
from support.bound import build_eval_scorer
from support.vault import run_git
from test_evals_harness import TOPIC, _golden_records, _routing_fake, _seed_source

pytest.importorskip("dspy")

EVAL_PREFIX = "knotica-eval-"
PLANTED_WORD = "quokka-harbour-timetable"
VARIANT_BODY = "A variant of the query prompt, invented."


class _Interrupted(KeyboardInterrupt):
    """Stands for a person's Ctrl-C, distinguishable from any other."""


@pytest.fixture
def temp_parent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder every temporary directory is made in, so a leftover shows."""
    folder = tmp_path / "temp-parent"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def source(template_vault: Path) -> Path:
    """A source vault with a committed golden set and a frozen canary set holding a planted word."""
    _seed_source(template_vault, _golden_records())
    canary_set = template_vault / canary_set_path(TOPIC)
    canary_set.parent.mkdir(parents=True, exist_ok=True)
    canary_set.write_text(f'{{"question": "Is the {PLANTED_WORD} late?"}}\n', encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "freeze an invented canary set")
    return template_vault


@pytest.fixture
def clones_seen(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Run the real evaluation on scripted answers, noting whether each clone held the canary.

    Without the note a test of "nothing is left" would pass for an evaluation that never
    copied the canary in the first place.
    """
    held: list[bool] = []

    def evaluate(topic: str, **kwargs: Any) -> Any:
        result = harness_run.run_eval(
            topic, llm_client=_routing_fake(), cache=ResponseCache(), **kwargs
        )
        held.append((result.clone_root / canary_set_path(TOPIC)).is_file())
        return result

    monkeypatch.setattr("knotica.evals.harness.run_eval", evaluate)
    return held


def _race(source: Path) -> float:
    score, _info = build_eval_scorer(LocalFSStore(source), TOPIC)
    return score(TOPIC, source, VARIANT_BODY)


def _eval_folders(temp_parent: Path) -> list[str]:
    return sorted(p.name for p in temp_parent.iterdir() if p.name.startswith(EVAL_PREFIX))


def _files_holding_the_planted_word(folder: Path) -> list[Path]:
    needle = PLANTED_WORD.encode()
    return [p for p in folder.rglob("*") if p.is_file() and needle in p.read_bytes()]


def test_a_race_that_scores_leaves_no_clone_of_the_vault(
    source: Path, temp_parent: Path, clones_seen: list[bool]
) -> None:
    scalar = _race(source)

    assert 0.0 <= scalar <= 1.0
    assert clones_seen == [True], "the evaluation did copy the frozen canary into its clone"
    assert _eval_folders(temp_parent) == []


def test_a_race_leaves_no_file_holding_a_word_of_the_frozen_canary(
    source: Path, temp_parent: Path, clones_seen: list[bool]
) -> None:
    _race(source)

    assert clones_seen == [True]
    assert _files_holding_the_planted_word(temp_parent) == []


@pytest.mark.parametrize(
    "error", [RuntimeError("boom"), _Interrupted()], ids=["raised", "interrupted"]
)
def test_a_race_whose_evaluation_does_not_return_leaves_no_clone(
    source: Path, temp_parent: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise error

    monkeypatch.setattr(harness_run, "score_examples", fail)
    monkeypatch.setattr(
        "knotica.evals.harness.run_eval",
        lambda topic, **kw: harness_run.run_eval(
            topic, llm_client=_routing_fake(), cache=ResponseCache(), **kw
        ),
    )

    with pytest.raises(type(error)):
        _race(source)

    assert _eval_folders(temp_parent) == []
    assert _files_holding_the_planted_word(temp_parent) == []


class _ScalarInterrupted:
    """A record whose scalar cannot be read: the person pressed Ctrl-C as the number was taken."""

    @property
    def scalar(self) -> float:
        raise _Interrupted


def test_a_race_interrupted_after_its_evaluation_returned_leaves_no_clone(
    source: Path, temp_parent: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def evaluate(topic: str, **kwargs: Any) -> Any:
        result = harness_run.run_eval(
            topic, llm_client=_routing_fake(), cache=ResponseCache(), **kwargs
        )
        return dataclasses.replace(result, record=_ScalarInterrupted())

    monkeypatch.setattr("knotica.evals.harness.run_eval", evaluate)

    with pytest.raises(_Interrupted):
        _race(source)

    assert _eval_folders(temp_parent) == []
    assert _files_holding_the_planted_word(temp_parent) == []
