"""A run that reached no model must not report itself as billed.

``billed: true`` was a hardcoded literal on both billed loop actions, so a tick
that declined -- unchanged HEAD, bookkeeping-only commits, an ingest in
progress -- reported spending money it had not spent. Two consecutive no-ops in
the reported session both read ``billed: true, acted: false, scalar: null``.

The paired half is the preview: a hold that will decline the call is knowable
*before* the confirm, and quoting it there is the difference between an
operator choosing to wait and an operator paying a round-trip to find out.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from knotica.core import loop_gap_redirect, loop_observe
from knotica.core.floors import judge
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import LoopDecision
from knotica.mcp_server import tools_vault
from knotica.store.local import LocalFSStore
from support.bands import evaluating
from support.baseline_moved import set_by_hand
from support.principal import TEST_PRINCIPAL
from support.vault import run_git
from test_candidate_gate_characterization import _open_candidate
from test_content_gate_floors import _records
from test_loop_observe_characterization import _commit_content_change
from test_source_endings import NOT_WORSE, WORSE, _commit, _failing, _runner
from test_work_gate import _publish

TOPIC = "agentic-systems"


def _declined(message: str) -> LoopCycleResult:
    """What ``observe_default``/``poll_once`` return when they choose not to run."""
    return LoopCycleResult(
        acted=False,
        branch="main",
        sha="abc123",
        decision=LoopDecision.none,
        scalar=None,
        message=message,
        evaluation_asked=False,
    )


def _acted(scalar: float) -> LoopCycleResult:
    return LoopCycleResult(
        acted=True,
        branch="main",
        sha="abc123",
        decision=LoopDecision.pass_,
        scalar=scalar,
        message="observed",
        evaluation_asked=True,
    )


def _payload(result: dict) -> dict:
    return result["data"] if "data" in result else result


# ---------------------------------------------------------------------------
# billed is derived from whether an eval actually ran
# ---------------------------------------------------------------------------


def test_a_declined_run_eval_reports_it_did_not_bill(
    vault_config: Path, template_vault: Path
) -> None:
    del vault_config
    from knotica.mcp_server.tools_vault import _execute_run_eval

    with patch("knotica.core.loop.LoopRunner.observe_default") as observe:
        observe.return_value = _declined("observation held: ingest in progress")
        body = _payload(
            _execute_run_eval(
                LocalFSStore(template_vault),
                template_vault,
                TOPIC,
                worker="w",
                judge="j",
                num_threads=4,
                principal=TEST_PRINCIPAL,
            )
        )

    assert body["acted"] is False
    assert body["billed"] is False, "a call that reached no model spent nothing"


def test_an_executed_run_eval_still_reports_billed(
    vault_config: Path, template_vault: Path
) -> None:
    """The flag must stay honest in the other direction too."""
    del vault_config
    from knotica.mcp_server.tools_vault import _execute_run_eval

    with patch("knotica.core.loop.LoopRunner.observe_default") as observe:
        observe.return_value = _acted(0.66)
        body = _payload(
            _execute_run_eval(
                LocalFSStore(template_vault),
                template_vault,
                TOPIC,
                worker="w",
                judge="j",
                num_threads=4,
                principal=TEST_PRINCIPAL,
            )
        )

    assert body["acted"] is True
    assert body["billed"] is True


def test_a_run_once_where_neither_leg_acted_reports_it_did_not_bill(
    vault_config: Path, template_vault: Path
) -> None:
    """The reported message verbatim: only loop bookkeeping had changed."""
    del vault_config
    from knotica.mcp_server.tools_vault import _execute_run_once

    with (
        patch("knotica.core.loop.LoopRunner.observe_default") as observe,
        patch("knotica.core.loop.LoopRunner.poll_once") as poll,
    ):
        observe.return_value = _declined("only loop bookkeeping changed since last observation")
        poll.return_value = _declined("no pending loop branches")
        body = _payload(
            _execute_run_once(
                LocalFSStore(template_vault), template_vault, TOPIC, principal=TEST_PRINCIPAL
            )
        )

    assert body["billed"] is False


def test_a_run_once_billing_on_the_candidate_leg_alone(
    vault_config: Path, template_vault: Path
) -> None:
    """An observation that declined does not make a gated candidate free."""
    del vault_config
    from knotica.mcp_server.tools_vault import _execute_run_once

    with (
        patch("knotica.core.loop.LoopRunner.observe_default") as observe,
        patch("knotica.core.loop.LoopRunner.poll_once") as poll,
    ):
        observe.return_value = _declined("default branch unchanged since last observation")
        poll.return_value = _acted(0.71)
        body = _payload(
            _execute_run_once(
                LocalFSStore(template_vault), template_vault, TOPIC, principal=TEST_PRINCIPAL
            )
        )

    assert body["billed"] is True


def _run_once(vault: Path) -> dict[str, Any]:
    return _payload(
        tools_vault._execute_run_once(LocalFSStore(vault), vault, TOPIC, principal=TEST_PRINCIPAL)
    )


@pytest.mark.parametrize("asked", [True, False])
@pytest.mark.parametrize("leg", ["observe_default", "poll_once"])
def test_a_leg_bills_by_the_evaluation_it_asked_for_and_not_by_having_acted(
    template_vault: Path, leg: str, asked: bool
) -> None:
    legs = {"observe_default": _declined("held"), "poll_once": _declined("none pending")}
    legs[leg] = replace(_acted(0.5), evaluation_asked=asked)

    with (
        patch("knotica.core.loop.LoopRunner.observe_default", return_value=legs["observe_default"]),
        patch("knotica.core.loop.LoopRunner.poll_once", return_value=legs["poll_once"]),
    ):
        body = _run_once(template_vault)

    assert (body["acted"], body["billed"]) == (True, asked)


def test_a_leg_that_does_not_say_is_billed_when_it_acted(template_vault: Path) -> None:
    silent = replace(_acted(0.5), evaluation_asked=None)

    with (
        patch("knotica.core.loop.LoopRunner.observe_default", return_value=silent),
        patch("knotica.core.loop.LoopRunner.poll_once", return_value=_declined("none pending")),
    ):
        assert _run_once(template_vault)["billed"] is True


# ---------------------------------------------------------------------------
# what a pass answers of a candidate the floors judged
# ---------------------------------------------------------------------------


@pytest.fixture
def gate_only(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A vault whose observation declines, where one floor fails every candidate."""

    def _fails(_change: Any) -> FloorResult:
        return FloorResult(1, (Finding(Outcome.FAILED, None, "a claim", "No source."),))

    for floor in Floor:
        monkeypatch.setitem(judge.FLOOR_CHECKS, floor, lambda _change: FloorResult(1))
    monkeypatch.setitem(judge.FLOOR_CHECKS, Floor.TRACEABILITY, _fails)
    monkeypatch.setattr(
        "knotica.core.loop.LoopRunner.observe_default", lambda _runner: _declined("held")
    )
    return template_vault


def test_a_candidate_judged_with_no_baseline_acts_and_bills_nothing(gate_only: Path) -> None:
    _publish(gate_only, "an-item")

    body = _run_once(gate_only)

    (record,) = _records(gate_only)
    assert (body["billed"], body["acted"], body["decision"]) == (False, True, "none")
    assert (body["scalar"], body["result"]) == (None, {"state": "waiting"})
    assert body["floors_verdict"]["id"] == record.id
    assert [one["floor"] for one in body["floors_verdict"]["failures"]] == ["traceability"]


@pytest.mark.parametrize(
    ("evaluate", "decision", "ending"),
    [
        (
            evaluating(NOT_WORSE),
            "pass",
            {"state": "merged", "scalar": NOT_WORSE, "baseline_scalar": 0.5},
        ),
        (evaluating(WORSE), "fail", {"state": "refused", "refusal_reason": "worse"}),
        (_failing, "fail", {"state": "refused", "refusal_reason": "evaluation_failed"}),
    ],
    ids=["merged", "worse", "not evaluated"],
)
def test_an_evaluated_candidate_answers_its_verdict_beside_its_result(
    gate_only: Path,
    monkeypatch: pytest.MonkeyPatch,
    evaluate: Callable[..., object],
    decision: str,
    ending: dict[str, object],
) -> None:
    _runner(gate_only).set_baseline(0.5)
    _publish(gate_only, "an-item")
    monkeypatch.setattr(tools_vault, "harness_evaluate", evaluate)

    body = _run_once(gate_only)

    (record,) = _records(gate_only)
    assert (body["billed"], body["decision"]) == (True, decision)
    assert body["result"] == record.fate.model_dump(mode="json")
    assert ending.items() <= body["result"].items()
    assert body["floors_verdict"]["outcome"] == "failed"
    assert body["message"].endswith("; floors failed: traceability (the switch is off)")


def test_a_candidate_known_not_to_merge_bills_nothing(gate_only: Path) -> None:
    _runner(gate_only).set_baseline(0.5)
    _publish(gate_only, "an-item")
    _commit(gate_only, f"{TOPIC}/an-item-0.md", "# the wiki's own words\n")

    body = _run_once(gate_only)

    assert (body["billed"], body["acted"], body["decision"]) == (False, True, "fail")
    assert body["result"]["refusal_reason"] == "merge_conflicted"


def test_a_pass_that_judged_no_floors_answers_null_for_both(gate_only: Path) -> None:
    _runner(gate_only).set_baseline(0.5)

    body = _run_once(gate_only)

    assert (body["floors_verdict"], body["result"]) == (None, None)


# ---------------------------------------------------------------------------
# every path of a runner says whether it asked
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("evaluate", [evaluating(NOT_WORSE), evaluating(WORSE), _failing])
def test_a_prompt_candidate_and_an_observation_say_they_asked(
    template_vault: Path, evaluate: Callable[..., object]
) -> None:
    runner = _runner(template_vault, evaluate)
    runner.set_baseline(0.5, harness_version="another")
    _open_candidate(template_vault, "# another query\n")
    assert runner.poll_once().evaluation_asked is True

    _commit_content_change(template_vault, "new content")
    assert runner.observe_default().evaluation_asked is True
    # Nothing is left to evaluate, except after a failure, which is tried again.
    if evaluate is not _failing:
        assert runner.observe_default().evaluation_asked is False
    assert runner.poll_once().evaluation_asked is False


def test_an_observation_that_regressed_says_it_asked(template_vault: Path) -> None:
    runner = _runner(template_vault, evaluating(WORSE))
    set_by_hand(template_vault, 0.5)
    _commit_content_change(template_vault, "worse content")

    observed = runner.observe_default()

    assert (observed.decision, observed.evaluation_asked) == (LoopDecision.fail, True)


@pytest.mark.parametrize("follow_up", ["gap redirect", "arena"])
def test_what_follows_a_regression_says_the_observation_asked(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, follow_up: str
) -> None:
    runner = _runner(template_vault, evaluating(WORSE))
    set_by_hand(template_vault, 0.5)
    _commit_content_change(template_vault, "worse content")
    silent = replace(_acted(WORSE), evaluation_asked=None, message=follow_up)
    if follow_up == "arena":
        runner._arena_enabled, runner._arena_score = True, lambda *_args: 0.0
        monkeypatch.setattr(
            loop_observe, "heal_prompts_after_regression", lambda *_args, **_options: silent
        )
    else:
        monkeypatch.setattr(
            loop_gap_redirect, "maybe_redirect_to_gaps", lambda *_args, **_options: silent
        )

    observed = runner.observe_default()

    assert (observed.message, observed.evaluation_asked) == (follow_up, True)


def test_a_runner_off_the_default_branch_says_it_asked_for_nothing(template_vault: Path) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "a-persons-own")
    runner = _runner(template_vault)

    assert runner.observe_default().evaluation_asked is False
    assert runner.poll_once().evaluation_asked is False


# ---------------------------------------------------------------------------
# the preview quotes the holds before the confirm
# ---------------------------------------------------------------------------


def test_the_run_once_preview_reports_hold_state(vault_config: Path, template_vault: Path) -> None:
    del vault_config
    from knotica.mcp_server.tools_vault import _loop_once_payload

    body = _payload(
        _loop_once_payload(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            confirm="",
            principal=TEST_PRINCIPAL,
        )
    )

    assert "holds" in body, "an operator must learn about a hold before paying for the confirm"
    assert set(body["holds"]) == {"held", "reasons", "cadence_remaining_seconds"}


def test_the_run_eval_preview_reports_hold_state(vault_config: Path, template_vault: Path) -> None:
    del vault_config
    from knotica.mcp_server.tools_vault import _loop_run_eval_payload

    body = _payload(
        _loop_run_eval_payload(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            confirm="",
            num_threads=None,
            principal=TEST_PRINCIPAL,
        )
    )

    assert "holds" in body


def test_a_cadence_hold_is_quoted_with_its_remaining_seconds(
    vault_config: Path, template_vault: Path
) -> None:
    """The operator's question is "how long", not merely "is it held"."""
    del vault_config
    from knotica.mcp_server.tools_vault import _loop_once_payload

    held = {
        "held": True,
        "reasons": ["cadence held: 0.82h since last eval start < 1h interval"],
        "cadence_remaining_seconds": 638.0,
    }
    with patch("knotica.core.loop.LoopRunner.hold_preview", return_value=held):
        body = _payload(
            _loop_once_payload(
                LocalFSStore(template_vault),
                template_vault,
                TOPIC,
                confirm="",
                principal=TEST_PRINCIPAL,
            )
        )

    assert body["holds"]["held"] is True
    assert body["holds"]["cadence_remaining_seconds"] == 638.0


def test_a_preview_whose_hold_probe_fails_still_quotes_a_cost_and_mints_a_nonce(
    vault_config: Path, template_vault: Path
) -> None:
    """The probe is a convenience; it must never be able to break the preview."""
    del vault_config
    from knotica.mcp_server.tools_vault import _loop_once_payload

    with patch("knotica.core.loop.LoopRunner.hold_preview", side_effect=RuntimeError("git down")):
        body = _payload(
            _loop_once_payload(
                LocalFSStore(template_vault),
                template_vault,
                TOPIC,
                confirm="",
                principal=TEST_PRINCIPAL,
            )
        )

    assert body["confirm_nonce"]
    assert body["holds"]["held"] is False, "an unknown hold state must not claim a hold"
