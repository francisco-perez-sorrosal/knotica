"""What one canary look is expected to cost, estimated from a measurement's kept repeats.

A measurement keeps the tokens of every repeat that made a request, the failed and the cut
ones included, and each run's cost. The estimate of a look taken from it is what one repeat
that was kept costs: the mean over the kept ones, never the total over every run divided by
the number of runs, which a failed repeat pulls down (a repeat that fails on its first request
would halve it).
"""

from pathlib import Path

import pytest
from test_canary_measurement_record import (
    interrupted_at_the_first,
    measurement,
    question,
    summary,
)
from test_canary_records import FIRST, MANIFEST_SHA, SECOND

from knotica.core.records.canary import LookModels, LookOutcome, ModelTokens
from knotica.core.records.canary_measurement import CanaryMeasurement, CanaryRun, StopReason
from knotica.evals.canary.look_estimate import LookEstimate, estimate_look
from knotica.evals.config import DEFAULT_CONFIG, JUDGE_SNAPSHOT, WORKER_SNAPSHOT
from knotica.store import LocalFSStore

MODELS = LookModels(judge=JUDGE_SNAPSHOT, worker=WORKER_SNAPSHOT)
QUESTIONS = 2
# At the price table's rates, $2 and $10 a million for the judge and $1 and $5 for the worker:
# a whole repeat (600,000 and 60,000 tokens to the judge, 1,200,000 and 120,000 to the worker)
# costs 1.8 + 1.8 = $3.60, and one cut at a third of it $1.20.
WHOLE_REPEAT = tuple(
    sorted(  # a record names its models in order
        (
            ModelTokens(model=JUDGE_SNAPSHOT, input_tokens=600_000, output_tokens=60_000),
            ModelTokens(model=WORKER_SNAPSHOT, input_tokens=1_200_000, output_tokens=120_000),
        ),
        key=lambda entry: entry.model,
    )
)
WHOLE_REPEAT_USD = 3.6
CUT_REPEAT_USD = 1.2


def tokens_of(whole: int, cut: int) -> tuple[ModelTokens, ...]:
    """The measurement's total: ``whole`` whole repeats and ``cut`` repeats cut at a third."""
    return tuple(
        ModelTokens(
            model=each.model,
            input_tokens=each.input_tokens * (3 * whole + cut) // 3,
            output_tokens=each.output_tokens * (3 * whole + cut) // 3,
        )
        for each in WHOLE_REPEAT
    )


def run(look: int, outcome: LookOutcome, cost_usd: float) -> CanaryRun:
    scored = outcome is LookOutcome.SCORED
    return CanaryRun(look=look, outcome=outcome, cost_usd=cost_usd, scalar=0.8 if scored else None)


def measured(runs: tuple[CanaryRun, ...], tokens: tuple[ModelTokens, ...]) -> CanaryMeasurement:
    """A measurement of these runs on the two models in use, whose kept repeats are the scored."""
    kept = sum(1 for each in runs if each.outcome is LookOutcome.SCORED)
    return measurement(
        models=MODELS,
        tokens=tokens,
        repeats_asked=len(runs) if kept == len(runs) else len(runs) + 1,
        repeats=kept,
        stopped_reason=None if kept == len(runs) else StopReason.FAILED,
        runs=runs,
        per_question=(
            question(FIRST, (0.9,) * kept, with_rates=kept >= 2),
            question(SECOND, (0.7,) * kept, with_rates=kept >= 2),
        ),
        summary=summary() if kept >= 2 else None,
        cost_usd=sum(each.cost_usd for each in runs),
    )


def estimated(tmp_path: Path, *measurements: CanaryMeasurement) -> LookEstimate:
    return estimate_look(
        LocalFSStore(tmp_path),
        (),
        DEFAULT_CONFIG,
        MODELS,
        canary_manifest_sha=MANIFEST_SHA,
        questions=QUESTIONS,
        readings=(),
        measurements=measurements,
    )


def test_a_failed_repeat_does_not_pull_the_estimate_below_what_a_kept_repeat_cost(
    tmp_path: Path,
) -> None:
    record = measured(
        (
            run(1, LookOutcome.SCORED, WHOLE_REPEAT_USD),
            run(2, LookOutcome.FAILED, CUT_REPEAT_USD),
        ),
        tokens_of(whole=1, cut=1),
    )

    found = estimated(tmp_path, record)

    assert found.basis == "last-canary"
    assert found.per_look_usd == pytest.approx(WHOLE_REPEAT_USD, abs=1e-4)


def test_a_repeat_cut_at_the_ceiling_is_left_out_as_a_failed_one_is(tmp_path: Path) -> None:
    record = measured(
        (
            run(1, LookOutcome.SCORED, WHOLE_REPEAT_USD),
            run(2, LookOutcome.SCORED, WHOLE_REPEAT_USD),
            run(3, LookOutcome.CEILING, CUT_REPEAT_USD),
        ),
        tokens_of(whole=2, cut=1),
    )

    assert estimated(tmp_path, record).per_look_usd == pytest.approx(WHOLE_REPEAT_USD, abs=1e-4)


def test_the_estimate_is_the_mean_over_the_repeats_that_were_kept(tmp_path: Path) -> None:
    """Two kept repeats of $3.60 and $1.20 (cost recorded to the cent) are $2.40 each, on average."""
    record = measured(
        (
            run(1, LookOutcome.SCORED, WHOLE_REPEAT_USD),
            run(2, LookOutcome.SCORED, CUT_REPEAT_USD),
        ),
        tokens_of(whole=1, cut=1),
    )

    assert estimated(tmp_path, record).per_look_usd == pytest.approx(2.4, abs=1e-4)


def test_when_every_repeat_was_kept_the_estimate_is_the_total_shared_over_them(
    tmp_path: Path,
) -> None:
    record = measured(
        tuple(run(look, LookOutcome.SCORED, WHOLE_REPEAT_USD) for look in (1, 2, 3)),
        tokens_of(whole=3, cut=0),
    )

    assert estimated(tmp_path, record).per_look_usd == pytest.approx(WHOLE_REPEAT_USD, abs=1e-4)


def test_a_measurement_that_kept_no_repeat_is_not_estimated_from_and_the_ceiling_stands(
    tmp_path: Path,
) -> None:
    record = measurement(
        **{**interrupted_at_the_first().__dict__, "models": MODELS, "tokens": tokens_of(0, 1)}
    )

    assert estimated(tmp_path, record) == LookEstimate(
        per_look_usd=DEFAULT_CONFIG.max_usd, basis="ceiling"
    )


def test_a_measurement_that_spent_nothing_shares_its_tokens_over_the_repeats_by_count(
    tmp_path: Path,
) -> None:
    record = measured(
        (run(1, LookOutcome.SCORED, 0.0), run(2, LookOutcome.FAILED, 0.0)),
        tokens_of(whole=1, cut=0),
    )

    assert estimated(tmp_path, record).per_look_usd == pytest.approx(WHOLE_REPEAT_USD / 2, abs=1e-4)
