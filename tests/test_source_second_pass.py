"""A pass ends only the source it took up: nothing of one that another pass ended meanwhile.

No pass holds the lock while it evaluates, so a second pass may merge or refuse the source first,
and the source may be re-opened and published again under the same name before the first one
reaches its ending. The late pass then answers that another pass ended the source. It moves no
branch, stamps nothing and merges nothing, and a rework waiting at the name is the next pass's.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, LoopRunner, gapfill
from support.principal import TEST_PRINCIPAL
from support.source_candidate import (
    approved_suggestion,
    publish_source_candidate,
    stub_headless_trainset_grower,
)
from support.vault import run_git

from knotica.core import candidate_gate
from knotica.core.loop_state import empty_loop_state, read_loop_state
from knotica.core.records import parse_suggestions_jsonl
from knotica.store import LocalFSStore

BASELINE = 0.50
NOT_WORSE = 0.95
WORSE = 0.10
REWORKED_PAGE = f"{TOPIC}/a-reworked-page.md"

Evaluate = Callable[..., object]


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _failing(_topic: str, _source_root: Path, _ref: str | None) -> object:
    raise RuntimeError("the judge gave no answer")


ENDINGS = [
    pytest.param(evaluating(WORSE), id="worse"),
    pytest.param(evaluating(NOT_WORSE), id="not worse"),
    pytest.param(_failing, id="failed"),
]


def _published_source(vault: Path) -> tuple[str, str, str]:
    """A source waiting under a frozen baseline: its suggestion, its branch and its tip."""
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-late", gap_id="gap-late")
    branch = publish_source_candidate(vault, store, suggestion_id)
    set_by_hand(vault, BASELINE)
    return suggestion_id, branch, run_git(vault, "rev-parse", branch).strip()


def _runner(vault: Path, evaluate: Evaluate) -> LoopRunner:
    return LoopRunner(
        vault,
        TOPIC,
        evaluate=evaluate,
        branch_prefix="loop/c/",
        arena_enabled=False,
        principal=TEST_PRINCIPAL,
    )


def _while(happens: Callable[[], object], evaluate: Evaluate) -> Evaluate:
    """``evaluate``, with ``happens`` done to the vault while it runs."""

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        happens()
        return evaluate(topic, source_root, ref)

    return _evaluate


def _left_in_the_vault(vault: Path, suggestion_id: str) -> tuple[str, str, object]:
    """Every branch with its tip, and what the suggestion says: what an ending would change."""
    heads = run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")
    text = LocalFSStore(vault).read_text(gapfill.suggestions_path(TOPIC))
    record = next(r for r in parse_suggestions_jsonl(text) if r.suggestion_id == suggestion_id)
    return heads, record.status, record.gate_outcome


def _refuse_the_stamp(vault: Path, hooks: Path) -> None:
    """Have git refuse any commit that records a refusal on a suggestion."""
    hook = hooks / "commit-msg"
    hook.parent.mkdir()
    hook.write_text('#!/bin/sh\n! grep -q "gate refused suggestion" "$1"\n', encoding="utf-8")
    hook.chmod(0o755)
    run_git(vault, "config", "core.hooksPath", str(hooks))


@pytest.mark.parametrize("late", ENDINGS)
@pytest.mark.parametrize("first", ENDINGS)
def test_a_pass_that_comes_second_to_an_ended_source_answers_and_changes_nothing(
    template_vault: Path, first: Evaluate, late: Evaluate
) -> None:
    suggestion_id, branch, tip = _published_source(template_vault)
    left: list[object] = []

    def _another_pass() -> None:
        _runner(template_vault, first).poll_once()
        left.append(_left_in_the_vault(template_vault, suggestion_id))

    result = _runner(template_vault, _while(_another_pass, late)).poll_once()

    assert (result.acted, result.branch, result.sha) == (True, branch, tip)
    assert (result.decision, result.scalar) == (LoopDecision.none, None)
    assert "another pass" in result.message
    assert [_left_in_the_vault(template_vault, suggestion_id)] == left
    assert run_git(template_vault, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    ("late", "stamp_refused"),
    [
        pytest.param(evaluating(WORSE), False, id="worse"),
        pytest.param(evaluating(WORSE), True, id="worse, its stamp refused by git"),
        pytest.param(evaluating(NOT_WORSE), False, id="not worse"),
        pytest.param(_failing, False, id="failed"),
    ],
)
def test_a_rework_published_while_a_late_pass_evaluates_waits_for_the_next_pass(
    template_vault: Path, tmp_path: Path, late: Evaluate, stamp_refused: bool
) -> None:
    suggestion_id, branch, _tip = _published_source(template_vault)
    store = LocalFSStore(template_vault)
    left: list[object] = []
    rework: list[str] = []

    def _refused_and_published_again() -> None:
        _runner(template_vault, evaluating(WORSE)).poll_once()
        publish_source_candidate(template_vault, store, suggestion_id, page=REWORKED_PAGE)
        rework.append(run_git(template_vault, "rev-parse", branch).strip())
        if stamp_refused:
            _refuse_the_stamp(template_vault, tmp_path / "hooks")
        left.append(_left_in_the_vault(template_vault, suggestion_id))

    result = _runner(template_vault, _while(_refused_and_published_again, late)).poll_once()

    assert (result.decision, result.scalar) == (LoopDecision.none, None)
    assert [_left_in_the_vault(template_vault, suggestion_id)] == left

    taken_up = _runner(template_vault, evaluating(NOT_WORSE)).poll_once()
    assert (taken_up.branch, taken_up.sha) == (branch, rework[0])
    assert taken_up.decision is LoopDecision.pass_


@pytest.mark.parametrize("first", ENDINGS)
def test_a_source_ended_before_its_evaluation_began_is_not_evaluated(
    template_vault: Path, first: Evaluate
) -> None:
    suggestion_id, branch, tip = _published_source(template_vault)
    store = LocalFSStore(template_vault)
    state = read_loop_state(store, TOPIC) or empty_loop_state(TOPIC)
    _runner(template_vault, first).poll_once()
    left = _left_in_the_vault(template_vault, suggestion_id)
    asked: list[str | None] = []

    def _counted(_topic: str, _source_root: Path, ref: str | None) -> object:
        asked.append(ref)
        raise AssertionError("an ended source is not evaluated")

    # The other pass ended it between this pass's scan of the candidates and its lock.
    late = _runner(template_vault, _counted)
    result = candidate_gate.process_candidate(late, state, branch, tip)

    assert asked == []
    assert (result.acted, result.decision) == (False, LoopDecision.none)
    assert "another pass" in result.message
    assert _left_in_the_vault(template_vault, suggestion_id) == left
