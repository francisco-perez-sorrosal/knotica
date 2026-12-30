"""A refusal that was recorded and whose candidate never left its name is finished, not replaced.

The ending is recorded before the candidate leaves its name, so a write that fails or a process
that dies in between leaves a refusal on record and the candidate waiting. The next pass ends it
with the same reason, reading, baseline and words, and asks for no evaluation: the reading was paid
for. A floor's refusal alone gives way, once the verdict it was made on no longer stands.

A refusal that was finished keeps its candidate under the name it gives. Published again unchanged,
such a candidate gets an ending of its own.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, clear_by_hand, set_by_hand
from support.bound import LoopDecision, LoopRunner, gapfill
from support.source_candidate import INGESTED_PAGE, stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import PublishesOne, _records, _sha, _turn
from test_content_gate_second_judgement import (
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
    _failing,
    _gate_outcome,
    _heads,
    _runner,
    _state,
    _while,
    _withdraw,
)
from test_work_gate import _publish

from knotica.core import source_quarantine
from knotica.core.branch_namespaces import classify_candidate, failed_branch, refused_branch
from knotica.core.floors.recorded import VerdictRecord
from knotica.core.floors.verdict import Floor
from knotica.core.gate_inputs import capture_floor_inputs
from knotica.core.loop import LoopCycleResult
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

__all__ = ["floors"]

KINDS = pytest.mark.parametrize("publishes", [_work_alone, _a_source], ids=["work", "source"])
_WIKI_PAGE = f"{TOPIC}/the-wikis-own.md"
_SENTENCE = (
    "structure failed against the wiki as it stands now; the evaluation had read 0.95 against 0.5"
)
_SAYS_SO = "an earlier pass recorded this refusal and was stopped before it finished"


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


# --- how a pass is stopped ------------------------------------------------------------------------


def _kept_name(branch: str, sha: str, *, failed: bool = False) -> str:
    """Where a refusal of the candidate ``branch`` keeps it."""
    topic, leaf = branch.removeprefix("loop/c/").split("/")
    if classify_candidate(branch) == "source":
        return f"loop/x/{topic}/{leaf}"
    item = leaf.removeprefix("work-").rpartition(".")[0]
    return (failed_branch if failed else refused_branch)(topic, item, sha)


@contextmanager
def _a_stale_lock(vault: Path, name: str) -> Iterator[None]:
    """What a git process that died leaves behind: git then refuses to write the branch ``name``."""
    lock = vault / ".git" / "refs" / "heads" / f"{name}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.touch()
    yield
    lock.unlink()


Stopped = Callable[[pytest.MonkeyPatch, Path, LoopRunner, str], None]


def _by_a_stale_lock(
    _monkeypatch: pytest.MonkeyPatch, vault: Path, runner: LoopRunner, kept: str
) -> None:
    with _a_stale_lock(vault, kept), pytest.raises(GitError):
        runner.poll_once()


def _dies(*_args: object, **_options: object) -> None:
    raise KeyboardInterrupt


def _by_an_interrupt(
    monkeypatch: pytest.MonkeyPatch, _vault: Path, runner: LoopRunner, _kept: str
) -> None:
    with monkeypatch.context() as during_the_pass:
        during_the_pass.setattr(runner._vcs, "publish_branch", _dies)
        with pytest.raises(KeyboardInterrupt):
            runner.poll_once()


STOPPED = pytest.mark.parametrize(
    "stopped", [_by_a_stale_lock, _by_an_interrupt], ids=["a stale lock", "an interrupt"]
)


# --- what the scenarios share ---------------------------------------------------------------------


def _waiting(vault: Path, publishes: PublishesOne, baseline: float | None = BASELINE) -> str:
    """A candidate that waits on a topic whose floors' switch is on."""
    branch = publishes(vault)
    if baseline is not None:
        set_by_hand(vault, baseline)
    _turn(vault, "on")
    return branch


def _the_wiki_breaks_it(vault: Path, floors: _Floors) -> None:
    _commit(vault, _WIKI_PAGE, "# the wiki's own\n")
    floors.failing.add(Floor.STRUCTURE)


def _the_wiki_mends_it(vault: Path, floors: _Floors) -> None:
    _commit(vault, _WIKI_PAGE, "# the wiki's own, mended\n")
    floors.failing.clear()


def _refused_late_and_left(vault: Path, floors: _Floors, publishes: PublishesOne) -> str:
    """A candidate evaluated, then refused by a floor on record alone; its name still holds it."""
    branch = _waiting(vault, publishes)
    evaluate = _while(lambda: _the_wiki_breaks_it(vault, floors), evaluating(NOT_WORSE))
    with _a_stale_lock(vault, _kept_name(branch, _sha(vault, branch))), pytest.raises(GitError):
        _runner(vault, evaluate).poll_once()
    assert _ending(_records(vault)[0]) == ("refused", "floors_failed", NOT_WORSE, BASELINE)
    return branch


def _next_pass(vault: Path, asked: list[str | None], scalar: float = NOT_WORSE) -> LoopCycleResult:
    return _runner(vault, _counted(evaluating(scalar), asked)).poll_once()


def _ending(record: VerdictRecord) -> tuple[object, ...]:
    fate = record.fate.model_dump()
    return tuple(
        fate.get(name) for name in ("state", "refusal_reason", "scalar", "baseline_scalar")
    )


def _stamp(vault: Path) -> dict[str, object]:
    (suggestion,) = _records_of_suggestions(vault)
    return _gate_outcome(vault, suggestion.suggestion_id)


# --- a floor's refusal after the evaluation -------------------------------------------------------


@KINDS
@STOPPED
def test_a_late_refusal_that_was_not_finished_is_finished_with_its_reading_and_its_words(
    template_vault: Path,
    floors: _Floors,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
    stopped: Stopped,
) -> None:
    branch = _waiting(template_vault, publishes)
    sha = _sha(template_vault, branch)
    kept = _kept_name(branch, sha)
    breaks = _while(lambda: _the_wiki_breaks_it(template_vault, floors), evaluating(NOT_WORSE))
    stopped(monkeypatch, template_vault, _runner(template_vault, breaks), kept)
    recorded = _records(template_vault)
    assert _ending(recorded[0]) == ("refused", "floors_failed", NOT_WORSE, BASELINE)
    assert _heads(template_vault, "loop/c/") == {branch: sha}
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert asked == []
    assert _records(template_vault) == recorded, "the ending on record stands as it was"
    assert (result.decision, result.refusal_reason) == (LoopDecision.fail, "floors_failed")
    assert (result.scalar, result.evaluation_asked) == (NOT_WORSE, False)
    assert _SENTENCE in result.message and _SAYS_SO in result.message
    assert _heads(template_vault, "loop/c/") == {}
    assert _sha(template_vault, kept) == sha
    assert _state(template_vault).last_error == f"floors_failed: {_SENTENCE}"
    assert _state(template_vault).candidate_branch is None
    if publishes is _a_source:
        decided_from = capture_floor_inputs(VaultVcs(template_vault), TOPIC, kept)
        assert decided_from is not None
        assert _stamp(template_vault) == {
            "verdict": "refused",
            "refusal_reason": "floors_failed",
            "scalar": NOT_WORSE,
            "baseline_scalar": BASELINE,
            "ref": kept,
            "reason": _SENTENCE,
            "regressed_questions": [],
            "inputs": decided_from.to_dict(),
        }
    _assert_clean(template_vault)


@KINDS
def test_a_refusal_that_cannot_be_finished_yet_keeps_its_reading_from_pass_to_pass(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    branch = _refused_late_and_left(template_vault, floors, publishes)
    recorded = _records(template_vault)
    asked: list[str | None] = []

    with _a_stale_lock(template_vault, _kept_name(branch, _sha(template_vault, branch))):
        for _ in range(2):
            with pytest.raises(GitError):
                _next_pass(template_vault, asked)

    assert (_records(template_vault), asked) == (recorded, [])


def test_a_source_put_back_because_its_stamp_was_not_made_is_finished_with_its_reading(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch = _waiting(template_vault, _a_source)
    breaks = _while(lambda: _the_wiki_breaks_it(template_vault, floors), evaluating(NOT_WORSE))
    with monkeypatch.context() as during_the_pass:
        during_the_pass.setattr(source_quarantine, "_stamp_refused", _dies)
        with pytest.raises(KeyboardInterrupt):
            _runner(template_vault, breaks).poll_once()
    assert set(_heads(template_vault, "loop/")) == {branch}
    asked: list[str | None] = []

    _next_pass(template_vault, asked)

    assert asked == []
    assert (_stamp(template_vault)["scalar"], _stamp(template_vault)["reason"]) == (
        NOT_WORSE,
        _SENTENCE,
    )


def test_an_older_version_at_the_kept_name_is_not_taken_for_the_candidate(
    template_vault: Path, floors: _Floors
) -> None:
    """The kept name of a source holds whichever version was refused last."""
    branch = _waiting(template_vault, _a_source)
    sha = _sha(template_vault, branch)
    older = _commit_beside_the_wiki(template_vault)
    kept = _kept_name(branch, sha)
    run_git(template_vault, "branch", kept, older)
    breaks = _while(lambda: _the_wiki_breaks_it(template_vault, floors), evaluating(NOT_WORSE))
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _runner(template_vault, breaks).poll_once()
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.scalar) == ([], NOT_WORSE)
    assert _heads(template_vault, "loop/x/") == {kept: sha, f"{kept}.{older[:12]}": older}


def _commit_beside_the_wiki(vault: Path) -> str:
    return run_git(vault, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "older").strip()


# --- what moved between the two passes ------------------------------------------------------------


def _the_switch_goes_off(vault: Path, _floors: _Floors) -> None:
    _turn(vault, "off")


NO_LONGER_STANDS = pytest.mark.parametrize(
    "moves", [_the_switch_goes_off, _the_wiki_mends_it], ids=["switch off", "wiki mended"]
)
Moves = Callable[[Path, _Floors], None]


@KINDS
@NO_LONGER_STANDS
def test_a_floors_refusal_that_no_longer_stands_is_not_finished_and_its_reading_is_named(
    template_vault: Path, floors: _Floors, publishes: PublishesOne, moves: Moves
) -> None:
    sha = _sha(template_vault, _refused_late_and_left(template_vault, floors, publishes))
    left = _records(template_vault)[0]
    moves(template_vault, floors)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked, scalar=0.75)

    assert asked == [sha]
    assert (result.decision, result.scalar) == (LoopDecision.pass_, 0.75)
    assert "an earlier pass had read 0.95 against 0.5" in result.message
    assert sha in run_git(template_vault, "rev-list", "HEAD").split()
    assert _records(template_vault)[0].fate.state == "merged"
    assert left in _records(template_vault), "the reading paid for stays on its record"


@NO_LONGER_STANDS
def test_with_no_baseline_a_refusal_that_no_longer_stands_waits_and_blocks_none_behind_it(
    template_vault: Path, floors: _Floors, moves: Moves
) -> None:
    branch = _refused_late_and_left(template_vault, floors, _work_alone)
    left = _records(template_vault)[0]
    behind = _publish(template_vault, "b-item")[0]
    clear_by_hand(template_vault)
    moves(template_vault, floors)

    taken = [_next_pass(template_vault, []) for _ in range(3)]

    assert [one.branch for one in taken] == [branch, behind, None]
    assert "an earlier pass had read 0.95 against 0.5" in taken[0].message
    assert set(_heads(template_vault, "loop/c/")) == {branch, behind}
    assert left in _records(template_vault)


@KINDS
def test_a_refusal_that_a_newer_wiki_still_bears_out_takes_its_reading_to_the_newer_verdict(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    _refused_late_and_left(template_vault, floors, publishes)
    _commit(template_vault, f"{TOPIC}/one-more.md", "# one more\n")
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert asked == []
    newest, *_ = _records(template_vault)
    assert len(_records(template_vault)) == 3
    assert _ending(newest) == ("refused", "floors_failed", NOT_WORSE, BASELINE)
    assert (result.floors_verdict, result.scalar) == (newest, NOT_WORSE)
    assert _SENTENCE in result.message


def test_a_switch_turned_on_during_the_evaluation_is_still_named_after_the_wiki_moved_again(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)
    turns = _while(lambda: _turn(template_vault, "on"), evaluating(NOT_WORSE))
    kept = _kept_name(branch, _sha(template_vault, branch))
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _runner(template_vault, turns).poll_once()
    _commit(template_vault, f"{TOPIC}/one-more.md", "# one more\n")

    result = _next_pass(template_vault, [])

    assert (
        "structure failed against the wiki as it stands now, and the floors' switch was turned on "
        "while it was evaluated; the evaluation had read 0.95 against 0.5"
    ) in result.message


@KINDS
def test_a_candidate_that_came_to_conflict_meanwhile_is_refused_for_it_with_the_reading(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    branch = _refused_late_and_left(template_vault, floors, publishes)
    page = _the_wiki_takes_its_page(template_vault, branch)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason) == ([], "merge_conflicted")
    assert page in result.message
    assert "an earlier pass had read 0.95 against 0.5" in result.message
    assert _ending(_records(template_vault)[0]) == (
        "refused",
        "merge_conflicted",
        NOT_WORSE,
        BASELINE,
    )


def _the_wiki_takes_its_page(vault: Path, branch: str) -> str:
    """The wiki writes a page of the candidate in its own words, so the two conflict."""
    is_a_source = classify_candidate(branch) == "source"
    page = INGESTED_PAGE if is_a_source else f"{TOPIC}/an-item-0.md"
    _commit(vault, page, "# the wiki's own words\n")
    return page


@pytest.mark.parametrize("reason", ["floors_failed", "worse"])
def test_a_candidate_a_person_merged_meanwhile_is_not_refused(
    template_vault: Path, floors: _Floors, reason: str
) -> None:
    if reason == "worse":
        branch = _waiting(template_vault, _work_alone)
        _read_and_left(template_vault, branch, WORSE)
    else:
        branch = _refused_late_and_left(template_vault, floors, _work_alone)
    run_git(template_vault, "merge", "-q", "--no-ff", "-m", "by hand", branch)

    assert _next_pass(template_vault, []).decision is LoopDecision.pass_
    assert _heads(template_vault, "work/refused/") == {}


def _read_and_left(vault: Path, branch: str, scalar: float) -> None:
    """The candidate is evaluated and refused, on record alone."""
    with _a_stale_lock(vault, _kept_name(branch, _sha(vault, branch))), pytest.raises(GitError):
        _next_pass(vault, [], scalar)


def test_the_refusal_recorded_last_is_finished_and_not_an_older_one_that_fell_away(
    template_vault: Path, floors: _Floors
) -> None:
    """With the switch off again, the verdict that stands is the older of the two."""
    branch = _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)
    turns = _while(lambda: _turn(template_vault, "on"), evaluating(NOT_WORSE))
    kept = _kept_name(branch, _sha(template_vault, branch))
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _runner(template_vault, turns).poll_once()
    _turn(template_vault, "off")
    _read_and_left(template_vault, branch, WORSE)
    assert [_ending(one)[1] for one in _records(template_vault)] == ["floors_failed", "worse"]
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "worse", WORSE)


# --- the other late endings -----------------------------------------------------------------------


@KINDS
@STOPPED
def test_a_worse_reading_that_was_not_finished_is_not_paid_for_twice(
    template_vault: Path,
    floors: _Floors,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
    stopped: Stopped,
) -> None:
    branch = _waiting(template_vault, publishes)
    sha = _sha(template_vault, branch)
    kept = _kept_name(branch, sha)
    stopped(monkeypatch, template_vault, _runner(template_vault, evaluating(WORSE)), kept)
    set_by_hand(template_vault, 0.05)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "worse", WORSE)
    (record,) = _records(template_vault)
    assert _ending(record) == ("refused", "worse", WORSE, BASELINE)
    assert _heads(template_vault, "loop/c/") == {}
    state = _state(template_vault)
    assert state.baseline_scalar == 0.05, "the baseline a person set since is left alone"
    assert "scalar 0.1000 is worse than the baseline" in str(state.last_error)
    assert state.last_generation is None, "no generation is made up for a reading of another pass"
    if publishes is _a_source:
        stamp = _stamp(template_vault)
        assert (stamp["scalar"], stamp["baseline_scalar"]) == (WORSE, BASELINE)
        assert "question" not in str(stamp["reason"]), "none was counted by this pass"


@KINDS
def test_an_evaluation_that_failed_is_not_asked_for_again_by_the_pass_that_finishes_it(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    branch = _waiting(template_vault, publishes)
    sha = _sha(template_vault, branch)
    kept = _kept_name(branch, sha, failed=True)
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _runner(template_vault, _failing).poll_once()
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "evaluation_failed", None)
    assert "why is not on record" in result.message and _SAYS_SO in result.message
    assert _sha(template_vault, kept) == sha


def _conflicting_late_and_left(vault: Path, publishes: PublishesOne) -> tuple[str, str]:
    """The candidate and the page; the wiki took the page while the candidate was evaluated."""
    branch = _waiting(vault, publishes)
    pages: list[str] = []
    takes = _while(
        lambda: pages.append(_the_wiki_takes_its_page(vault, branch)), evaluating(NOT_WORSE)
    )
    with _a_stale_lock(vault, _kept_name(branch, _sha(vault, branch))), pytest.raises(GitError):
        _runner(vault, takes).poll_once()
    assert _ending(_records(vault)[0]) == ("refused", "merge_conflicted", NOT_WORSE, BASELINE)
    return branch, pages[0]


@KINDS
@pytest.mark.parametrize("baseline", [BASELINE, None], ids=["baseline", "no baseline"])
def test_a_late_conflict_that_was_not_finished_is_finished_with_its_reading(
    template_vault: Path, floors: _Floors, publishes: PublishesOne, baseline: float | None
) -> None:
    _, page = _conflicting_late_and_left(template_vault, publishes)
    recorded = _records(template_vault)
    if baseline is None:
        clear_by_hand(template_vault)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, _records(template_vault)) == ([], recorded)
    assert (result.refusal_reason, result.scalar) == ("merge_conflicted", NOT_WORSE)
    assert page in result.message and _SAYS_SO in result.message
    assert _heads(template_vault, "loop/c/") == {}


@KINDS
def test_a_late_conflict_the_wiki_took_back_is_finished_and_judged_afresh_when_published_again(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    branch, page = _conflicting_late_and_left(template_vault, publishes)
    sha = _sha(template_vault, branch)
    its_words = run_git(template_vault, "log", "-1", "--format=%H", "--", page).strip()
    run_git(template_vault, "revert", "--no-edit", its_words)
    asked: list[str | None] = []

    finished = _next_pass(template_vault, asked)

    assert (asked, finished.refusal_reason, finished.scalar) == ([], "merge_conflicted", NOT_WORSE)
    run_git(template_vault, "branch", branch, sha)
    assert _next_pass(template_vault, asked).decision is LoopDecision.pass_
    assert asked == [sha]


@pytest.mark.parametrize("approved_again", [False, True], ids=["withdrawn", "approved again"])
@pytest.mark.parametrize("baseline", [BASELINE, None], ids=["baseline", "no baseline"])
def test_a_late_withdrawal_that_was_not_finished_is_finished_with_its_reading(
    template_vault: Path, floors: _Floors, approved_again: bool, baseline: float | None
) -> None:
    branch = _waiting(template_vault, _a_source)
    kept = _kept_name(branch, _sha(template_vault, branch))
    (suggestion,) = _records_of_suggestions(template_vault)

    def _withdrawn_as_the_wiki_moves() -> None:
        _commit(template_vault, _WIKI_PAGE, "# the wiki's own\n")
        _withdraw(template_vault, suggestion.suggestion_id)

    withdraws = _while(_withdrawn_as_the_wiki_moves, evaluating(NOT_WORSE))
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _runner(template_vault, withdraws).poll_once()
    if approved_again:
        store = LocalFSStore(template_vault)
        gapfill.apply_decision(
            store, template_vault, TOPIC, suggestion.suggestion_id, decision="approve"
        )
    if baseline is None:
        clear_by_hand(template_vault)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason) == ([], "suggestion_not_approved")
    assert _ending(_records(template_vault)[0])[1:] == (
        "suggestion_not_approved",
        NOT_WORSE,
        BASELINE,
    )
    assert _stamp(template_vault)["scalar"] == NOT_WORSE
    assert _heads(template_vault, "loop/c/") == {}


def test_a_failed_evaluation_writes_over_no_reading_another_pass_left(
    template_vault: Path, floors: _Floors
) -> None:
    """Another pass reads the candidate while this one evaluates it, and is stopped."""
    branch = _waiting(template_vault, _work_alone)
    kept = _kept_name(branch, _sha(template_vault, branch))

    def _another_pass_is_stopped() -> None:
        with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
            _runner(template_vault, evaluating(WORSE)).poll_once()

    result = _runner(template_vault, _while(_another_pass_is_stopped, _failing)).poll_once()

    assert (result.refusal_reason, result.evaluation_asked) == ("worse", True)
    (record,) = _records(template_vault)
    assert _ending(record) == ("refused", "worse", WORSE, BASELINE)


# --- before the evaluation ------------------------------------------------------------------------


@KINDS
@STOPPED
def test_an_early_refusal_that_was_not_finished_is_finished_with_no_reading(
    template_vault: Path,
    floors: _Floors,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
    stopped: Stopped,
) -> None:
    branch = _waiting(template_vault, publishes)
    floors.failing.add(Floor.STRUCTURE)
    kept = _kept_name(branch, _sha(template_vault, branch))
    stopped(monkeypatch, template_vault, _runner(template_vault), kept)
    recorded = _records(template_vault)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.scalar, result.evaluation_asked) == ([], None, False)
    assert _records(template_vault) == recorded
    assert _ending(recorded[0]) == ("refused", "floors_failed", None, None)
    assert "had read" not in result.message and _SAYS_SO in result.message
    if publishes is _a_source:
        assert _stamp(template_vault)["reason"] == "structure failed; no evaluation was asked"


@NO_LONGER_STANDS
def test_an_early_refusal_that_no_longer_stands_is_evaluated_as_any_other(
    template_vault: Path, floors: _Floors, moves: Moves
) -> None:
    branch = _waiting(template_vault, _work_alone)
    floors.failing.add(Floor.STRUCTURE)
    kept = _kept_name(branch, _sha(template_vault, branch))
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _next_pass(template_vault, [])
    moves(template_vault, floors)

    result = _next_pass(template_vault, [])

    assert result.decision is LoopDecision.pass_
    assert "an earlier pass" not in result.message, "it had read nothing"


# --- a refusal that was finished ------------------------------------------------------------------


@KINDS
def test_a_finished_refusal_published_again_gets_an_ending_of_its_own_with_no_reading(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    branch = _waiting(template_vault, publishes)
    sha = _sha(template_vault, branch)
    breaks = _while(lambda: _the_wiki_breaks_it(template_vault, floors), evaluating(NOT_WORSE))
    _runner(template_vault, breaks).poll_once()
    assert _ending(_records(template_vault)[0]) == ("refused", "floors_failed", NOT_WORSE, BASELINE)
    run_git(template_vault, "branch", branch, sha)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.refusal_reason, result.scalar) == ([], "floors_failed", None)
    assert _ending(_records(template_vault)[0]) == ("refused", "floors_failed", None, None)
    assert "an earlier pass" not in result.message


@KINDS
def test_a_worse_candidate_published_again_is_evaluated_again(
    template_vault: Path, floors: _Floors, publishes: PublishesOne
) -> None:
    """A source that read worse is kept with one commit more, which holds what was refused."""
    branch = _waiting(template_vault, publishes)
    sha = _sha(template_vault, branch)
    _runner(template_vault, evaluating(WORSE)).poll_once()
    run_git(template_vault, "branch", branch, sha)
    asked: list[str | None] = []

    result = _next_pass(template_vault, asked)

    assert (asked, result.decision) == ([sha], LoopDecision.pass_)
    assert "an earlier pass" not in result.message


def test_a_version_of_a_source_that_was_set_aside_was_finished_too(
    template_vault: Path, floors: _Floors
) -> None:
    """A later version took the kept name, and this one is under it with a suffix."""
    branch = _waiting(template_vault, _a_source)
    sha = _sha(template_vault, branch)
    _runner(template_vault, evaluating(WORSE)).poll_once()
    kept = _kept_name(branch, sha)
    aside = f"{kept}.{_sha(template_vault, kept)[:12]}"
    run_git(template_vault, "branch", "-m", kept, aside)
    run_git(template_vault, "branch", kept, _commit_beside_the_wiki(template_vault))
    run_git(template_vault, "branch", branch, sha)
    asked: list[str | None] = []

    _next_pass(template_vault, asked)

    assert asked == [sha]
