"""What the content gate does when the wiki or the switch moved while a candidate was evaluated.

An evaluation takes minutes, so its candidate is judged again just before it would land, and the
verdict given then is the one that takes the ending. What the loop itself writes is no change, and a
candidate that is not going to land is not judged again. A candidate known not to merge is never
evaluated at all: it ends at once, with a baseline or without one.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.source_candidate import (
    approved_suggestion,
    publish_source_candidate,
    stub_headless_trainset_grower,
)
from support.vault import run_git
from test_content_gate import _write_a_page_of_the_wiki
from test_content_gate_floors import BOTH_KINDS, PublishesOne, _records, _sha, _some_work, _turn
from test_source_endings import (
    _assert_clean,
    _gate_outcome,
    BASELINE,
    NOT_WORSE,
    WORSE,
    _changes_a_guarded_record,
    _commit,
    _conflicts,
    _counted,
    _failing,
    _has_a_history_of_its_own,
    _heads,
    _runner,
    _while,
    _withdraw,
)
from test_work_gate import _publish

from knotica.core import trial_merge
from knotica.core.content_gate import standing_verdict
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors import judge
from knotica.core.floors.recorded import verdict_record_path
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.gapfill import suggestions_path
from knotica.core.lock import span_is_active
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import loop_state_path
from knotica.core.operations.record_floor_verdict import record_floor_verdict
from knotica.core.records import SuggestionRecord, parse_suggestions_jsonl
from knotica.core.work_gate import WorkCandidate
from knotica.store import LocalFSStore


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


@dataclass
class _Floors:
    """The four floors, of which each in ``failing`` fails; every judgement notes the lock."""

    failing: set[Floor] = field(default_factory=set)
    under_the_lock: list[bool] = field(default_factory=list)


@pytest.fixture
def floors(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> _Floors:
    standing_in = _Floors()

    def _check_of(floor: Floor) -> Callable[[Any], FloorResult]:
        def _check(_change: Any) -> FloorResult:
            if floor is Floor.TRACEABILITY:
                standing_in.under_the_lock.append(span_is_active(template_vault))
            failed = Finding(Outcome.FAILED, None, "a claim", "It is not sound.")
            return FloorResult(1, (failed,) if floor in standing_in.failing else ())

        return _check

    for floor in Floor:
        monkeypatch.setitem(judge.FLOOR_CHECKS, floor, _check_of(floor))
    return standing_in


def _a_source(vault: Path) -> str:
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-end", gap_id="gap-end")
    return publish_source_candidate(vault, store, suggestion_id)


def _a_source_under_a_baseline(vault: Path) -> str:
    branch = _a_source(vault)
    set_by_hand(vault, BASELINE)
    return branch


def _a_pass(
    vault: Path, meanwhile: Callable[[], object] = lambda: None, scalar: float = NOT_WORSE
) -> LoopCycleResult:
    return _runner(vault, _while(meanwhile, evaluating(scalar))).poll_once()


# --- judged again just before the merge -----------------------------------------------------------


@BOTH_KINDS
def test_a_wiki_that_moved_during_the_evaluation_has_the_candidate_judged_again(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    """With the switch off the second verdict only reports, and it is the one that says merged."""
    sha = _sha(template_vault, publishes(template_vault))

    def _the_wiki_moves() -> None:
        _write_a_page_of_the_wiki(template_vault)
        floors.failing.add(Floor.STRUCTURE)

    result = _a_pass(template_vault, _the_wiki_moves)

    second, first = _records(template_vault)
    assert (first.failed_floors, first.fate.state) == ((), "waiting")
    assert (second.failed_floors, second.fate.state) == ((Floor.STRUCTURE,), "merged")
    assert floors.under_the_lock == [False, False]
    assert result.floors_verdict == second
    assert sha in run_git(template_vault, "rev-list", "HEAD").split()


def test_a_switch_turned_during_the_evaluation_has_the_candidate_judged_again(
    template_vault: Path, floors: _Floors
) -> None:
    _some_work(template_vault)

    _a_pass(template_vault, lambda: _turn(template_vault, "on"))

    second, first = _records(template_vault)
    assert (first.switch, first.fate.state) == ("off", "waiting")
    assert (second.switch, second.fate.state) == ("on", "merged")


@BOTH_KINDS
def test_what_the_loop_writes_is_no_change_and_the_first_verdict_takes_the_ending(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    publishes(template_vault)

    _a_pass(template_vault, lambda: set_by_hand(template_vault, BASELINE + 0.01))

    (record,) = _records(template_vault)
    assert record.fate.state == "merged"
    assert floors.under_the_lock == [False]


def test_a_wiki_that_moves_once_more_is_judged_under_the_lock_and_that_verdict_ends_it(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _some_work(template_vault)
    pages = ["the third page.md", "the second page.md"]

    def _another_page() -> None:
        _commit(template_vault, f"{TOPIC}/{pages.pop()}", "# the wiki's own\n")

    # The wiki moves during the evaluation, and again right after the second judgement read it.
    def _judged_and_then_moved(change: Any) -> FloorResult:
        floors.under_the_lock.append(span_is_active(template_vault))
        if len(floors.under_the_lock) == 2:
            _another_page()
        return FloorResult(1)

    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.TRACEABILITY, _judged_and_then_moved)

    _a_pass(template_vault, _another_page)

    assert floors.under_the_lock == [False, False, True]
    third, second, first = _records(template_vault)
    assert [one.fate.state for one in (first, second, third)] == ["waiting", "waiting", "merged"]


@pytest.mark.parametrize(
    ("evaluate", "reason"),
    [(evaluating(WORSE), "worse"), (_failing, "evaluation_failed")],
    ids=["worse", "not evaluated"],
)
def test_a_candidate_that_will_not_land_is_not_judged_again(
    template_vault: Path, floors: _Floors, evaluate: Callable[..., object], reason: str
) -> None:
    _some_work(template_vault)

    _runner(
        template_vault, _while(lambda: _write_a_page_of_the_wiki(template_vault), evaluate)
    ).poll_once()

    (record,) = _records(template_vault)
    assert record.fate.model_dump()["refusal_reason"] == reason
    assert floors.under_the_lock == [False]


def test_a_baseline_lowered_during_the_comparison_is_judged_under_the_lock(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It read worse before the lock was taken and no longer does: no verdict is skipped."""
    _some_work(template_vault)
    runner = _runner(
        template_vault,
        _while(lambda: _write_a_page_of_the_wiki(template_vault), evaluating(WORSE)),
    )
    compared = runner._golden_manifest_sha

    def _a_person_lowers_it_then() -> str | None:
        found = compared()
        if not span_is_active(template_vault):
            set_by_hand(template_vault, WORSE)
        return found

    monkeypatch.setattr(runner, "_golden_manifest_sha", _a_person_lowers_it_then)

    result = runner.poll_once()

    assert result.decision is LoopDecision.pass_
    second, first = _records(template_vault)
    assert (first.fate.state, second.fate.state) == ("waiting", "merged")
    assert floors.under_the_lock == [False, True]


def test_a_conflict_that_came_during_the_evaluation_keeps_the_reading(
    template_vault: Path,
) -> None:
    branch = _a_source_under_a_baseline(template_vault)

    result = _a_pass(template_vault, lambda: _conflicts(template_vault, branch))

    second, first = _records(template_vault)
    assert first.fate.state == "waiting"
    assert second.verdict.outcome is Outcome.DOUBTFUL
    ending = second.fate.model_dump()
    assert (ending["refusal_reason"], ending["scalar"]) == ("merge_conflicted", NOT_WORSE)
    outcome = _gate_outcome(template_vault, second.subject.model_dump()["suggestion_id"])
    assert (outcome["refusal_reason"], outcome["scalar"]) == ("merge_conflicted", NOT_WORSE)
    assert _heads(template_vault, "loop/r/") == {}
    _assert_clean(template_vault)
    assert (result.refusal_reason, result.evaluation_asked) == ("merge_conflicted", True)


def test_a_candidate_a_person_merged_during_the_evaluation_keeps_its_verdict(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _some_work(template_vault)

    _a_pass(
        template_vault,
        lambda: run_git(template_vault, "merge", "-q", "--no-ff", "-m", "by hand", branch),
    )

    (record,) = _records(template_vault)
    assert (record.verdict.outcome, record.fate.state) == (Outcome.PASSED, "merged")
    assert floors.under_the_lock == [False]


def test_a_candidate_ended_elsewhere_during_the_evaluation_gets_no_second_record(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _some_work(template_vault)

    def _another_pass_ends_it() -> None:
        run_git(template_vault, "branch", "-m", branch, "ended/elsewhere")
        _write_a_page_of_the_wiki(template_vault)

    result = _a_pass(template_vault, _another_pass_ends_it)

    (record,) = _records(template_vault)
    assert (record.fate.state, result.decision) == ("waiting", LoopDecision.none)
    assert (result.acted, result.evaluation_asked) == (True, True)


def test_a_record_damaged_during_the_evaluation_stops_the_merge(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _some_work(template_vault)
    damaged: list[str] = []

    def _damage() -> None:
        damaged.append(verdict_record_path(TOPIC, _records(template_vault)[0].id))
        _commit(template_vault, damaged[0], "{ no record")

    with pytest.raises(KnoticaError) as stopped:
        _a_pass(template_vault, _damage)

    assert stopped.value.code is ErrorCode.RECORD_UNREADABLE
    assert damaged[0] in stopped.value.message
    assert branch in _heads(template_vault, "loop/c/")
    assert _sha(template_vault, branch) not in run_git(template_vault, "rev-list", "HEAD").split()


# --- known not to merge ---------------------------------------------------------------------------


def _wiki_has_that_page(vault: Path, _branch: str) -> None:
    _commit(vault, f"{TOPIC}/an-item-0.md", "# the wiki's own words\n")
    _conflicts(vault, _branch)


CANNOT_MERGE = pytest.mark.parametrize(
    ("spoil", "reason", "cause"),
    [
        pytest.param(
            _wiki_has_that_page,
            "merge_conflicted",
            "conflicts with the default branch in ",
            id="conflict",
        ),
        pytest.param(
            _has_a_history_of_its_own,
            "merge_conflicted",
            "shares no history with the default branch",
            id="no shared history",
        ),
        pytest.param(
            _changes_a_guarded_record,
            "merge_guarded",
            f"the merge guard refuses what the candidate changes in {loop_state_path(TOPIC)}",
            id="merge guard",
        ),
    ],
)


def _work_alone(vault: Path) -> str:
    return _publish(vault, "an-item")[0]


@pytest.mark.parametrize("publishes", [_work_alone, _a_source], ids=["work", "source"])
@pytest.mark.parametrize("baseline", [BASELINE, None], ids=["baseline", "no baseline"])
@CANNOT_MERGE
def test_a_candidate_known_not_to_merge_ends_at_once_and_bills_nothing(
    template_vault: Path,
    publishes: PublishesOne,
    baseline: float | None,
    spoil: Callable[[Path, str], None],
    reason: str,
    cause: str,
) -> None:
    branch = publishes(template_vault)
    spoil(template_vault, branch)
    sha = _sha(template_vault, branch)
    if baseline is not None:
        set_by_hand(template_vault, baseline)
    asked: list[str | None] = []

    result = _runner(template_vault, _counted(evaluating(NOT_WORSE), asked)).poll_once()

    assert asked == []
    assert (result.acted, result.decision, result.scalar) == (True, LoopDecision.fail, None)
    assert (result.refusal_reason, result.evaluation_asked) == (reason, False)
    assert reason in result.message and cause in result.message
    (record,) = _records(template_vault)
    ending = record.fate.model_dump()
    assert (ending["refusal_reason"], ending["scalar"], ending["baseline_scalar"]) == (
        reason,
        None,
        None,
    )
    assert _sha(template_vault, ending["kept_at"]) == sha
    assert _heads(template_vault, "loop/c/") == {}


def _recorded_by_a_pass_that_was_killed(vault: Path, branch: str) -> None:
    candidate = WorkCandidate(_runner(vault), branch, _sha(vault, branch))
    judged = standing_verdict(candidate.runner, candidate)
    record_floor_verdict(LocalFSStore(vault), vault, judged, principal=TEST_PRINCIPAL)


def test_a_verdict_found_on_record_still_tells_that_the_candidate_cannot_merge(
    template_vault: Path,
) -> None:
    branch = _some_work(template_vault)
    _wiki_has_that_page(template_vault, branch)
    _recorded_by_a_pass_that_was_killed(template_vault, branch)
    asked: list[str | None] = []

    result = _runner(template_vault, _counted(evaluating(NOT_WORSE), asked)).poll_once()

    assert (asked, result.refusal_reason) == ([], "merge_conflicted")


def test_a_refused_candidate_published_again_unchanged_ends_the_same_way(
    template_vault: Path,
) -> None:
    branch = _some_work(template_vault)
    sha = _sha(template_vault, branch)
    _wiki_has_that_page(template_vault, branch)
    _runner(template_vault).poll_once()
    run_git(template_vault, "branch", branch, sha)

    result = _runner(template_vault).poll_once()

    assert (result.branch, result.refusal_reason) == (branch, "merge_conflicted")
    assert result.evaluation_asked is False
    assert _heads(template_vault, "loop/c/") == {}


@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_a_trial_that_cannot_be_made_says_nothing_against_the_candidate(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    _some_work(template_vault)

    def _fails(*_args: object, **_options: object) -> None:
        raise error("no space left")

    monkeypatch.setattr(trial_merge, "trial_merge", _fails)

    assert _a_pass(template_vault).decision is LoopDecision.pass_


def test_no_merge_is_tried_under_the_lock_for_a_candidate_the_floors_could_judge(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A trial clones the vault: every other writer would wait for it."""
    _some_work(template_vault)
    real, under_the_lock = trial_merge.trial_merge, []

    def _noted(*args: Any, **options: Any) -> object:
        under_the_lock.append(span_is_active(template_vault))
        return real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _noted)

    _a_pass(template_vault)

    assert under_the_lock == [False]


def test_a_source_not_approved_any_more_is_refused_for_that_though_it_conflicts_too(
    template_vault: Path,
) -> None:
    branch = _a_source_under_a_baseline(template_vault)
    _conflicts(template_vault, branch)
    (suggestion,) = _records_of_suggestions(template_vault)
    _withdraw(template_vault, suggestion.suggestion_id)

    assert _a_pass(template_vault).refusal_reason == "suggestion_not_approved"


def _records_of_suggestions(vault: Path) -> list[SuggestionRecord]:
    return parse_suggestions_jsonl(LocalFSStore(vault).read_text(suggestions_path(TOPIC)))


def test_a_guard_refusal_names_the_verdicts_and_the_floors_switch_among_what_to_leave_alone(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", "-b", f"loop/c/{TOPIC}/a-prompt-change")
    _commit(template_vault, f"{TOPIC}/.knotica/floors.json", "{}\n")
    run_git(template_vault, "checkout", "-q", default)

    with pytest.raises(KnoticaError) as refused:
        _a_pass(template_vault)

    assert refused.value.fix is not None
    assert "its verdict records, its floors' switch" in refused.value.fix


def test_a_conflict_gone_when_the_lock_is_taken_refuses_nothing(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What ends a candidate is read under the lock that ends it."""
    branch = _some_work(template_vault)
    _wiki_has_that_page(template_vault, branch)
    real = trial_merge.trial_merge

    def _the_wiki_drops_its_page_after_the_first(*args: Any, **options: Any) -> object:
        if span_is_active(template_vault) and (template_vault / TOPIC / "an-item-0.md").exists():
            run_git(template_vault, "rm", "-q", f"{TOPIC}/an-item-0.md")
            run_git(template_vault, "commit", "-q", "-m", "the wiki drops its page")
        return real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _the_wiki_drops_its_page_after_the_first)

    result = _a_pass(template_vault)

    assert result.decision is LoopDecision.pass_
    second, first = _records(template_vault)
    assert (first.verdict.outcome, first.fate.state) == (Outcome.DOUBTFUL, "waiting")
    assert second.fate.state == "merged"


# --- the words of a pass --------------------------------------------------------------------------


@pytest.mark.parametrize("scalar", [NOT_WORSE, WORSE], ids=["merged", "worse"])
def test_the_failed_floors_are_named_after_the_words_of_the_ending(
    template_vault: Path, floors: _Floors, scalar: float
) -> None:
    _some_work(template_vault)
    floors.failing |= {Floor.TRACEABILITY, Floor.SOURCE_PRESERVATION}

    message = _a_pass(template_vault, scalar=scalar).message

    today, _, floors_said = message.partition("; floors failed: ")
    assert floors_said == "traceability, source preservation (the switch is off)"
    assert today.startswith("passed gate; merged" if scalar == NOT_WORSE else "work refused (worse")


def test_an_ending_with_no_failed_floor_says_nothing_of_the_floors(
    template_vault: Path, floors: _Floors
) -> None:
    _some_work(template_vault)

    assert "floors" not in _a_pass(template_vault).message


def test_a_pass_that_only_judged_has_acted_and_names_what_failed(
    template_vault: Path, floors: _Floors
) -> None:
    _work_alone(template_vault)
    floors.failing.add(Floor.SOURCE_PRESERVATION)

    result = _a_pass(template_vault)

    assert (result.acted, result.evaluation_asked, result.decision) == (
        True,
        False,
        LoopDecision.none,
    )
    assert result.message == (
        "floors judged (failed: source preservation); the candidate waits for a frozen baseline"
    )
