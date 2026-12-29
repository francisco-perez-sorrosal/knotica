"""What ``source_ingest_submit`` answers for each way its source can end at the gate.

A refusal is a result that names its reason from a closed list, whether a reading, the merge or a
withdrawn approval decided it. A failed evaluation has no verdict to give, so it is an error, also
when an earlier submission of the same source stored one. The answer is this submission's own pass:
an outcome the suggestion already held is never given in its place.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, LoopRunner, VaultVcs, gapfill
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.source_candidate import approved_suggestion, stub_headless_trainset_grower
from support.vault import run_git

from knotica.core import source_ingest
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import loop_state_path
from knotica.mcp_server import tools_source_ingest
from knotica.store import LocalFSStore

BASELINE = 0.50
NOT_WORSE = 0.95
WORSE = 0.10
PAGE = f"{TOPIC}/a-submitted-page.md"
SOURCE = f"sources/{TOPIC}/a-submitted-source.md"

Evaluate = Callable[..., object]


@pytest.fixture
def vault(vault_config: Path, template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    stub_headless_trainset_grower(monkeypatch)
    set_by_hand(template_vault, BASELINE)
    return template_vault


@pytest.fixture
def evaluate_with(monkeypatch: pytest.MonkeyPatch) -> Callable[[Evaluate], None]:
    """Puts a stand-in in the place of every evaluation a submission asks for."""

    def _put(stand_in: Evaluate) -> None:
        def _evaluate(topic: str, root: Path, ref: str | None, **_options: object) -> object:
            return stand_in(topic, root, ref)

        monkeypatch.setattr(tools_source_ingest, "harness_evaluate", _evaluate)

    return _put


def _failing(_topic: str, _source_root: Path, _ref: str | None) -> object:
    raise RuntimeError("the judge gave no answer")


def _commit(checkout: Path, path: str, body: str) -> None:
    target = checkout / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    run_git(checkout, "add", "-f", "--", path)
    run_git(checkout, "commit", "-q", "-m", f"write {path}")


def _copy_of(vault: Path, suggestion_id: str) -> Path:
    return source_ingest.worktree_path_for(vault, TOPIC, suggestion_id)


def _written_source(vault: Path) -> str:
    """An approved suggestion whose session holds a source and a page, not submitted yet."""
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-sub", gap_id="gap-sub")
    _call("source_ingest_open", suggestion_id)
    _commit(_copy_of(vault, suggestion_id), SOURCE, "the source's full text\n")
    _commit(_copy_of(vault, suggestion_id), PAGE, "# A submitted page\n\nthe source's words\n")
    return suggestion_id


def _call(tool: str, suggestion_id: str, **arguments: str) -> Any:
    request = {"topic": TOPIC, "suggestion_id": suggestion_id, **arguments}
    return call_tool(build_verb_server(), tool, request)


def _submitted(suggestion_id: str) -> dict[str, Any]:
    result = _call("source_ingest_submit", suggestion_id, mode="apply")
    body = payload_of(result)
    assert not getattr(result, "isError", False), body
    return body


def _refused_to_answer(suggestion_id: str) -> dict[str, Any]:
    result = _call("source_ingest_submit", suggestion_id, mode="apply")
    assert getattr(result, "isError", False) is True, payload_of(result)
    return payload_of(result)["error"]


# --- a refusal is a result ------------------------------------------------------------------------


def _conflicts(vault: Path, _suggestion_id: str) -> None:
    _commit(vault, PAGE, "# A submitted page\n\nthe wiki's words\n")


def _changes_a_guarded_record(vault: Path, suggestion_id: str) -> None:
    _commit(_copy_of(vault, suggestion_id), loop_state_path(TOPIC), "{}\n")


@pytest.mark.parametrize(
    ("spoil", "reason", "cause"),
    [
        pytest.param(_conflicts, "merge_conflicted", PAGE, id="conflict"),
        pytest.param(
            _changes_a_guarded_record, "merge_guarded", loop_state_path(TOPIC), id="merge guard"
        ),
    ],
)
def test_a_source_that_cannot_be_merged_answers_a_refusal_with_its_reason_and_reading(
    vault: Path,
    evaluate_with: Callable[[Evaluate], None],
    spoil: Callable[[Path, str], None],
    reason: str,
    cause: str,
) -> None:
    suggestion_id = _written_source(vault)
    spoil(vault, suggestion_id)
    evaluate_with(evaluating(NOT_WORSE))

    answered = _submitted(suggestion_id)

    assert (answered["verdict"], answered["refusal_reason"]) == ("refused", reason)
    assert (answered["scalar"], answered["baseline_scalar"]) == (NOT_WORSE, BASELINE)
    assert cause in answered["diff_summary"]
    assert answered["refused_ref"] == f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"


def test_a_source_that_reads_worse_answers_that_reason(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(WORSE))

    answered = _submitted(suggestion_id)

    assert (answered["verdict"], answered["refusal_reason"]) == ("refused", "worse")


def test_a_source_whose_approval_is_withdrawn_during_the_evaluation_answers_that_reason(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)

    def _withdraw() -> None:
        gapfill.apply_decision(
            LocalFSStore(vault), vault, TOPIC, suggestion_id, decision="withdraw", reason="no"
        )

    evaluate_with(evaluating(NOT_WORSE, during=_withdraw))

    answered = _submitted(suggestion_id)

    assert (answered["verdict"], answered["refusal_reason"]) == (
        "refused",
        "suggestion_not_approved",
    )
    assert answered["suggestion_status"] == "pending"


def test_a_merged_source_answers_no_refusal_reason(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(NOT_WORSE))

    answered = _submitted(suggestion_id)

    assert (answered["verdict"], answered["refusal_reason"]) == ("merged", None)


# --- a failed evaluation is an error --------------------------------------------------------------


def test_a_failed_evaluation_answers_an_error_that_says_to_reopen_the_source(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(_failing)

    error = _refused_to_answer(suggestion_id)

    assert error["code"] == "GIT_ERROR"
    assert "without producing a verdict" in error["message"]
    assert "the judge gave no answer" in error["message"]
    assert "source_ingest_open" in error["fix"]


def test_a_failed_evaluation_is_not_answered_with_an_older_refusal(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(WORSE))
    assert _submitted(suggestion_id)["verdict"] == "refused"
    _call("source_ingest_open", suggestion_id)
    _commit(_copy_of(vault, suggestion_id), PAGE, "# A submitted page\n\nreworked\n")
    evaluate_with(_failing)

    error = _refused_to_answer(suggestion_id)

    assert "without producing a verdict" in error["message"]


def test_a_source_whose_evaluation_failed_is_evaluated_when_submitted_again_unchanged(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    tip = VaultVcs(_copy_of(vault, suggestion_id)).head_sha()
    evaluate_with(_failing)
    _refused_to_answer(suggestion_id)
    _call("source_ingest_open", suggestion_id)
    asked: list[str | None] = []

    def _counted(topic: str, root: Path, ref: str | None) -> object:
        asked.append(ref)
        return evaluating(NOT_WORSE)(topic, root, ref)

    evaluate_with(_counted)

    assert _submitted(suggestion_id)["verdict"] == "merged"
    assert asked == [tip]


@pytest.mark.parametrize(
    ("decision", "scalar"),
    [
        pytest.param(LoopDecision.fail, None, id="no reading"),
        pytest.param(LoopDecision.fail, NOT_WORSE, id="another reading"),
        pytest.param(LoopDecision.pass_, WORSE, id="another verdict"),
    ],
)
def test_a_pass_that_stamped_nothing_is_not_answered_with_what_the_suggestion_held(
    vault: Path,
    evaluate_with: Callable[[Evaluate], None],
    monkeypatch: pytest.MonkeyPatch,
    decision: LoopDecision,
    scalar: float | None,
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(WORSE))
    assert _submitted(suggestion_id)["verdict"] == "refused"
    _call("source_ingest_open", suggestion_id)
    _commit(_copy_of(vault, suggestion_id), PAGE, "# A submitted page\n\nreworked\n")

    class _StampsNothing(LoopRunner):
        def poll_once(self) -> LoopCycleResult:
            branch = source_ingest.candidate_branch_name(TOPIC, suggestion_id)
            return LoopCycleResult(True, branch, "0" * 40, decision, scalar, "the pass's own words")

    monkeypatch.setattr(tools_source_ingest, "LoopRunner", _StampsNothing)

    error = _refused_to_answer(suggestion_id)

    assert "the pass's own words" in error["message"]


@pytest.mark.parametrize("other", [WORSE, NOT_WORSE], ids=["refused", "merged"])
def test_a_submission_whose_source_another_pass_ended_says_so(
    vault: Path, evaluate_with: Callable[[Evaluate], None], other: float
) -> None:
    suggestion_id = _written_source(vault)

    def _another_pass() -> None:
        LoopRunner(
            vault,
            TOPIC,
            evaluate=evaluating(other),
            branch_prefix="loop/c/",
            arena_enabled=False,
            principal=TEST_PRINCIPAL,
        ).poll_once()

    evaluate_with(evaluating(NOT_WORSE, during=_another_pass))

    error = _refused_to_answer(suggestion_id)

    assert error["code"] == "GIT_ERROR"
    assert "another pass" in error["message"]
    assert "without producing a verdict" not in error["message"]
    assert "suggestions_read" in error["fix"]


def test_a_submission_goes_on_when_another_pass_ended_the_source_ahead_of_it(
    vault: Path,
    evaluate_with: Callable[[Evaluate], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(evaluating(NOT_WORSE))
    ahead = f"loop/c/{TOPIC}/source-ahead"
    ended_meanwhile = LoopCycleResult(
        acted=False,
        branch=ahead,
        sha="0" * 40,
        decision=LoopDecision.none,
        scalar=None,
        message="another pass has ended this source",
    )
    runner_used = tools_source_ingest.LoopRunner
    real_pass, answers = runner_used.poll_once, [ended_meanwhile]

    def _poll_once(runner: Any) -> LoopCycleResult:
        return answers.pop() if answers else real_pass(runner)

    monkeypatch.setattr(runner_used, "poll_once", _poll_once)

    assert _submitted(suggestion_id)["verdict"] == "merged"


# --- the reason on the reads ----------------------------------------------------------------------


def test_the_reopening_and_the_suggestions_read_carry_the_reason_and_no_reading(
    vault: Path, evaluate_with: Callable[[Evaluate], None]
) -> None:
    suggestion_id = _written_source(vault)
    evaluate_with(_failing)
    _refused_to_answer(suggestion_id)

    request = {"topic": TOPIC, "status": "approved"}
    (listed,) = payload_of(call_tool(build_verb_server(), "suggestions_read", request))[
        "suggestions"
    ]
    reopened = payload_of(_call("source_ingest_open", suggestion_id))

    for outcome in (listed["gate_outcome"], reopened["prior_gate_outcome"]):
        assert (outcome["verdict"], outcome["refusal_reason"]) == ("refused", "evaluation_failed")
        assert (outcome["scalar"], outcome["baseline_scalar"]) == (None, None)
