"""The floors on a topic with no frozen baseline: each waiting candidate is judged, none is billed.

With nothing to compare a reading with, a pass asks for no evaluation. It takes the first of its own
content candidates that has no verdict under the present rules and switch, records one, and leaves
the candidate where it is. What the wiki gains meanwhile judges nothing again.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision
from support.source_candidate import (
    approved_suggestion,
    publish_source_candidate,
    stub_headless_trainset_grower,
)
from support.vault import run_git
from test_content_gate import _refs, _write_a_page_of_the_wiki
from test_content_gate_floors import _records, _sha, _turn
from test_source_endings import BASELINE, NOT_WORSE, _counted, _runner
from test_work_gate import _publish

from knotica.core import trial_merge
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import verdict_record_path
from knotica.core.loop import LoopCycleResult
from knotica.store import LocalFSStore

_NO_BASELINE = "no baseline frozen; call set_baseline first"


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _a_pass(vault: Path, asked: list[str | None] | None = None) -> LoopCycleResult:
    evaluate = _counted(evaluating(NOT_WORSE), asked if asked is not None else [])
    return _runner(vault, evaluate).poll_once()


def _some_work(vault: Path, item: str = "an-item") -> str:
    return _publish(vault, item)[0]


def _a_source(vault: Path) -> str:
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-end", gap_id="gap-end")
    return publish_source_candidate(vault, store, suggestion_id)


def _judged(vault: Path) -> list[str]:
    """The branch of each recorded verdict, sorted."""
    return sorted(record.branch for record in _records(vault))


def _head(vault: Path) -> str:
    return _sha(vault, "HEAD")


@pytest.mark.parametrize("publishes", [_some_work, _a_source], ids=["work", "source"])
def test_a_pass_records_the_verdict_asks_nothing_and_leaves_the_candidate_waiting(
    template_vault: Path, publishes
) -> None:
    branch = publishes(template_vault)
    sha = _sha(template_vault, branch)
    asked: list[str | None] = []

    result = _a_pass(template_vault, asked)

    (record,) = _records(template_vault)
    assert (record.verdict.commit, record.fate.state) == (sha, "waiting")
    assert asked == []
    assert _sha(template_vault, branch) == sha
    assert (result.branch, result.sha, result.decision, result.scalar) == (
        branch,
        sha,
        LoopDecision.none,
        None,
    )
    assert (result.acted, result.evaluation_asked, result.floors_verdict) == (True, False, record)
    assert "waits for a frozen baseline" in result.message


def test_each_pass_judges_the_next_candidate_and_none_twice(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _some_work(template_vault, "a-item"), _some_work(template_vault, "b-item")

    _a_pass(template_vault)
    assert _judged(template_vault) == [first]
    _a_pass(template_vault)
    assert _judged(template_vault) == [first, second]
    before = _head(template_vault), _refs(template_vault)
    # An idle watcher is told from the records alone: it makes no clone.
    made: list[object] = []
    monkeypatch.setattr(trial_merge, "trial_merge", lambda *args, **_options: made.append(args))

    idle = _a_pass(template_vault)

    assert (idle.branch, idle.acted, idle.message, made) == (None, False, _NO_BASELINE, [])
    assert (_head(template_vault), _refs(template_vault)) == before


def test_a_change_of_the_wiki_alone_judges_nothing_again(template_vault: Path) -> None:
    _some_work(template_vault)
    _a_pass(template_vault)
    _write_a_page_of_the_wiki(template_vault)
    before = _head(template_vault)

    result = _a_pass(template_vault)

    assert (result.branch, len(_records(template_vault))) == (None, 1)
    assert _head(template_vault) == before


def test_a_turn_of_the_switch_judges_again_and_a_turn_back_does_not(template_vault: Path) -> None:
    branch = _some_work(template_vault)
    _a_pass(template_vault)

    _turn(template_vault, "on")
    _a_pass(template_vault)
    assert sorted(record.switch for record in _records(template_vault)) == ["off", "on"]
    _turn(template_vault, "off")
    after_the_turn_back = _a_pass(template_vault)

    assert (after_the_turn_back.branch, _judged(template_vault)) == (None, [branch, branch])


def test_a_prompt_candidate_is_passed_over(template_vault: Path) -> None:
    run_git(template_vault, "branch", "loop/c/a-prompt")
    work = _some_work(template_vault)

    result = _a_pass(template_vault)

    assert (result.branch, _judged(template_vault)) == (work, [work])
    assert _a_pass(template_vault).branch is None


def test_a_candidate_the_default_branch_holds_is_not_taken_up_again(template_vault: Path) -> None:
    merged = _some_work(template_vault, "a-item")
    _a_pass(template_vault)
    run_git(template_vault, "merge", "--no-ff", "-q", "-m", "a person merges it", merged)
    waiting = _some_work(template_vault, "b-item")
    _turn(template_vault, "on")

    result = _a_pass(template_vault)

    assert result.branch == waiting


def test_a_damaged_record_of_a_candidate_is_not_passed_by(template_vault: Path) -> None:
    branch = _some_work(template_vault, "a-item")
    sha = _sha(template_vault, branch)
    _some_work(template_vault, "b-item")
    _a_pass(template_vault)
    damaged = verdict_record_path(TOPIC, f"{TOPIC}.{sha[:12]}.00000000")
    (template_vault / damaged).write_text("{}", encoding="utf-8")
    run_git(template_vault, "add", damaged)
    run_git(template_vault, "commit", "-q", "-m", "a record is damaged")

    with pytest.raises(KnoticaError) as refused:
        _a_pass(template_vault)

    assert refused.value.code == ErrorCode.RECORD_UNREADABLE
    assert damaged in refused.value.message


def test_a_waiting_candidate_is_evaluated_once_a_baseline_is_frozen(template_vault: Path) -> None:
    branch = _some_work(template_vault)
    sha = _sha(template_vault, branch)
    _a_pass(template_vault)
    set_by_hand(template_vault, BASELINE)
    asked: list[str | None] = []

    result = _a_pass(template_vault, asked)

    assert (asked, result.decision) == ([sha], LoopDecision.pass_)
    assert any(record.fate.state == "merged" for record in _records(template_vault))
