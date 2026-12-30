"""No candidate stays at the head of the queue for good, whatever a pass left behind.

A pass takes the first waiting candidate by name, so one that no pass can end stops every one behind
it. What cannot be put on record as it reads is recorded with its words hidden. With no baseline a
candidate whose pass was killed, or that is published again after a refusal, is taken up again, and
one that then waits says so on its record and is taken up once.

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
from test_content_gate import _write_a_page_of_the_wiki
from test_content_gate_floors import PublishesOne, _records, _sha, _some_work
from test_content_gate_second_judgement import _a_source, _wiki_has_that_page, _work_alone
from test_source_endings import BASELINE, NOT_WORSE, WORSE, _commit, _counted, _heads, _runner
from test_source_endings import _conflicts, _while
from test_source_submission_endings import (
    Evaluate,
    _refused_to_answer,
    _written_source,
    evaluate_with,
    vault,
)
from test_work_gate import _publish

from knotica.core import source_ingest, trial_merge
from knotica.core.content_gate import standing_verdict
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors import judge
from knotica.core.floors.recorded import VerdictRecord, verdict_record_path
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.lock import span_is_active
from knotica.core.loop import LoopCycleResult
from knotica.core.work_gate import WorkCandidate

__all__ = ["evaluate_with", "vault"]

NO_BASELINE = "no baseline frozen; call set_baseline first"
KEY_OPENS = "-----BEGIN PRIVATE KEY-----"
KEY_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
KEY_ENDS = "-----END PRIVATE KEY-----"


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _a_pass(
    vault: Path, asked: list[str | None] | None = None, scalar: float = NOT_WORSE
) -> LoopCycleResult:
    evaluate = _counted(evaluating(scalar), asked if asked is not None else [])
    return _runner(vault, evaluate).poll_once()


def _state_of(record: VerdictRecord) -> tuple[str, str | None]:
    fate = record.fate.model_dump()
    return fate["state"], fate.get("refusal_reason")


# --- a secret that spans two findings -------------------------------------------------------------


def _with_a_key_in_its_claims(vault: Path, item: str = "a-item") -> str:
    """Work whose page breaks a private key over three claims that no source stands behind."""
    claims = "".join(f"- {line}\n" for line in (KEY_OPENS, KEY_BODY, KEY_ENDS))
    branch = _publish(vault, item)[0]
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", branch)
    _commit(vault, f"{TOPIC}/{item}-0.md", f"# {item}\n\n## Key claims\n\n{claims}")
    run_git(vault, "checkout", "-q", default)
    return branch


def _everything_kept(vault: Path) -> str:
    return "".join(
        path.read_text(encoding="utf-8")
        for path in (vault / TOPIC / ".knotica" / "verdicts").glob("*.json")
    )


@pytest.mark.parametrize("baseline", [BASELINE, None], ids=["baseline", "no baseline"])
def test_a_verdict_whose_findings_together_hold_a_key_is_kept_with_its_words_hidden(
    template_vault: Path, baseline: float | None
) -> None:
    _with_a_key_in_its_claims(template_vault)
    if baseline is not None:
        set_by_hand(template_vault, baseline)

    result = _a_pass(template_vault)

    (record,) = _records(template_vault)
    failed = record.verdict.of(Floor.TRACEABILITY).findings
    assert [finding.outcome for finding in failed] == [Outcome.FAILED] * 3
    assert {finding.page for finding in failed} == {f"{TOPIC}/a-item-0.md"}
    assert all("secret" in finding.reason for finding in failed)
    kept = _everything_kept(template_vault)
    assert not any(part in kept for part in (KEY_OPENS, KEY_BODY, KEY_ENDS))
    ended = LoopDecision.none if baseline is None else LoopDecision.pass_
    assert (result.decision, result.floors_verdict) == (ended, record)


def test_a_candidate_with_a_key_in_its_findings_blocks_none_behind_it(template_vault: Path) -> None:
    _with_a_key_in_its_claims(template_vault)
    _publish(template_vault, "b-item")
    set_by_hand(template_vault, BASELINE)

    endings = [_a_pass(template_vault).decision for _ in range(2)]

    assert endings == [LoopDecision.pass_, LoopDecision.pass_]
    assert _heads(template_vault, "loop/c/") == {}


def test_a_doubt_that_opens_a_key_the_next_one_ends_is_hidden_in_the_verdicts_reason_too(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reason of a verdict that asks for a look quotes its first finding."""
    _some_work(template_vault)
    for floor in Floor:
        monkeypatch.setitem(judge.FLOOR_CHECKS, floor, lambda _: FloorResult(1))
    doubts = tuple(
        Finding(Outcome.DOUBTFUL, None, "a claim", f"It holds {words}")
        for words in (KEY_OPENS, KEY_ENDS)
    )
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.TRACEABILITY, lambda _: FloorResult(2, doubts))

    result = _a_pass(template_vault)

    (record,) = _records(template_vault)
    assert (record.verdict.outcome, record.fate.state) == (Outcome.DOUBTFUL, "merged")
    assert KEY_OPENS not in _everything_kept(template_vault)
    assert result.decision is LoopDecision.pass_


def test_a_verdict_refused_for_another_cause_still_stops_the_pass(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hiding words mends a secret alone: another verdict under the same id stays refused."""
    branch = _some_work(template_vault)
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, lambda _: FloorResult(1))
    candidate = WorkCandidate(_runner(template_vault), branch, _sha(template_vault, branch))
    candidate.runner._ensure_union_log_merge()  # a pass does, and it moves the wiki's state
    left = standing_verdict(candidate.runner, candidate)
    path = template_vault / verdict_record_path(TOPIC, left.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(left.model_dump_json(), encoding="utf-8")
    failed = Finding(Outcome.FAILED, None, "a claim", "It is not sound.")
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.STRUCTURE, lambda _: FloorResult(1, (failed,)))
    asked: list[str | None] = []

    with pytest.raises(KnoticaError) as stopped:
        _a_pass(template_vault, asked)

    assert stopped.value.code is ErrorCode.INVALID_ARGUMENT
    assert "with other outcomes" in stopped.value.message
    assert (asked, _records(template_vault)) == ([], ())


# --- a pass that was killed, with no baseline -----------------------------------------------------


def _dies(*_args: object, **_options: object) -> None:
    raise KeyboardInterrupt


def _in_the_trial_under_the_lock(
    vault: Path, monkeypatch: pytest.MonkeyPatch, _runner: Any
) -> None:
    """The verdict is on record by then, and it says that its candidate waits."""
    real = trial_merge.trial_merge

    def _trial(*args: Any, **options: Any) -> object:
        return _dies() if span_is_active(vault) else real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _trial)


def _once_the_ending_is_recorded(
    _vault: Path, monkeypatch: pytest.MonkeyPatch, runner: Any
) -> None:
    monkeypatch.setattr(runner._vcs, "publish_branch", _dies)


@pytest.mark.parametrize(
    ("publishes", "spoil"),
    [(_work_alone, _wiki_has_that_page), (_a_source, _conflicts)],
    ids=["work", "source"],
)
@pytest.mark.parametrize(
    ("killed", "recorded_as"),
    [
        pytest.param(_in_the_trial_under_the_lock, ("waiting", None), id="before its ending"),
        pytest.param(
            _once_the_ending_is_recorded, ("refused", "merge_conflicted"), id="after its ending"
        ),
    ],
)
def test_the_next_pass_ends_what_a_killed_one_left_with_no_baseline(
    template_vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    publishes: PublishesOne,
    spoil: Callable[[Path, str], None],
    killed: Callable[[Path, pytest.MonkeyPatch, Any], None],
    recorded_as: tuple[str, str | None],
) -> None:
    branch = publishes(template_vault)
    spoil(template_vault, branch)
    sha = _sha(template_vault, branch)
    runner = _runner(template_vault)
    with monkeypatch.context() as during_the_pass:
        killed(template_vault, during_the_pass, runner)
        with pytest.raises(KeyboardInterrupt):
            runner.poll_once()
    assert [_state_of(record) for record in _records(template_vault)] == [recorded_as]
    asked: list[str | None] = []

    result = _a_pass(template_vault, asked)

    assert (result.branch, result.refusal_reason, asked) == (branch, "merge_conflicted", [])
    assert _heads(template_vault, "loop/c/") == {}
    (record,) = _records(template_vault)
    assert _sha(template_vault, str(record.fate.model_dump()["kept_at"])) == sha


def _trials(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Notes every trial merge made from now on: each clones the vault."""
    real, made = trial_merge.trial_merge, []

    def _noted(*args: Any, **options: Any) -> object:
        made.append(args)
        return real(*args, **options)

    monkeypatch.setattr(trial_merge, "trial_merge", _noted)
    return made


# --- published again after a refusal, with no baseline --------------------------------------------


def _refused_for_a_conflict(vault: Path, item: str = "an-item") -> tuple[str, str]:
    """The name and commit of work that conflicts, refused and then published again unchanged."""
    branch = _publish(vault, item)[0]
    sha = _sha(vault, branch)
    _commit(vault, f"{TOPIC}/{item}-0.md", "# the wiki's own words\n")
    assert _a_pass(vault).refusal_reason == "merge_conflicted"
    run_git(vault, "branch", branch, sha)
    return branch, sha


def test_a_conflicted_candidate_published_again_unchanged_ends_again(template_vault: Path) -> None:
    branch, _sha_of_it = _refused_for_a_conflict(template_vault)

    result = _a_pass(template_vault)

    assert (result.branch, result.refusal_reason) == (branch, "merge_conflicted")
    assert _heads(template_vault, "loop/c/") == {}


def test_a_conflict_that_came_during_an_evaluation_ends_the_candidate_published_again(
    template_vault: Path,
) -> None:
    """Its first verdict says that it waits, and only the later one that it was refused."""
    branch = _some_work(template_vault)
    sha = _sha(template_vault, branch)
    meanwhile = _while(lambda: _wiki_has_that_page(template_vault, branch), evaluating(NOT_WORSE))
    _runner(template_vault, meanwhile).poll_once()
    assert [_state_of(one)[0] for one in _records(template_vault)] == ["refused", "waiting"]
    clear_by_hand(template_vault)
    run_git(template_vault, "branch", branch, sha)

    assert _a_pass(template_vault).refusal_reason == "merge_conflicted"
    assert _heads(template_vault, "loop/c/") == {}


def test_a_candidate_whose_conflict_is_gone_when_published_again_is_judged_and_waits(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    branch, _sha_of_it = _refused_for_a_conflict(template_vault)
    run_git(template_vault, "rm", "-q", f"{TOPIC}/an-item-0.md")
    run_git(template_vault, "commit", "-q", "-m", "the wiki drops its page")

    result = _a_pass(template_vault)
    trials = _trials(monkeypatch)
    idle = _a_pass(template_vault)

    assert (result.branch, result.decision) == (branch, LoopDecision.none)
    assert [_state_of(one)[0] for one in _records(template_vault)] == ["waiting", "refused"]
    assert (idle.branch, idle.message, trials) == (None, NO_BASELINE, [])


def test_a_candidate_that_waits_again_says_so_on_its_record_and_is_taken_up_once(
    template_vault: Path,
) -> None:
    """Its record said refused; left so, every pass would take it up and none behind it."""
    branch = _some_work(template_vault)
    sha = _sha(template_vault, branch)
    assert _a_pass(template_vault, scalar=WORSE).refusal_reason == "worse"
    clear_by_hand(template_vault)
    run_git(template_vault, "branch", branch, sha)
    behind = _publish(template_vault, "b-item")[0]

    taken = [_a_pass(template_vault).branch for _ in range(3)]

    assert taken == [branch, behind, None]
    assert {_state_of(one) for one in _records(template_vault)} == {("waiting", None)}


def test_a_refused_candidate_the_default_branch_then_took_is_passed_by(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _branch, sha = _refused_for_a_conflict(template_vault)
    run_git(template_vault, "merge", "-q", "-s", "ours", "-m", "a person merges it", sha)
    trials = _trials(monkeypatch)

    assert (_a_pass(template_vault).message, trials) == (NO_BASELINE, [])


def test_a_candidate_no_trial_could_be_made_for_is_judged_once(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its record reads as one that cannot be merged does, and says nothing against it."""
    first = _publish(template_vault, "a-item")[0]
    second = _publish(template_vault, "b-item")[0]

    def _fails(*_args: object, **_options: object) -> None:
        raise OSError("no space left")

    with monkeypatch.context() as while_the_disk_is_full:
        while_the_disk_is_full.setattr(trial_merge, "trial_merge", _fails)
        assert [_a_pass(template_vault).branch for _ in range(3)] == [first, second, None]

    assert _a_pass(template_vault).branch is None


def test_a_candidate_judged_before_the_wiki_came_to_conflict_is_not_taken_up_again(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change of the wiki alone judges nothing again, and an idle watcher makes no clone."""
    branch = _work_alone(template_vault)
    _a_pass(template_vault)
    _wiki_has_that_page(template_vault, branch)
    _write_a_page_of_the_wiki(template_vault)
    trials = _trials(monkeypatch)

    assert (_a_pass(template_vault).branch, trials) == (None, [])


# --- the words of a pass that waits ---------------------------------------------------------------


def test_a_waiting_pass_says_its_outcome_in_words(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _work_alone(template_vault)
    for floor in Floor:
        monkeypatch.setitem(judge.FLOOR_CHECKS, floor, lambda _: FloorResult(0))

    assert _a_pass(template_vault).message == (
        "floors judged (not applicable); the candidate waits for a frozen baseline"
    )


def test_a_submission_whose_baseline_was_cleared_meanwhile_says_that_the_source_waits(
    vault: Path, evaluate_with: Callable[[Evaluate], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(NOT_WORSE))
    published = source_ingest.publish_ingest

    def _cleared_once_published(*args: Any, **options: Any) -> str:
        branch = published(*args, **options)
        clear_by_hand(vault)
        return branch

    monkeypatch.setattr(source_ingest, "publish_ingest", _cleared_once_published)

    error = _refused_to_answer(suggestion_id)

    waiting = source_ingest.candidate_branch_name(TOPIC, suggestion_id)
    assert waiting in _heads(vault, "loop/c/")
    assert "waits for a frozen baseline" in error["message"]
    assert "set_baseline" in error["fix"] and "stays published" in error["fix"]
    assert "that pass decided" not in error["fix"]
