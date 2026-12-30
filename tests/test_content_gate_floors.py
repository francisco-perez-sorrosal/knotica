"""The floors' verdict in the content gate: judged and recorded before anything is evaluated.

The floors judge what a candidate's merge would leave on the default branch, and their verdict is on
record before an evaluation is asked for. At the end the record says what became of the candidate.
What cannot be judged asks for a look and stops no pass; a record that cannot be read stops its
candidate.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, VaultVcs
from support.principal import TEST_PRINCIPAL
from support.source_candidate import INGESTED_PAGE, stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate import (
    _nothing,
    _refs,
    _the_approval_is_withdrawn,
    _the_wiki_conflicts,
    _write_a_page_of_the_wiki,
)
from test_source_endings import (
    BASELINE,
    NOT_WORSE,
    WORSE,
    _conflicts,
    _failing,
    _has_a_history_of_its_own,
    _published_source,
    _runner,
    _while,
)
from test_work_gate import _publish

from knotica.core import trial_merge
from knotica.core.content_gate import standing_verdict
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors import judge
from knotica.core.floors.read import ChangeReader
from knotica.core.floors.recorded import VerdictRecord, read_verdicts, verdict_record_path
from knotica.core.floors.verdict import Floor, Outcome
from knotica.core.operations.record_floor_verdict import record_floor_verdict
from knotica.core.operations.switch_floors import switch_floors, switch_request
from knotica.core.work_gate import WorkCandidate
from knotica.store import LocalFSStore

Evaluate = Callable[..., object]


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


# --- the floors' verdict, before the evaluation --------------------------------------------------

PublishesOne = Callable[[Path], str]


def _a_source(vault: Path) -> str:
    return _published_source(vault)[1]


def _some_work(vault: Path) -> str:
    set_by_hand(vault, BASELINE)
    return _publish(vault, "an-item")[0]


BOTH_KINDS = pytest.mark.parametrize("publishes", [_some_work, _a_source], ids=["work", "source"])


def _records(vault: Path) -> tuple[VerdictRecord, ...]:
    """Every verdict the default branch keeps, newest first; none may be unreadable."""
    found = read_verdicts(VaultVcs(vault), [TOPIC])[TOPIC]
    assert found.unreadable == ()
    return found.records


def _sha(vault: Path, ref: str) -> str:
    return run_git(vault, "rev-parse", ref).strip()


def _turn(vault: Path, state: str) -> None:
    request = switch_request(state=state, mode="apply")
    switch_floors(
        LocalFSStore(vault), vault, topic=TOPIC, request=request, principal=TEST_PRINCIPAL
    )


@BOTH_KINDS
def test_the_verdict_is_kept_as_waiting_before_the_evaluation_is_asked(
    template_vault: Path, publishes: PublishesOne
) -> None:
    branch = publishes(template_vault)
    sha, tip = _sha(template_vault, branch), _sha(template_vault, "HEAD")
    kept_then: list[tuple[VerdictRecord, ...]] = []
    evaluate = _while(lambda: kept_then.append(_records(template_vault)), evaluating(NOT_WORSE))

    _runner(template_vault, evaluate).poll_once()

    ((record,),) = kept_then
    assert (record.verdict.commit, record.branch, record.fate.state) == (sha, branch, "waiting")
    # The union rule is made sure of first, so the base may be one commit past the tip.
    assert record.verdict.base in (tip, _child_of(template_vault, tip))
    assert (record.switch, record.judged_by) == ("off", TEST_PRINCIPAL)


def _child_of(vault: Path, commit: str) -> str:
    return run_git(vault, "rev-list", "--first-parent", "--reverse", f"{commit}..HEAD").split()[0]


@pytest.mark.parametrize(
    ("evaluate", "beforehand", "fate"),
    [
        (evaluating(NOT_WORSE), _nothing, ("merged", None, NOT_WORSE, BASELINE)),
        (evaluating(WORSE), _nothing, ("refused", "worse", WORSE, BASELINE)),
        (
            evaluating(NOT_WORSE),
            _the_wiki_conflicts,
            ("refused", "merge_conflicted", None, None),
        ),
        (_failing, _nothing, ("refused", "evaluation_failed", None, None)),
        (
            evaluating(NOT_WORSE),
            _the_approval_is_withdrawn,
            ("refused", "suggestion_not_approved", None, None),
        ),
    ],
    ids=["merged", "worse", "conflict", "not evaluated", "not approved"],
)
def test_the_record_and_the_pass_say_what_became_of_the_candidate(
    template_vault: Path,
    evaluate: Evaluate,
    beforehand: Callable[[Path, str, str], None],
    fate: tuple[str, str | None, float | None, float | None],
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    beforehand(template_vault, branch, suggestion_id)
    sha = _sha(template_vault, branch)

    result = _runner(template_vault, evaluate).poll_once()

    (record,) = _records(template_vault)
    shown = record.fate.model_dump()
    state, reason, scalar, baseline = fate
    assert (shown["state"], shown.get("refusal_reason")) == (state, reason)
    assert (shown["scalar"], shown["baseline_scalar"]) == (scalar, baseline)
    if state == "refused":
        assert _sha(template_vault, str(shown["kept_at"])) in (
            sha,
            _sha(template_vault, f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"),
        )
    assert record.subject.model_dump() == {"kind": "source", "suggestion_id": suggestion_id}
    assert (result.floors_verdict, result.refusal_reason) == (record, reason)
    ended_at_once = reason in ("suggestion_not_approved", "merge_conflicted")
    assert result.evaluation_asked is not ended_at_once


@pytest.mark.parametrize(("scalar", "root"), [(WORSE, "refused"), (None, "failed")])
def test_the_record_of_refused_work_names_the_branch_it_is_kept_at(
    template_vault: Path, scalar: float | None, root: str
) -> None:
    sha = _sha(template_vault, _some_work(template_vault))

    result = _runner(template_vault, _failing if scalar is None else evaluating(scalar)).poll_once()

    (record,) = _records(template_vault)
    kept_at = f"work/{root}/{TOPIC}/an-item.{sha[:12]}"
    assert record.fate.model_dump()["kept_at"] == kept_at
    assert _sha(template_vault, kept_at) == sha
    assert record.subject.model_dump() == {"kind": "work", "work_item": "an-item"}
    assert result.floors_verdict == record


@BOTH_KINDS
@pytest.mark.parametrize(
    ("scalar", "gives_way", "state"),
    [
        pytest.param(NOT_WORSE, "delete_branch", "merged", id="merged, its name still there"),
        pytest.param(WORSE, "publish_branch", "refused", id="refused, not moved yet"),
    ],
)
def test_a_pass_that_dies_halfway_through_an_ending_has_recorded_it(
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
    scalar: float,
    gives_way: str,
    state: str,
) -> None:
    """The candidate is still at its name then, so the next pass ends it again and for good."""
    branch = publishes(template_vault)
    runner = _runner(template_vault, evaluating(scalar))

    def _dies(*_args: object, **_options: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as during_the_pass:
        during_the_pass.setattr(runner._vcs, gives_way, _dies)
        with pytest.raises(KeyboardInterrupt):
            runner.poll_once()

    assert VaultVcs(template_vault).branch_exists(branch)
    assert [one.fate.state for one in _records(template_vault)] == [state]

    runner.poll_once()

    assert not VaultVcs(template_vault).branch_exists(branch)
    assert _records(template_vault)[0].fate.state == state


# --- what cannot be judged asks for a look -------------------------------------------------------


def _reasons(record: VerdictRecord) -> set[str]:
    return {one.reason for floor in Floor for one in record.verdict.of(floor).findings}


@pytest.mark.parametrize(
    ("spoil", "says"),
    [
        pytest.param(
            _conflicts, f"conflicts with the default branch in {INGESTED_PAGE}", id="conflict"
        ),
        pytest.param(
            _has_a_history_of_its_own, "shares no history with the default branch", id="unrelated"
        ),
    ],
)
def test_a_candidate_that_cannot_be_merged_is_doubtful_on_every_floor_and_says_why(
    template_vault: Path, spoil: Callable[[Path, str], None], says: str
) -> None:
    spoil(template_vault, _a_source(template_vault))

    _runner(template_vault).poll_once()

    (record,) = _records(template_vault)
    assert {record.verdict.of(floor).outcome for floor in Floor} == {Outcome.DOUBTFUL}
    (reason,) = _reasons(record)
    assert says in reason


def _no_trial(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fails(*_args: object, **_options: object) -> None:
        raise OSError("no space left on /a/secret/place")

    monkeypatch.setattr(trial_merge, "new_scratch_directory", _fails)


def _no_change_to_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fails(*_args: object) -> None:
        raise ValueError("a fault at /a/secret/place")

    monkeypatch.setattr(ChangeReader, "commit", _fails)


@pytest.mark.parametrize(
    ("breaks", "reason"),
    [
        pytest.param(_no_trial, "the trial merge could not be made", id="the trial merge"),
        pytest.param(_no_change_to_read, "judging the candidate raised ValueError", id="reading"),
    ],
)
def test_a_fault_while_judging_reads_look_and_the_pass_goes_on(
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    breaks: Callable[[pytest.MonkeyPatch], None],
    reason: str,
) -> None:
    _some_work(template_vault)
    breaks(monkeypatch)

    result = _runner(template_vault).poll_once()

    (record,) = _records(template_vault)
    assert (record.verdict.outcome, _reasons(record)) == (Outcome.DOUBTFUL, {reason})
    assert result.decision is LoopDecision.pass_


# --- which verdict stands ------------------------------------------------------------------------


@dataclass
class _Work:
    """Work that waits, and the means to judge it without a pass."""

    vault: Path
    branch: str

    @property
    def candidate(self) -> WorkCandidate:
        return WorkCandidate(_runner(self.vault), self.branch, _sha(self.vault, self.branch))

    def judged(self) -> VerdictRecord:
        return standing_verdict(self.candidate.runner, self.candidate)

    def recorded(self) -> VerdictRecord:
        store = LocalFSStore(self.vault)
        record = self.judged()
        return record_floor_verdict(store, self.vault, record, principal=TEST_PRINCIPAL).record


@pytest.fixture
def waiting(template_vault: Path) -> _Work:
    return _Work(template_vault, _some_work(template_vault))


def _is_not_judged_again(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fails(*_args: object, **_options: object) -> None:
        raise AssertionError("the candidate was judged again")

    monkeypatch.setattr(trial_merge, "trial_merge", _fails)


def test_judging_alone_writes_nothing(waiting: _Work) -> None:
    before = _refs(waiting.vault)

    waiting.judged()

    assert (_refs(waiting.vault), _records(waiting.vault)) == (before, ())
    assert run_git(waiting.vault, "status", "--porcelain") == ""


def test_the_verdict_of_the_present_switch_stands_and_not_the_newest(
    waiting: _Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    under_off = waiting.recorded()
    _turn(waiting.vault, "on")
    under_on = waiting.recorded()
    _turn(waiting.vault, "off")
    _is_not_judged_again(monkeypatch)

    assert _records(waiting.vault) == (under_on, under_off)
    assert waiting.judged() == under_off


def test_a_change_of_the_wiki_is_judged_again_and_a_record_of_the_loop_is_not(
    waiting: _Work,
) -> None:
    first = waiting.recorded()
    set_by_hand(waiting.vault, BASELINE + 0.01)
    assert waiting.judged() == first

    _write_a_page_of_the_wiki(waiting.vault)

    second = waiting.judged()
    assert second.id != first.id
    assert second.verdict.base == _sha(waiting.vault, "HEAD")


def test_a_wiki_that_moves_while_the_trial_is_made_is_the_one_the_record_names(
    waiting: _Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = trial_merge.trial_merge

    def _once_the_wiki_moved(*args: Any, **options: Any) -> object:
        _write_a_page_of_the_wiki(waiting.vault)
        return real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _once_the_wiki_moved)

    record = waiting.judged()

    tip = _sha(waiting.vault, "HEAD")
    assert record.verdict.base == tip
    assert record.wiki_digest == trial_merge.wiki_digest(VaultVcs(waiting.vault), tip)


def test_a_verdict_given_before_the_default_branch_took_the_candidate_stands(
    waiting: _Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = waiting.recorded()
    run_git(waiting.vault, "merge", "-q", "--no-ff", "-m", "by hand", waiting.branch)
    _is_not_judged_again(monkeypatch)

    assert waiting.judged() == given


def test_a_candidate_the_default_branch_holds_unjudged_reads_not_applicable(
    waiting: _Work,
) -> None:
    run_git(waiting.vault, "merge", "-q", "--no-ff", "-m", "by hand", waiting.branch)

    record = waiting.judged()

    assert record.verdict.outcome is Outcome.NOT_APPLICABLE
    assert record.verdict.commit == _sha(waiting.vault, waiting.branch)


# --- a pass that must stop -----------------------------------------------------------------------


def test_a_damaged_record_of_the_candidate_under_another_switch_stops_it_too(
    waiting: _Work,
) -> None:
    """It may hold a failure, so it is not passed by for a verdict that can be read."""
    path = verdict_record_path(TOPIC, waiting.recorded().id)
    _turn(waiting.vault, "on")
    (waiting.vault / path).write_text("{ no record", encoding="utf-8")
    run_git(waiting.vault, "commit", "-q", "-m", "damaged", "--", path)
    before, asked = _refs(waiting.vault), []

    with pytest.raises(KnoticaError) as stopped:
        _runner(waiting.vault, _while(lambda: asked.append(1), evaluating(NOT_WORSE))).poll_once()

    assert stopped.value.code is ErrorCode.RECORD_UNREADABLE
    assert path in stopped.value.message
    assert (_refs(waiting.vault), asked) == (before, [])


def test_a_candidate_ended_while_the_floors_judged_it_gets_no_record(
    waiting: _Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, asked = judge.FLOOR_CHECKS[Floor.STRUCTURE], []

    def _another_pass_ends_it(change: Any) -> Any:
        run_git(waiting.vault, "branch", "-m", waiting.branch, "ended/elsewhere")
        return real(change)

    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, _another_pass_ends_it)

    result = _runner(
        waiting.vault, _while(lambda: asked.append(1), evaluating(NOT_WORSE))
    ).poll_once()

    assert (result.acted, result.decision, asked) == (False, LoopDecision.none, [])
    assert _records(waiting.vault) == ()
