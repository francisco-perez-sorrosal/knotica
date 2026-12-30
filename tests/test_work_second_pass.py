"""A pass ends only the published work it took up: nothing of work another pass ended meanwhile.

No pass holds the lock while it evaluates, so a second pass may merge or refuse the work first.
The late pass then answers that another pass ended it: it merges nothing and moves no branch, so
work one pass refused is never merged by another. No scenario calls a model.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from support.vault import run_git
from test_work_gate import NOT_WORSE, TOPIC, WORSE, _fails, _gate, _loop_pass, _publish, _tip

from knotica.core.branch_namespaces import CANDIDATE_BRANCH_PREFIX, failed_branch
from knotica.core.loop import LoopDecision
from knotica.core.loop_state import read_loop_state
from knotica.store import LocalFSStore

ENDINGS = [
    pytest.param(WORSE, None, id="worse"),
    pytest.param(NOT_WORSE, None, id="not worse"),
    pytest.param(NOT_WORSE, _fails, id="failed"),
]


def _while(happens: Callable[[], object], evaluate: Callable[..., object]) -> Callable[..., object]:
    """``evaluate``, with ``happens`` done to the vault while it runs."""

    def _evaluate(*asked: object, **named: object) -> object:
        happens()
        return evaluate(*asked, **named)

    return _evaluate


@pytest.mark.parametrize(("late", "late_evaluates"), ENDINGS)
@pytest.mark.parametrize(("first", "first_evaluates"), ENDINGS)
def test_a_pass_that_comes_second_to_ended_work_answers_and_changes_nothing(
    template_vault: Path,
    first: float,
    first_evaluates: Callable[..., object] | None,
    late: float,
    late_evaluates: Callable[..., object] | None,
) -> None:
    other, _ = _gate(template_vault, first, evaluate=first_evaluates)
    runner, _ = _gate(template_vault, late, evaluate=late_evaluates)
    branch, _ = _publish(template_vault, "three-pages")
    tip = _tip(template_vault, branch)
    left: list[str] = []

    def _another_pass() -> None:
        _loop_pass(other, template_vault, branch)
        left.append(run_git(template_vault, "show-ref", "--head"))

    runner._evaluate = _while(_another_pass, runner._evaluate)
    result = _loop_pass(runner, template_vault, branch)

    assert (result.acted, result.branch, result.sha) == (True, branch, tip)
    assert (result.decision, result.scalar) == (LoopDecision.none, None)
    assert "another pass" in result.message
    assert [run_git(template_vault, "show-ref", "--head")] == left
    assert not run_git(template_vault, "branch", "--list", f"{CANDIDATE_BRANCH_PREFIX}*").strip()


def test_an_evaluations_words_that_cannot_be_stored_still_end_the_work_with_a_verdict(
    template_vault: Path,
) -> None:
    def _unstorable(*_asked: object, **_named: object) -> object:
        raise RuntimeError("the judge said \ud800\nand no more")

    runner, _ = _gate(template_vault, NOT_WORSE, evaluate=_unstorable)
    branch, _ = _publish(template_vault, "three-pages")
    kept = failed_branch(TOPIC, "three-pages", _tip(template_vault, branch))

    result = _loop_pass(runner, template_vault, branch)

    assert result.decision is LoopDecision.fail
    assert run_git(template_vault, "branch", "--list", kept).strip()
    recorded = read_loop_state(LocalFSStore(template_vault), TOPIC)
    assert recorded.last_error == "evaluation_failed: the judge said \\ud800 and no more"
