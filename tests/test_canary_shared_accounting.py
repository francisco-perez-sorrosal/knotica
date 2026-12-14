"""What a canary look and a canary measurement share: one accounting, one mapping, one check of the set.

The evaluation and the measurement each score through :func:`score_canary`, and what they each
built around it must be built once. These tests hold that over a temporary vault and a scripted
model that bills nothing:

* a reply the API billed and the client would not hand over (a judge's, cut at its maximum, then
  retried) is in a measurement's recorded tokens and cost, in each look's own cost, and in the
  spend the stopping rule compares with the amount confirmed; the expected figures are worked
  out here from the usage the script reports and the price table, never from the code under test;
* the writer's error codes read as the closed commit failures through one function;
* a measurement run for a set other than the one its preview priced is refused before any
  request, as an evaluation is;
* the look reads the same stored records a report does, through public names, and the estimate
  lives in a module of its own that the plan still re-exports.
"""

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from knotica.core.canary_looks import read_measurements
from knotica.core.errors import ErrorCode
from knotica.core.records.canary_measurement import StopReason
from knotica.core.status_canary import main_records, manifest_weights, read_state
from knotica.evals.canary import look_estimate, look_inputs, look_plan
from knotica.evals.canary.look_output import MeasurementRecorded
from knotica.evals.canary.measure import run_measurement
from knotica.evals.canary.look_plan import Confirmed
from knotica.evals.canary.output import Refused
from knotica.evals.canary.refusals import CommitFailure, commit_failure_of
from knotica.evals.canary.scored import accounted
from knotica.evals.config import DEFAULT_CONFIG
from knotica.evals.harness.accounting import UsageAccountingClient, price_of
from knotica.evals.llm import Completion, LLMIncompleteResponseError, TokenUsage
from knotica.store import LocalFSStore
from support.vault import git_commit_count, git_head_sha, run_git
from test_canary_in_force import write_canary
from test_canary_measure import (
    OWNER,
    QUESTIONS,
    SERIAL,
    TOPIC,
    ScriptedModel,
    cost_of_one_look,
    plan_of,
)
from test_evals_harness import _JUDGE_MARKER

pytest.importorskip("dspy")

#: A judge's reply cut at its maximum: the API billed it, and the client hands over no text.
JUDGE = DEFAULT_CONFIG.judge_snapshot
CUT = TokenUsage(input_tokens=210, output_tokens=40)
SOURCES = Path(__file__).resolve().parent.parent / "src" / "knotica" / "evals" / "canary"


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """The template vault with a frozen canary committed beside its topic."""
    write_canary(template_vault, QUESTIONS, topic=TOPIC)
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-q", "-m", "freeze the canary")
    return template_vault


class CutOnce:
    """The measurement tests' scripted model, but its first judge reply is cut at its maximum.

    ``billed`` lists every reply the API would bill, in order, as ``(repeat, snapshot, usage)``:
    the replies handed over and the cut one alike. The judge then retries and the look scores.
    """

    def __init__(self) -> None:
        self._inner = ScriptedModel()
        self._cut_yet = False
        self.billed: list[tuple[int, str, TokenUsage]] = []

    def complete(self, *, snapshot: str, system: str, **call: Any) -> Completion:
        if _JUDGE_MARKER in system and not self._cut_yet:
            self._cut_yet = True
            self.billed.append((self._repeat(), snapshot, CUT))
            raise LLMIncompleteResponseError(ErrorCode.LLM_API_ERROR, "cut off", usage=CUT)
        completion = self._inner.complete(snapshot=snapshot, system=system, **call)
        self.billed.append((self._repeat(), snapshot, completion.usage))
        return completion

    def _repeat(self) -> int:
        """The repeat the latest request belongs to: the worker calls made so far, a repeat at a time."""
        return (self._inner.worker_calls - 1) // len(QUESTIONS)


def usd(billed: list[tuple[int, str, TokenUsage]]) -> float:
    """What the replies cost at the price table's rates, worked out from the script alone."""
    total = 0.0
    for _, snapshot, usage in billed:
        rate_in, rate_out = price_of(snapshot)
        total += usage.input_tokens / 1e6 * rate_in + usage.output_tokens / 1e6 * rate_out
    return total


def run(vault: Path, model: Any, repeats: int, *, amount: float, per_look_usd: float):  # type: ignore[no-untyped-def]
    confirmed = Confirmed(plan=plan_of(vault, repeats, per_look_usd), confirmed_usd=amount)
    return run_measurement(
        confirmed, source_root=vault, client=model, config=SERIAL, principal=OWNER
    )


def stored_record(vault: Path) -> dict[str, Any]:
    (measurement,) = read_measurements(LocalFSStore(vault), TOPIC)
    return json.loads(
        (
            vault / TOPIC / ".knotica/canary/measurements" / f"{measurement.measurement_id}.json"
        ).read_text(encoding="utf-8")
    )


# --- money: a billed reply the client would not hand over -----------------------------------------


def test_a_reply_cut_at_its_maximum_is_in_the_measurements_tokens_and_cost_and_each_runs_own(
    vault: Path,
) -> None:
    model = CutOnce()

    done = run(vault, model, 2, amount=100.0, per_look_usd=1.0)

    assert isinstance(done, MeasurementRecorded), done
    record = stored_record(vault)
    expected_tokens: dict[str, dict[str, int]] = {}
    for _, snapshot, usage in model.billed:
        total = expected_tokens.setdefault(snapshot, {"input_tokens": 0, "output_tokens": 0})
        total["input_tokens"] += usage.input_tokens
        total["output_tokens"] += usage.output_tokens
    assert record["tokens"] == expected_tokens
    assert record["cost_usd"] == pytest.approx(usd(model.billed))
    assert [run["cost_usd"] for run in record["runs"]] == [
        pytest.approx(usd([b for b in model.billed if b[0] == repeat])) for repeat in (0, 1)
    ]


def test_an_amount_that_fits_three_repeats_at_the_estimate_fits_two_when_a_cut_reply_is_billed(
    vault: Path,
) -> None:
    one_look = cost_of_one_look(vault)
    cut_alone = usd([(0, JUDGE, CUT)])
    assert 0 < cut_alone < one_look  # the premise: the cut reply costs something, but under a look
    model = CutOnce()

    done = run(vault, model, 5, amount=3 * one_look, per_look_usd=one_look)

    assert isinstance(done, MeasurementRecorded), done
    assert (done.repeats, done.stopped_reason) == (2, StopReason.CONFIRMED_AMOUNT)
    assert done.cost_usd == pytest.approx(2 * one_look + cut_alone)


def test_accounted_counts_a_billed_reply_the_wrapped_client_would_not_hand_over() -> None:
    model = CutOnce()
    client = accounted(model)  # type: ignore[arg-type]

    with pytest.raises(LLMIncompleteResponseError):
        client.complete(
            snapshot=JUDGE,
            system=_JUDGE_MARKER,
            messages=[],
            max_tokens=10,
        )

    assert isinstance(client, UsageAccountingClient)
    assert client.usage_summary() == {
        JUDGE: {
            "input_tokens": CUT.input_tokens,
            "output_tokens": CUT.output_tokens,
        }
    }


# --- one mapping of the writer's error codes -----------------------------------------------------


@pytest.mark.parametrize(
    ("code", "failure"),
    [
        (ErrorCode.LOCK_BUSY, CommitFailure.LOCK_BUSY),
        (ErrorCode.ACCESS_DENIED, CommitFailure.ACCESS_DENIED),
        (ErrorCode.GIT_ERROR, CommitFailure.GIT_ERROR),
        (ErrorCode.LLM_API_ERROR, CommitFailure.REFUSED),
    ],
)
def test_the_writers_error_codes_read_as_the_closed_commit_failures(
    code: ErrorCode, failure: CommitFailure
) -> None:
    assert commit_failure_of(code) is failure


# --- a measurement is refused for a set other than the one its preview priced ---------------------


def test_a_canary_frozen_again_since_the_preview_is_not_measured_and_bills_nothing(
    vault: Path,
) -> None:
    confirmed = Confirmed(plan=plan_of(vault, 3, 1.0), confirmed_usd=100.0)
    write_canary(vault, QUESTIONS[:2], topic=TOPIC)  # a freeze between the preview and the run
    model = ScriptedModel()
    commits, head = git_commit_count(vault), git_head_sha(vault)

    with pytest.raises(ValueError, match="canary"):
        run_measurement(
            confirmed,
            source_root=vault,
            client=model,  # type: ignore[arg-type]
            config=SERIAL,
            principal=OWNER,
        )

    assert model.worker_calls == 0
    assert read_measurements(LocalFSStore(vault), TOPIC) == ()
    assert (git_commit_count(vault), git_head_sha(vault)) == (commits, head)


def test_a_refused_measurement_is_the_closed_failure_the_command_prints() -> None:
    from knotica.evals.canary.output import refusal_for_failure
    from knotica.evals.canary.refusals import RefusalReason

    refused = refusal_for_failure(ValueError("the canary in force is no longer the one planned"))

    assert isinstance(refused, Refused) and refused.reason is RefusalReason.FAILED


# --- the look reads what a report reads, through public names; the estimate has its own module ----


def test_the_look_reads_the_stored_records_through_the_reports_public_names() -> None:
    assert callable(main_records) and callable(manifest_weights) and callable(read_state)
    tree = ast.parse((SOURCES / "look_inputs.py").read_text(encoding="utf-8"))
    private = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name.startswith("_")
    ]
    assert private == []
    assert look_inputs.read_canary_state is not None


def test_the_plan_re_exports_the_estimate_it_no_longer_holds() -> None:
    assert look_plan.LookEstimate is look_estimate.LookEstimate
    assert not hasattr(look_plan, "_scaled_evaluation") and not hasattr(look_plan, "_repriced")
