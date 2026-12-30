"""Whether a candidate merges is asked again, whatever verdict is on record for the same wiki.

The wiki a verdict is kept for leaves out what lies below a dot name, and such a file takes part in
a merge all the same: a prompt that two sides changed is a conflict. So a verdict given with no
merged result is no answer once the candidate merges, and a sound one is none once it does not.
Nor does the wiki tell how much of the candidate the default branch has taken and given back: git
merges only what came after.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, clear_by_hand, set_by_hand
from support.bound import LoopDecision, VaultVcs
from support.source_candidate import stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import PublishesOne, _records, _sha, _turn
from test_content_gate_second_judgement import _a_source, _Floors, _work_alone, floors
from test_floors_refusal import _before_the_ending_is_recorded, _killed_pass
from test_source_endings import BASELINE, NOT_WORSE, _commit, _counted, _heads, _runner, _while

from knotica.core import trial_merge
from knotica.core.floors import judge
from knotica.core.floors.change import Change
from knotica.core.floors.recorded import VerdictRecord
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.lock import span_is_active
from knotica.core.loop import LoopCycleResult

__all__ = ["floors"]

PROMPT = ".knotica/prompts/query.md"
PAGE = f"{TOPIC}/a-page-with-a-link.md"
BOTH_KINDS = pytest.mark.parametrize("publishes", [_work_alone, _a_source], ids=["work", "source"])


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _a_pass(vault: Path, asked: list[str | None] | None = None) -> LoopCycleResult:
    evaluate = _counted(evaluating(NOT_WORSE), asked if asked is not None else [])
    return _runner(vault, evaluate).poll_once()


def _changes_a_prompt(vault: Path, branch: str) -> None:
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", branch)
    _commit(vault, PROMPT, "the candidate's words\n")
    _commit(vault, PAGE, "# A page\n\nIt links [[no-such-page]].\n")
    run_git(vault, "checkout", "-q", default)


def _the_wiki_changes_it_too(vault: Path) -> str:
    """Changes the prompt on the default branch; returns the words it held."""
    held = (vault / PROMPT).read_text(encoding="utf-8")
    _commit(vault, PROMPT, "the wiki's own words\n")
    return held


def _state(record: VerdictRecord) -> tuple[str, Outcome]:
    return record.fate.state, record.verdict.outcome


def _fails(*_args: object, **_options: object) -> None:
    raise OSError("no space left")


# --- no merged result then, and one now -----------------------------------------------------------


@BOTH_KINDS
def test_a_conflict_the_wiki_took_back_has_the_merged_result_judged_before_it_lands(
    template_vault: Path, publishes: PublishesOne
) -> None:
    """The prompt is no part of the wiki a verdict is kept for, so the wiki reads as it did."""
    branch = publishes(template_vault)
    _changes_a_prompt(template_vault, branch)
    sha = _sha(template_vault, branch)
    set_by_hand(template_vault, BASELINE)
    held = _the_wiki_changes_it_too(template_vault)
    assert _a_pass(template_vault).refusal_reason == "merge_conflicted"
    _commit(template_vault, PROMPT, held)
    run_git(template_vault, "branch", branch, sha)

    result = _a_pass(template_vault)

    assert result.decision is LoopDecision.pass_
    landed, refused = _records(template_vault)
    assert _state(refused) == ("refused", Outcome.DOUBTFUL)
    assert _state(landed) == ("merged", Outcome.FAILED)
    assert Floor.STRUCTURE in landed.failed_floors
    assert result.floors_verdict == landed


def test_a_trial_that_failed_at_first_has_the_merged_result_judged_before_it_lands(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)
    real = trial_merge.trial_merge
    monkeypatch.setattr(trial_merge, "trial_merge", _fails)

    def _the_disk_has_room_again() -> None:
        monkeypatch.setattr(trial_merge, "trial_merge", real)

    _runner(template_vault, _while(_the_disk_has_room_again, evaluating(NOT_WORSE))).poll_once()

    landed, first = _records(template_vault)
    assert _state(first) == ("waiting", Outcome.DOUBTFUL)
    assert _state(landed) == ("merged", Outcome.FAILED)
    assert floors.under_the_lock == [False]


def test_a_trial_that_fails_each_time_leaves_one_record(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    monkeypatch.setattr(trial_merge, "trial_merge", _fails)

    _a_pass(template_vault)

    (record,) = _records(template_vault)
    assert _state(record) == ("merged", Outcome.DOUBTFUL)


def test_a_conflict_that_is_still_there_adds_no_record(template_vault: Path) -> None:
    branch = _work_alone(template_vault)
    _changes_a_prompt(template_vault, branch)
    sha = _sha(template_vault, branch)
    set_by_hand(template_vault, BASELINE)
    _the_wiki_changes_it_too(template_vault)
    _a_pass(template_vault)
    run_git(template_vault, "branch", branch, sha)

    assert _a_pass(template_vault).refusal_reason == "merge_conflicted"

    (record,) = _records(template_vault)
    assert _state(record) == ("refused", Outcome.DOUBTFUL)


# --- judged on a merged result then, and none now -------------------------------------------------


@BOTH_KINDS
def test_a_candidate_that_came_to_conflict_while_it_waited_is_never_evaluated(
    template_vault: Path, publishes: PublishesOne
) -> None:
    branch = publishes(template_vault)
    _changes_a_prompt(template_vault, branch)
    _a_pass(template_vault)
    _the_wiki_changes_it_too(template_vault)
    set_by_hand(template_vault, BASELINE)
    asked: list[str | None] = []

    result = _a_pass(template_vault, asked)

    assert asked == []
    assert (result.refusal_reason, result.evaluation_asked) == ("merge_conflicted", False)
    assert PROMPT in result.message
    refused, waited = _records(template_vault)
    assert _state(refused) == ("refused", Outcome.DOUBTFUL)
    assert _state(waited) == ("waiting", Outcome.FAILED)
    assert _heads(template_vault, "loop/c/") == {}


@pytest.mark.parametrize("trial", ["made", "failed"])
def test_a_kept_verdict_stands_while_nothing_shows_that_the_candidate_cannot_merge(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch, trial: str
) -> None:
    """The trial clones the vault, so it is made with no lock held."""
    _work_alone(template_vault)
    _a_pass(template_vault)
    set_by_hand(template_vault, BASELINE)
    real: Callable[..., Any] = trial_merge.trial_merge if trial == "made" else _fails
    under_the_lock: list[bool] = []

    def _noted(*args: Any, **options: Any) -> object:
        under_the_lock.append(span_is_active(template_vault))
        return real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _noted)
    asked: list[str | None] = []

    _a_pass(template_vault, asked)

    assert (len(asked), under_the_lock) == (1, [False])
    assert floors.under_the_lock == [False]
    (record,) = _records(template_vault)
    assert _state(record) == ("merged", Outcome.PASSED)


# --- a part of it that the default branch took and gave back --------------------------------------

FIRST_PAGE = f"{TOPIC}/an-item-0.md"


def _needs_its_first_page(change: Change) -> FloorResult:
    missing = Finding(Outcome.FAILED, None, "a claim", "Its page is missing.")
    return FloorResult(1, () if FIRST_PAGE in change.after.entries else (missing,))


@pytest.fixture
def in_parts(template_vault: Path, monkeypatch: pytest.MonkeyPatch, floors: _Floors) -> str:
    """Work of three commits, sound only with its first one, on a topic whose switch is on."""
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, _needs_its_first_page)
    branch = _work_alone(template_vault)
    _turn(template_vault, "on")
    set_by_hand(template_vault, BASELINE)
    return branch


def _its_first_commit_is_merged_and_taken_back(vault: Path, branch: str) -> None:
    """The wiki reads as before, and a merge of the candidate brings its first page no more."""
    run_git(vault, "merge", "-q", "--no-ff", "-m", "a part by hand", f"{branch}~2")
    run_git(vault, "revert", "--no-edit", "-m", "1", "HEAD")


def test_a_sound_verdict_is_no_answer_once_a_part_was_merged_and_taken_back(
    template_vault: Path, in_parts: str
) -> None:
    clear_by_hand(template_vault)
    sha = _sha(template_vault, in_parts)
    _a_pass(template_vault)
    _its_first_commit_is_merged_and_taken_back(template_vault, in_parts)
    set_by_hand(template_vault, BASELINE)
    asked: list[str | None] = []

    first = _a_pass(template_vault, asked)
    run_git(template_vault, "branch", in_parts, sha)
    again = _a_pass(template_vault, asked)

    assert asked == []
    assert (first.refusal_reason, again.refusal_reason) == ("floors_failed", "floors_failed")
    refused, waited = _records(template_vault)
    assert _state(refused) == ("refused", Outcome.FAILED)
    assert _state(waited) == ("waiting", Outcome.PASSED)
    assert not (template_vault / TOPIC / "an-item-2.md").exists()


def test_a_part_merged_and_taken_back_during_the_evaluation_refuses_and_names_the_wiki(
    template_vault: Path, in_parts: str
) -> None:
    def _meanwhile() -> None:
        _its_first_commit_is_merged_and_taken_back(template_vault, in_parts)

    result = _runner(template_vault, _while(_meanwhile, evaluating(NOT_WORSE))).poll_once()

    assert (result.refusal_reason, result.scalar) == ("floors_failed", NOT_WORSE)
    assert "structure failed against the wiki as it stands now;" in result.message


def test_a_refusal_for_a_part_taken_back_that_was_killed_is_ended_though_the_baseline_is_gone(
    template_vault: Path, in_parts: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its older verdict passed on a wiki that reads the same."""

    def _meanwhile() -> None:
        _its_first_commit_is_merged_and_taken_back(template_vault, in_parts)

    runner = _runner(template_vault, _while(_meanwhile, evaluating(NOT_WORSE)))
    _killed_pass(monkeypatch, runner, _before_the_ending_is_recorded)
    clear_by_hand(template_vault)

    result = _a_pass(template_vault)

    assert (result.branch, result.refusal_reason) == (in_parts, "floors_failed")


def test_a_candidate_merged_whole_and_taken_back_keeps_the_verdict_it_was_given(
    template_vault: Path, in_parts: str
) -> None:
    clear_by_hand(template_vault)
    _a_pass(template_vault)
    run_git(template_vault, "merge", "-q", "--no-ff", "-m", "by hand", in_parts)
    run_git(template_vault, "revert", "--no-edit", "-m", "1", "HEAD")
    set_by_hand(template_vault, BASELINE)

    assert _a_pass(template_vault).decision is LoopDecision.pass_

    (record,) = _records(template_vault)
    assert _state(record) == ("merged", Outcome.PASSED)
