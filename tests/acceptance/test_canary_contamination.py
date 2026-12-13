"""Acceptance: a canary act emits no canary text through any channel, and an interrupted look counts.

Each scenario runs ``improve eval --canary`` in a process of its own with ``--verbose`` and
the model SDK's debug logging switched on before the SDK is imported, the SDK's real client
talking to a server that answers on the loopback interface. It then searches standard
output, standard error, every log record and the arguments and environment of every
process the act started for the distinctive terms of the canary's questions, reference
answers, supporting quotes, source records and the answers the server gave.
"""

from __future__ import annotations

import signal
from pathlib import Path

import pytest

from drivers.canary_child import ModelServer, finish, start_canary_evaluation
from drivers.canary_sets import (
    MEASUREMENTS_FOLDER,
    READINGS_FOLDER,
    CommittedCanary,
    canary_questions,
    commit_canary,
    everything_text,
    json_at_head,
    terms_found,
    tracked_under,
)
from drivers.evaluations import golden_questions, seed_golden_set

REPLY_TERM = "zqreply"


@pytest.fixture
def canary(vault_config: Path, template_vault: Path) -> CommittedCanary:
    seed_golden_set(template_vault, golden_questions())
    return commit_canary(template_vault, canary_questions(3))


def _first_request(server: ModelServer, child: object) -> bool:
    """Wait for the act's first request, or for the act to end without one."""
    for _ in range(240):
        if server.first_request.wait(timeout=0.5):
            return True
        if child.poll() is not None:  # type: ignore[attr-defined]
            return False
    return False


def _leaks(text: str, canary: CommittedCanary) -> list[str]:
    return terms_found(text, canary.questions) + ([REPLY_TERM] if REPLY_TERM in text else [])


def test_a_canary_act_whose_every_request_fails_with_its_question_in_the_message_emits_no_canary_text(
    canary: CommittedCanary, tmp_path: Path
) -> None:
    with ModelServer([q.question for q in canary.questions], "fail") as server:
        run = finish(start_canary_evaluation(server, tmp_path), tmp_path)

    assert run.exit_code == 1, run.stderr[-2000:]
    assert _leaks(run.everything(), canary) == []


def test_a_canary_act_that_succeeds_with_one_unusable_judge_sample_emits_no_canary_text(
    canary: CommittedCanary, tmp_path: Path
) -> None:
    with ModelServer([q.question for q in canary.questions], "answer") as server:
        run = finish(start_canary_evaluation(server, tmp_path), tmp_path)

    assert run.exit_code == 0, run.stderr[-2000:]
    assert _leaks(run.everything(), canary) == []


def test_no_process_a_canary_act_starts_holds_a_questions_terms_in_its_arguments_or_environment(
    canary: CommittedCanary, tmp_path: Path
) -> None:
    with ModelServer([q.question for q in canary.questions], "answer") as server:
        run = finish(start_canary_evaluation(server, tmp_path), tmp_path)

    assert run.exit_code == 0, run.stderr[-2000:]
    assert run.processes, "the act started no process the stand-in could record"
    assert _leaks(everything_text(run.processes), canary) == []


def test_an_interrupted_look_is_recorded_as_interrupted_counted_and_exits_1(
    canary: CommittedCanary, tmp_path: Path, template_vault: Path
) -> None:
    with ModelServer([q.question for q in canary.questions], "hold") as server:
        child = start_canary_evaluation(server, tmp_path)
        assert _first_request(server, child), "the act ended before making a request"
        child.send_signal(signal.SIGINT)
        server.release()
        run = finish(child, tmp_path)

    readings = tracked_under(template_vault, READINGS_FOLDER)
    assert run.exit_code == 1, run.stderr[-2000:]
    assert len(readings) == 1, readings
    record = json_at_head(template_vault, readings[0])
    assert (record["outcome"], record["scalar"], record["look"]) == ("interrupted", None, 1)


def test_an_interrupted_repeat_of_a_measurement_is_recorded_as_interrupted_counted_and_exits_1(
    canary: CommittedCanary, tmp_path: Path, template_vault: Path
) -> None:
    with ModelServer([q.question for q in canary.questions], "hold") as server:
        child = start_canary_evaluation(server, tmp_path, "--repeats", "5")
        assert _first_request(server, child), "the act ended before making a request"
        child.send_signal(signal.SIGINT)
        server.release()
        run = finish(child, tmp_path)

    measurements = tracked_under(template_vault, MEASUREMENTS_FOLDER)
    assert run.exit_code == 1, run.stderr[-2000:]
    assert len(measurements) == 1, measurements
    record = json_at_head(template_vault, measurements[0])
    assert [(r["look"], r["outcome"]) for r in record["runs"]] == [(1, "interrupted")]
    assert record["repeats"] == 0
