"""With a topic's floors' switch on, a candidate that fails a floor is refused, and kept whole.

Found before the evaluation, a failure ends the candidate with nothing billed, with a baseline or
without one. Found just before the merge, because the wiki or the switch moved while the candidate
was evaluated, it ends the candidate with its reading and says what moved. A pass killed anywhere in
between leaves a candidate that the next pass ends, and no refusal stops the ones behind it.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import ANY

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, clear_by_hand, set_by_hand
from support.bound import LoopDecision, LoopRunner
from support.source_candidate import stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import PublishesOne, _records, _sha, _turn
from test_content_gate_second_judgement import (
    _a_pass,
    _a_source,
    _Floors,
    _records_of_suggestions,
    _work_alone,
    floors,
)
from test_source_endings import (
    BASELINE,
    NOT_WORSE,
    WORSE,
    _assert_clean,
    _commit,
    _counted,
    _gate_outcome,
    _heads,
    _runner,
    _state,
    _suggestion,
    _while,
    _withdraw,
)
from test_work_gate import _publish

from knotica.core import content_gate, trial_merge
from knotica.core.floors import judge
from knotica.core.floors.recorded import SourceSubject, VerdictRecord
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.lock import span_is_active
from knotica.core.loop import LoopCycleResult

__all__ = ["floors"]

KINDS = pytest.mark.parametrize("publishes", [_work_alone, _a_source], ids=["work", "source"])
BASELINES = pytest.mark.parametrize("baseline", [BASELINE, None], ids=["baseline", "no baseline"])
_WIKI_PAGE = "the-wikis-own.md"


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _published(vault: Path, publishes: PublishesOne, baseline: float | None = BASELINE) -> str:
    """A candidate that waits on a topic whose floors' switch is on."""
    branch = publishes(vault)
    if baseline is not None:
        set_by_hand(vault, baseline)
    _turn(vault, "on")
    return branch


def _pass_asking(vault: Path, asked: list[str | None]) -> LoopCycleResult:
    return _runner(vault, _counted(evaluating(NOT_WORSE), asked)).poll_once()


def _refused_as(record: VerdictRecord) -> tuple[object, ...]:
    fate = record.fate.model_dump()
    return fate["state"], fate["refusal_reason"], fate["scalar"], fate["baseline_scalar"]


def _suggestion_of(record: VerdictRecord) -> str:
    assert isinstance(record.subject, SourceSubject)
    return record.subject.suggestion_id


# --- before the evaluation ------------------------------------------------------------------------


@KINDS
@BASELINES
def test_a_failed_floor_refuses_before_anything_is_billed_and_keeps_every_commit(
    template_vault: Path, floors: _Floors, publishes: PublishesOne, baseline: float | None
) -> None:
    branch = _published(template_vault, publishes, baseline)
    sha = _sha(template_vault, branch)
    floors.failing |= {Floor.TRACEABILITY, Floor.QUOTATIONS}
    asked: list[str | None] = []

    result = _pass_asking(template_vault, asked)

    assert asked == []
    assert (result.acted, result.decision, result.scalar) == (True, LoopDecision.fail, None)
    assert (result.refusal_reason, result.evaluation_asked) == ("floors_failed", False)
    (record,) = _records(template_vault)
    assert result.floors_verdict == record
    assert _refused_as(record) == ("refused", "floors_failed", None, None)
    kept = str(record.fate.model_dump()["kept_at"])
    assert _heads(template_vault, "loop/c/") == {}
    assert _sha(template_vault, kept) == sha, "nothing is committed on what was refused"
    assert _state(template_vault).last_error == "floors_failed: traceability, quotations"
    _assert_clean(template_vault)


@pytest.mark.parametrize(
    ("publishes", "said"),
    [
        (_work_alone, "work refused (floors_failed: traceability, quotations); kept at {kept}"),
        (
            _a_source,
            "source refused (floors_failed: traceability, quotations); quarantined at {kept}",
        ),
    ],
    ids=["work", "source"],
)
def test_the_pass_names_each_failed_floor_once(
    template_vault: Path, floors: _Floors, publishes: PublishesOne, said: str
) -> None:
    _published(template_vault, publishes)
    floors.failing |= {Floor.TRACEABILITY, Floor.QUOTATIONS}

    result = _a_pass(template_vault)

    (record,) = _records(template_vault)
    assert result.message == said.format(kept=record.fate.model_dump()["kept_at"])


@pytest.mark.parametrize(
    ("failing", "sentence"),
    [
        ({Floor.STRUCTURE}, "structure failed; no evaluation was asked"),
        (
            {Floor.TRACEABILITY, Floor.QUOTATIONS},
            "traceability and quotations failed; no evaluation was asked",
        ),
        (
            set(Floor) - {Floor.QUOTATIONS},
            "traceability, structure and source preservation failed; no evaluation was asked",
        ),
    ],
    ids=["one", "two", "three"],
)
def test_the_suggestion_says_in_a_sentence_which_floors_failed_and_stays_approved(
    template_vault: Path, floors: _Floors, failing: set[Floor], sentence: str
) -> None:
    _published(template_vault, _a_source)
    floors.failing |= failing

    _a_pass(template_vault)

    (record,) = _records(template_vault)
    suggestion_id = _suggestion_of(record)
    assert _suggestion(template_vault, suggestion_id).status == "approved"
    assert _gate_outcome(template_vault, suggestion_id) == {
        "verdict": "refused",
        "refusal_reason": "floors_failed",
        "scalar": None,
        "baseline_scalar": None,
        "ref": record.fate.model_dump()["kept_at"],
        "reason": sentence,
        "regressed_questions": [],
        "inputs": ANY,
    }


def test_a_floor_that_asks_for_a_look_refuses_nothing(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(template_vault, _work_alone)
    doubt = Finding(Outcome.DOUBTFUL, None, "a claim", "It may not be sound.")
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, lambda _: FloorResult(1, (doubt,)))

    result = _a_pass(template_vault)

    (record,) = _records(template_vault)
    assert (record.verdict.outcome, record.fate.state) == (Outcome.DOUBTFUL, "merged")
    assert result.evaluation_asked is True


def test_a_failed_floor_is_named_before_a_withdrawn_approval(
    template_vault: Path, floors: _Floors
) -> None:
    _published(template_vault, _a_source)
    floors.failing.add(Floor.STRUCTURE)
    (suggestion,) = _records_of_suggestions(template_vault)
    _withdraw(template_vault, suggestion.suggestion_id)

    assert _a_pass(template_vault).refusal_reason == "floors_failed"


# --- what moved between the judgement and the lock ------------------------------------------------


def _moved_before_the_lock(monkeypatch: pytest.MonkeyPatch, moves: Callable[[], object]) -> None:
    """``moves`` happens once the pass has its verdict and before it takes the lock."""
    real = content_gate.opening_verdict

    def _opening(*args: object) -> VerdictRecord:
        judged = real(*args)
        moves()
        return judged

    monkeypatch.setattr(content_gate, "opening_verdict", _opening)


def test_a_switch_turned_off_before_the_lock_is_taken_refuses_nothing(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(template_vault, _work_alone)
    floors.failing.add(Floor.STRUCTURE)
    _moved_before_the_lock(monkeypatch, lambda: _turn(template_vault, "off"))

    result = _a_pass(template_vault)

    assert result.decision is LoopDecision.pass_
    newest, first = _records(template_vault)
    assert (first.switch, first.fate.state) == ("on", "waiting")
    assert (newest.switch, newest.fate.state) == ("off", "merged")


def test_a_switch_turned_on_before_the_lock_is_taken_refuses_and_bills_nothing(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)
    _moved_before_the_lock(monkeypatch, lambda: _turn(template_vault, "on"))
    asked: list[str | None] = []

    result = _pass_asking(template_vault, asked)

    assert (asked, result.refusal_reason) == ([], "floors_failed")


def test_a_wiki_that_mended_the_fault_before_the_lock_is_taken_refuses_nothing(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(template_vault, _work_alone)
    floors.failing.add(Floor.STRUCTURE)

    def _mended() -> None:
        _commit(template_vault, f"{TOPIC}/{_WIKI_PAGE}", "# the wiki's own\n")
        floors.failing.clear()

    _moved_before_the_lock(monkeypatch, _mended)

    assert _a_pass(template_vault).decision is LoopDecision.pass_


def test_a_wiki_that_broke_a_sound_candidate_before_the_lock_is_taken_refuses_it_with_no_bill(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(template_vault, _work_alone)
    _moved_before_the_lock(monkeypatch, lambda: _the_wiki_breaks_it(template_vault, floors))
    asked: list[str | None] = []

    result = _pass_asking(template_vault, asked)

    assert (asked, result.refusal_reason) == ([], "floors_failed")
    assert floors.under_the_lock == [False, True]


def test_with_nothing_moved_a_sound_candidate_is_judged_once_and_under_no_lock(
    template_vault: Path, floors: _Floors
) -> None:
    _published(template_vault, _work_alone)

    _a_pass(template_vault)

    assert floors.under_the_lock == [False]


def test_a_conflicting_candidate_is_tried_once_under_the_lock(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A trial clones the vault, and every other writer waits for it."""
    _published(template_vault, _work_alone)
    _commit(template_vault, f"{TOPIC}/an-item-0.md", "# the wiki's own words\n")
    real, under_the_lock = trial_merge.trial_merge, []

    def _noted(*args: Any, **options: Any) -> object:
        under_the_lock.append(span_is_active(template_vault))
        return real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _noted)

    assert _a_pass(template_vault).refusal_reason == "merge_conflicted"
    assert under_the_lock == [False, True]


# --- just before the merge ------------------------------------------------------------------------


def _the_wiki_breaks_it(vault: Path, floors: _Floors) -> None:
    _commit(vault, f"{TOPIC}/{_WIKI_PAGE}", "# the wiki's own\n")
    floors.failing.add(Floor.STRUCTURE)


@KINDS
def test_a_wiki_that_broke_the_candidate_meanwhile_refuses_it_with_its_reading(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    sha = _sha(template_vault, _published(template_vault, publishes))

    result = _a_pass(template_vault, lambda: _the_wiki_breaks_it(template_vault, floors))

    second, first = _records(template_vault)
    assert (first.failed_floors, first.fate.state) == ((), "waiting")
    assert _refused_as(second) == ("refused", "floors_failed", NOT_WORSE, BASELINE)
    assert _sha(template_vault, str(second.fate.model_dump()["kept_at"])) == sha
    assert sha not in run_git(template_vault, "rev-list", "HEAD").split()
    assert (result.scalar, result.refusal_reason) == (NOT_WORSE, "floors_failed")
    assert (result.evaluation_asked, result.floors_verdict) == (True, second)
    sentence = (
        "structure failed against the wiki as it stands now; "
        "the evaluation had read 0.95 against 0.5"
    )
    assert f"(floors_failed: {sentence})" in result.message
    assert "floors failed:" not in result.message
    assert _state(template_vault).last_error == f"floors_failed: {sentence}"
    _assert_clean(template_vault)


def test_the_suggestion_of_a_source_refused_after_its_evaluation_holds_the_reading_and_why(
    template_vault: Path, floors: _Floors
) -> None:
    _published(template_vault, _a_source)

    _a_pass(template_vault, lambda: _the_wiki_breaks_it(template_vault, floors))

    newest = _records(template_vault)[0]
    outcome = _gate_outcome(template_vault, _suggestion_of(newest))
    assert (outcome["refusal_reason"], outcome["scalar"]) == ("floors_failed", NOT_WORSE)
    assert outcome["baseline_scalar"] == BASELINE
    assert outcome["reason"] == (
        "structure failed against the wiki as it stands now; "
        "the evaluation had read 0.95 against 0.5"
    )
    assert set(outcome["inputs"]) == {"candidate_tree_sha", "floors_sha"}, (
        "stamped with what the floors' verdict was decided from, not with the reading's inputs"
    )
    assert _heads(template_vault, "loop/r/") == {}


def _nothing(_vault: Path) -> None:
    pass


def _the_wiki_gains_a_page(vault: Path) -> None:
    _commit(vault, f"{TOPIC}/{_WIKI_PAGE}", "# the wiki's own\n")


@pytest.mark.parametrize(
    ("moves_too", "why"),
    [
        (_nothing, "structure failed, and the floors' switch was turned on while it was evaluated"),
        (
            _the_wiki_gains_a_page,
            "structure failed against the wiki as it stands now, and the floors' switch was "
            "turned on while it was evaluated",
        ),
    ],
    ids=["the switch alone", "the switch and the wiki"],
)
def test_a_switch_turned_on_meanwhile_refuses_and_is_named_as_the_cause(
    template_vault: Path, floors: _Floors, moves_too: Callable[[Path], None], why: str
) -> None:
    _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)

    def _turned_on() -> None:
        _turn(template_vault, "on")
        moves_too(template_vault)

    result = _a_pass(template_vault, _turned_on)

    assert result.refusal_reason == "floors_failed"
    assert f"{why}; the evaluation had read 0.95 against 0.5" in result.message


def test_a_trial_that_could_not_be_made_at_first_does_not_say_that_the_wiki_moved(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(template_vault, _work_alone)
    floors.failing.add(Floor.STRUCTURE)
    real = trial_merge.trial_merge

    def _fails(*_args: object, **_options: object) -> None:
        raise OSError("no space left")

    monkeypatch.setattr(trial_merge, "trial_merge", _fails)

    result = _a_pass(template_vault, lambda: monkeypatch.setattr(trial_merge, "trial_merge", real))

    said = "(floors_failed: structure failed; the evaluation had read 0.95 against 0.5)"
    assert said in result.message


def test_a_reading_that_is_worse_is_named_before_a_floor_that_came_to_fail(
    template_vault: Path, floors: _Floors
) -> None:
    _published(template_vault, _work_alone)

    result = _a_pass(
        template_vault, lambda: _the_wiki_breaks_it(template_vault, floors), scalar=WORSE
    )

    assert result.refusal_reason == "worse"


def _merged_by_hand(vault: Path, branch: str) -> None:
    run_git(vault, "merge", "-q", "--no-ff", "-m", "by hand", branch)
    _turn(vault, "on")


def _not_yet(_vault: Path, _branch: str) -> None:
    pass


@pytest.mark.parametrize(
    ("beforehand", "meanwhile"),
    [(_merged_by_hand, _not_yet), (_not_yet, _merged_by_hand)],
    ids=["before the pass", "during the evaluation"],
)
def test_a_candidate_a_person_has_merged_is_never_refused_by_a_floor(
    template_vault: Path,
    floors: _Floors,
    beforehand: Callable[[Path, str], None],
    meanwhile: Callable[[Path, str], None],
) -> None:
    """Its verdict was given while it waited, and stands."""
    branch = _work_alone(template_vault)
    floors.failing.add(Floor.STRUCTURE)
    _a_pass(template_vault)
    set_by_hand(template_vault, BASELINE)
    beforehand(template_vault, branch)

    result = _a_pass(template_vault, lambda: meanwhile(template_vault, branch))

    assert result.decision is LoopDecision.pass_
    (record,) = _records(template_vault)
    assert (record.failed_floors, record.fate.state) == ((Floor.STRUCTURE,), "merged")
    assert _heads(template_vault, "work/refused/") == {}


# --- a pass that was killed -----------------------------------------------------------------------


def _dies(*_args: object, **_options: object) -> None:
    raise KeyboardInterrupt


def _before_the_ending_is_recorded(monkeypatch: pytest.MonkeyPatch, _runner: LoopRunner) -> None:
    monkeypatch.setattr(content_gate, "record_ending", _dies)


def _before_the_candidate_leaves_its_name(
    monkeypatch: pytest.MonkeyPatch, runner: LoopRunner
) -> None:
    monkeypatch.setattr(runner._vcs, "publish_branch", _dies)


KILLED = pytest.mark.parametrize(
    ("killed", "recorded_as"),
    [
        pytest.param(_before_the_ending_is_recorded, "waiting", id="before its ending"),
        pytest.param(_before_the_candidate_leaves_its_name, "refused", id="after its ending"),
    ],
)
Killed = Callable[[pytest.MonkeyPatch, LoopRunner], None]


def _killed_pass(monkeypatch: pytest.MonkeyPatch, runner: LoopRunner, killed: Killed) -> None:
    with monkeypatch.context() as during_the_pass:
        killed(during_the_pass, runner)
        with pytest.raises(KeyboardInterrupt):
            runner.poll_once()


@KINDS
@BASELINES
@KILLED
def test_the_next_pass_refuses_what_a_killed_one_left(
    template_vault: Path,
    floors: _Floors,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
    baseline: float | None,
    killed: Killed,
    recorded_as: str,
) -> None:
    branch = _published(template_vault, publishes, baseline)
    floors.failing.add(Floor.STRUCTURE)
    _killed_pass(monkeypatch, _runner(template_vault), killed)
    assert [one.fate.state for one in _records(template_vault)] == [recorded_as]
    assert branch in _heads(template_vault, "loop/c/")
    asked: list[str | None] = []

    result = _pass_asking(template_vault, asked)

    assert (result.branch, result.refusal_reason, asked) == (branch, "floors_failed", [])
    assert _heads(template_vault, "loop/c/") == {}
    (record,) = _records(template_vault)
    assert _refused_as(record)[:2] == ("refused", "floors_failed")


@KILLED
def test_a_refusal_after_the_evaluation_that_was_killed_is_ended_though_the_baseline_is_gone(
    template_vault: Path,
    floors: _Floors,
    monkeypatch: pytest.MonkeyPatch,
    killed: Killed,
    recorded_as: str,
) -> None:
    """Its first verdict passed and says that it waits; the later one is what ends it."""
    branch = _published(template_vault, _work_alone)
    meanwhile = _while(lambda: _the_wiki_breaks_it(template_vault, floors), evaluating(NOT_WORSE))
    _killed_pass(monkeypatch, _runner(template_vault, meanwhile), killed)
    assert [one.fate.state for one in _records(template_vault)] == [recorded_as, "waiting"]
    clear_by_hand(template_vault)

    result = _a_pass(template_vault)

    assert (result.branch, result.refusal_reason) == (branch, "floors_failed")
    assert _heads(template_vault, "loop/c/") == {}


def test_a_failed_candidate_a_person_merges_after_the_pass_was_killed_is_not_refused(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch = _published(template_vault, _work_alone)
    floors.failing.add(Floor.STRUCTURE)
    _killed_pass(monkeypatch, _runner(template_vault), _before_the_ending_is_recorded)
    run_git(template_vault, "merge", "-q", "--no-ff", "-m", "by hand", branch)

    assert _a_pass(template_vault).decision is LoopDecision.pass_
    (record,) = _records(template_vault)
    assert (record.switch, record.failed_floors) == ("on", (Floor.STRUCTURE,))
    assert record.fate.state == "merged"


# --- published again, with no baseline ------------------------------------------------------------


def test_refused_work_published_again_unchanged_is_refused_again_and_blocks_none_behind_it(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _published(template_vault, _work_alone, None)
    sha = _sha(template_vault, branch)
    floors.failing.add(Floor.STRUCTURE)
    _a_pass(template_vault)
    run_git(template_vault, "branch", branch, sha)
    behind = _publish(template_vault, "b-item")[0]

    taken = [_a_pass(template_vault) for _ in range(3)]

    assert [one.branch for one in taken] == [branch, behind, None]
    assert [one.refusal_reason for one in taken] == ["floors_failed", "floors_failed", None]


def test_refused_work_that_the_wiki_as_it_is_again_bears_out_waits_and_is_taken_up_once_at_most(
    template_vault: Path, floors: _Floors
) -> None:
    """The verdict that stands is an older one that passed, though the newest one failed."""
    branch = _published(template_vault, _work_alone)
    sha = _sha(template_vault, branch)
    _a_pass(template_vault, lambda: _the_wiki_breaks_it(template_vault, floors))
    run_git(template_vault, "rm", "-q", f"{TOPIC}/{_WIKI_PAGE}")
    run_git(template_vault, "commit", "-q", "-m", "the wiki drops its page")
    floors.failing.clear()
    clear_by_hand(template_vault)
    run_git(template_vault, "branch", branch, sha)
    behind = _publish(template_vault, "b-item")[0]

    taken = [_a_pass(template_vault).branch for _ in range(3)]

    assert behind in taken
    assert taken[-1] is None
    assert _heads(template_vault, "work/refused/") != {}
    assert set(_heads(template_vault, "loop/c/")) == {branch, behind}


def test_refused_work_published_again_once_the_wiki_mended_it_waits(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _published(template_vault, _work_alone, None)
    sha = _sha(template_vault, branch)
    floors.failing.add(Floor.STRUCTURE)
    _a_pass(template_vault)
    run_git(template_vault, "branch", branch, sha)
    _commit(template_vault, f"{TOPIC}/{_WIKI_PAGE}", "# the wiki's own\n")
    floors.failing.clear()

    taken = [_a_pass(template_vault) for _ in range(2)]

    assert [(one.branch, one.decision) for one in taken] == [
        (branch, LoopDecision.none),
        (None, LoopDecision.none),
    ]
    assert [one.fate.state for one in _records(template_vault)] == ["waiting", "refused"]
