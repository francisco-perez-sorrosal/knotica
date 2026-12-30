"""Whether a candidate merges is asked again, whatever verdict is on record for the same wiki.

The wiki a verdict is kept for leaves out what lies below a dot name, and such a file takes part in
a merge all the same: a prompt that two sides changed is a conflict. So a verdict given with no
merged result is no answer once the candidate merges, and a sound one is none once it does not.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, VaultVcs
from support.source_candidate import stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import PublishesOne, _records, _sha
from test_content_gate_second_judgement import _a_source, _Floors, _work_alone, floors
from test_source_endings import BASELINE, NOT_WORSE, _commit, _counted, _heads, _runner, _while

from knotica.core import trial_merge
from knotica.core.floors.recorded import VerdictRecord
from knotica.core.floors.verdict import Floor, Outcome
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
