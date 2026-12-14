"""The script that computes the canary's numbers from a vault's canary records.

Its inputs are two sessions' measurement records, the readings beside them and a seed; its
output is aggregates and the seeds it used, and never a question, an answer, an id or a
per-question result. The fixtures are built so the answers are known by hand: a few
questions that flip between two grades, the rest still, and every expected number here is
written out from the rule it states (the bootstrap's draws included, by a generator of the
test's own). The records a fixture holds carry placeholder summaries and rates: the script
recomputes everything from the kept scores.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import math
import os
import random
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean
from types import ModuleType

import pytest
from test_canary_records import COMMIT, MANIFEST_SHA, reading, scored_result

from knotica.core.noise_stats import IndependenceCheck
from knotica.core.records.canary import (
    CanaryReading,
    LookOutcome,
    LookReason,
    Unarmed,
    UnscoredReading,
)
from knotica.core.records.canary_measurement import (
    MEASUREMENTS_FOLDER,
    CanaryMeasurement,
    CanaryQuestionScores,
    CanaryRun,
    CanaryScore,
    MeasurementSummary,
    QuestionRates,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "canary_holdout_numbers.py"

TOPIC = "memory-core"
QUESTIONS = 42
FIRST_ID = "20261208T101500Z-1a2b3c4d"
SECOND_ID = "20261209T101500Z-5e6f7a8b"
SEED = 7
RESAMPLES = 2000
FEW_DRAWS = ["--draws", "200"]  # the false-alarm section has tests of its own
POWER_Z = 0.8416
ALARM_MULTIPLE = 3.0
Q95_AT_9 = 16.919  # chi-square, 9 degrees of freedom: the 95th percentile
Q05_AT_9 = 3.3251
Q975_AT_9 = 19.0228
Q025_AT_9 = 2.7004
DIGEST = "d" * 64

Column = tuple[float, ...]
UP: Column = (1.0, 0.0, 1.0, 0.0, 1.0)
DOWN: Column = (0.0, 1.0, 0.0, 1.0, 0.0)
STILL: Column = (0.5,) * 5
SHIFTED_UP: Column = (0.8,) * 5


@pytest.fixture(scope="module")
def numbers() -> ModuleType:
    """Load the script as a module -- `scripts/` is not an importable package."""
    spec = importlib.util.spec_from_file_location("canary_holdout_numbers", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Fixtures: records rendered by the record types
# ---------------------------------------------------------------------------


def question_id(index: int) -> str:
    return f"canary-{index:016x}"


def session(
    measurement_id: str,
    columns: Sequence[Column],
    *,
    commit: str = COMMIT,
    first_look: int = 1,
    ids: Sequence[str] | None = None,
) -> CanaryMeasurement:
    """One session: every column is a question's quality in each kept repeat."""
    repeats = len(columns[0])
    names = ids or [question_id(index) for index in range(len(columns))]
    scalars = tuple(fmean(column[repeat] for column in columns) for repeat in range(repeats))
    rows = tuple(
        CanaryQuestionScores(
            id=name,
            scores=tuple(
                CanaryScore(
                    qa_accuracy=quality,
                    citation_validity=1.0,
                    quality=quality,
                    answer_sha256=DIGEST,
                )
                for quality in column
            ),
            rates=QuestionRates(
                flip_rate=0.0,
                accuracy_flip_rate=0.0,
                citation_flip_rate=0.0,
                answer_change_rate=0.0,
                regrade_flip_rate=0.0,
                variance_share=None,
            ),
        )
        for name, column in zip(names, columns, strict=True)
    )
    base = reading()
    return CanaryMeasurement(
        measurement_id=measurement_id,
        topic=TOPIC,
        principal=base.principal,
        corpus_ref=f"git:{commit}",
        harness_version="h-1",
        judge_samples=3,
        models=base.models,
        tokens=base.tokens,
        canary_manifest_sha=MANIFEST_SHA,
        questions=len(columns),
        repeats_asked=repeats,
        repeats=repeats,
        stopped_reason=None,
        runs=tuple(
            CanaryRun(look=first_look + index, outcome=LookOutcome.SCORED, cost_usd=0.1, scalar=s)
            for index, s in enumerate(scalars)
        ),
        per_question=rows,
        summary=MeasurementSummary(
            mean_scalar=0.123,
            pooled_spread=0.456,
            spread_of_runs=0.789,
            independence_check=IndependenceCheck.FAILED,
            spread=0.321,
            flip_rate=0.5,
        ),
        cost_usd=0.1 * repeats,
    )


def pair(first: Sequence[Column], second: Sequence[Column]) -> list[CanaryMeasurement]:
    return [
        session(FIRST_ID, first),
        session(SECOND_ID, second, first_look=len(first[0]) + 1),
    ]


def padded(head: Sequence[Column], width: int = QUESTIONS, fill: Column = STILL) -> list[Column]:
    return [*head, *([fill] * (width - len(head)))]


def quiet() -> list[CanaryMeasurement]:
    """Four flippers in opposite phase, so a run's scalar never moves; 38 still."""
    return pair(padded([UP, UP, DOWN, DOWN]), padded([DOWN, DOWN, UP, UP]))


def in_step() -> list[CanaryMeasurement]:
    """The four flippers move together: every question's shock is shared."""
    return pair(padded([UP] * 4), padded([DOWN] * 4))


def shifted() -> list[CanaryMeasurement]:
    """The quiet flippers, and ten questions that stand 0.3 higher in the second session."""
    first = padded([UP, UP, DOWN, DOWN, *([STILL] * 10)])
    second = padded([DOWN, DOWN, UP, UP, *([SHIFTED_UP] * 10)])
    return pair(first, second)


def one_flipper() -> list[CanaryMeasurement]:
    return pair(padded([UP]), padded([DOWN]))


def tiny() -> list[CanaryMeasurement]:
    wobble = (0.5, 0.51, 0.5, 0.51, 0.5)
    return pair(padded([wobble]), padded([(0.51, 0.5, 0.51, 0.5, 0.51)]))


def flat() -> list[CanaryMeasurement]:
    return pair(padded([]), padded([]))


def write_vault(root: Path, records: Sequence[CanaryMeasurement | CanaryReading]) -> Path:
    """A topic folder holding each record where its type says it lives; returns the folder."""
    for record in records:
        path = root / record.record_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(record.to_json(), encoding="utf-8")
    return root / TOPIC


def records_of(numbers: ModuleType, measurements: list[CanaryMeasurement]) -> object:
    return numbers.Records(measurements=tuple(measurements), readings=(), skipped=0)


# ---------------------------------------------------------------------------
# The rules, written out: the seed, the draws, the percentile
# ---------------------------------------------------------------------------


def adoption_seed(*ids: str) -> int:
    return int(hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest(), 16)


def bootstrap(variances: Sequence[float], seed: int) -> list[float]:
    """2,000 draws of 42 questions with replacement, each carrying its variance; weight 1."""
    rng = random.Random(seed)
    size = len(variances)
    return sorted(
        math.sqrt(math.fsum(rng.choices(variances, k=size))) / size for _ in range(RESAMPLES)
    )


def percentile(ordered: Sequence[float], fraction: float) -> float:
    position = fraction * (len(ordered) - 1)
    below, above = math.floor(position), math.ceil(position)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


FLIPPER = 2.5 / 9  # five 0s and five 1s over ten repeats: 10 x 0.25 / 9
QUIET_VARIANCES = [FLIPPER] * 4 + [0.0] * 38
SHIFTED_STEP = 10 * 0.15**2 / 9  # five 0.5s and five 0.8s: ten deviations of 0.15
SHIFTED_VARIANCES = [FLIPPER] * 4 + [SHIFTED_STEP] * 10 + [0.0] * 28


# ---------------------------------------------------------------------------
# Pooled spread, its interval, the spread of runs, the check and the degrees of freedom
# ---------------------------------------------------------------------------


def test_the_pooled_spread_of_the_quiet_fixture_is_the_square_root_of_its_variances_over_n(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))

    assert result.repeats == 10
    assert result.questions == QUESTIONS
    assert result.summary.pooled_spread == pytest.approx(math.sqrt(4 * FLIPPER) / 42, rel=1e-9)
    assert result.summary.spread_of_runs == 0.0
    assert result.summary.independence_check is IndependenceCheck.PASSED
    assert result.summary.spread == result.summary.pooled_spread
    assert result.summary.mean_scalar == pytest.approx(21 / 42)


def test_the_pooled_spread_is_at_weight_one_not_at_the_main_sets_weight(
    numbers: ModuleType,
) -> None:
    pooled = numbers.analyze(records_of(numbers, quiet())).summary.pooled_spread

    assert pooled == pytest.approx(math.sqrt(10 / 9) / 42)
    assert pooled != pytest.approx(0.85 * math.sqrt(10 / 9) / 42)


def test_the_interval_is_the_bootstraps_percentiles_from_the_seed_the_adoption_takes(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))
    draws = bootstrap(QUIET_VARIANCES, adoption_seed(FIRST_ID, SECOND_ID))

    assert result.seed == adoption_seed(FIRST_ID, SECOND_ID)
    assert result.seed_given is False
    assert result.pooled.lower == pytest.approx(percentile(draws, 0.025), rel=1e-9)
    assert result.pooled.upper == pytest.approx(percentile(draws, 0.975), rel=1e-9)
    assert result.pooled.lower_one_sided == pytest.approx(percentile(draws, 0.05), rel=1e-9)
    assert result.pooled.upper_one_sided == pytest.approx(percentile(draws, 0.95), rel=1e-9)


def test_a_given_seed_replaces_the_adoptions_and_is_reported_as_given(numbers: ModuleType) -> None:
    result = numbers.analyze(records_of(numbers, quiet()), seed=SEED)
    draws = bootstrap(QUIET_VARIANCES, SEED)

    assert (result.seed, result.seed_given) == (SEED, True)
    assert result.pooled.upper_one_sided == pytest.approx(percentile(draws, 0.95), rel=1e-9)


def test_in_step_flippers_fail_the_check_and_the_spread_put_into_use_is_the_spread_of_runs(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, in_step()))
    pooled = math.sqrt(10 / 9) / 42
    runs = (
        math.sqrt(40 / 9) / 42
    )  # ten scalars, five at 23/42 and five at 19/42: deviations of 2/42

    assert result.summary.pooled_spread == pytest.approx(pooled, rel=1e-9)
    assert result.summary.spread_of_runs == pytest.approx(runs, rel=1e-9)
    assert result.summary.independence_check is IndependenceCheck.FAILED
    assert result.summary.spread == pytest.approx(runs, rel=1e-9)


def test_the_spread_of_runs_has_its_chi_square_interval_at_nine_degrees(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, in_step()))
    runs = math.sqrt(40 / 9) / 42

    def bound(quantile: float) -> float:
        return runs * math.sqrt(9 / quantile)

    assert result.direct.lower == pytest.approx(bound(Q975_AT_9), rel=1e-3)
    assert result.direct.upper == pytest.approx(bound(Q025_AT_9), rel=1e-3)
    assert result.direct.lower_one_sided == pytest.approx(bound(Q95_AT_9), rel=1e-3)
    assert result.direct.upper_one_sided == pytest.approx(bound(Q05_AT_9), rel=1e-3)


def test_the_effective_degrees_of_freedom_follow_the_welch_satterthwaite_rule(
    numbers: ModuleType,
) -> None:
    quiet_result = numbers.analyze(records_of(numbers, quiet()))
    failed = numbers.analyze(records_of(numbers, in_step()))
    shifted_result = numbers.analyze(records_of(numbers, shifted()))
    total = math.fsum(SHIFTED_VARIANCES)
    squares = math.fsum(v * v for v in SHIFTED_VARIANCES) / 9

    assert quiet_result.effective_degrees == pytest.approx(36.0)
    assert quiet_result.band_degrees == pytest.approx(36.0)
    assert shifted_result.effective_degrees == pytest.approx(total**2 / squares)
    assert failed.effective_degrees == pytest.approx(36.0)
    assert failed.band_degrees == 9  # K - 1 when the band is the spread of runs


# ---------------------------------------------------------------------------
# The two sessions
# ---------------------------------------------------------------------------


def test_the_sessions_means_their_difference_and_the_bound_of_two_times_spread_times_root_of_two_fifths(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, shifted()))
    spread = 1 / 36  # sqrt(1 + 1/4 + 1/9 ...) the variances sum to 49/36, root 7/6, over 42

    assert result.summary.pooled_spread == pytest.approx(spread, rel=1e-9)
    assert [fmean(s.scalars) for s in result.sessions] == pytest.approx([21 / 42, 24 / 42])
    assert result.contrast.difference == pytest.approx(-3 / 42)
    assert result.contrast.bound == pytest.approx(2 * spread * math.sqrt(2 / 5), rel=1e-9)
    assert abs(result.contrast.difference) > result.contrast.bound


def test_the_between_session_component_is_what_the_means_vary_beyond_what_the_spread_explains(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, shifted()))
    spread = 1 / 36
    of_the_means = ((3 / 42) ** 2) / 2  # the sample variance of two means a distance d apart
    explained = spread**2 * (1 / 5 + 1 / 5) / 2

    assert result.contrast.between_spread == pytest.approx(math.sqrt(of_the_means - explained))


def test_the_component_is_zero_when_the_means_vary_no_more_than_the_spread_explains(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))

    assert result.contrast.difference == 0.0
    assert abs(result.contrast.difference) <= result.contrast.bound
    assert result.contrast.between_spread == 0.0


# ---------------------------------------------------------------------------
# The band and baseline as the adoption would store them, and the loss figures
# ---------------------------------------------------------------------------


def test_the_band_is_the_selected_spread_with_the_stored_upper_bound_and_the_baseline_the_mean(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))
    draws = bootstrap(QUIET_VARIANCES, adoption_seed(FIRST_ID, SECOND_ID))
    spread = math.sqrt(4 * FLIPPER) / 42
    adoption = result.adoption

    assert adoption.band.spread == pytest.approx(spread, rel=1e-9)
    assert adoption.band.spread_upper == pytest.approx(percentile(draws, 0.95), rel=1e-9)
    assert adoption.band.repeats == 10
    assert adoption.baseline.scalar == pytest.approx(21 / 42)
    assert adoption.baseline.baseline_runs == 10
    assert adoption.baseline.baseline_corpus_ref == f"git:{COMMIT}"


def test_a_failed_check_stores_the_chi_square_bound_on_the_spread_of_runs(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, in_step()))
    runs = math.sqrt(40 / 9) / 42

    assert result.adoption.band.spread == pytest.approx(runs, rel=1e-9)
    assert result.adoption.band.spread_upper == pytest.approx(
        runs * math.sqrt(9 / Q05_AT_9), rel=1e-3
    )


def test_the_loss_a_one_run_reading_can_see_is_in_scalar_and_in_questions_against_ten_runs(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))
    draws = bootstrap(QUIET_VARIANCES, adoption_seed(FIRST_ID, SECOND_ID))
    reach = (ALARM_MULTIPLE + POWER_Z) * math.sqrt(1 + 1 / 10)
    spread, upper = math.sqrt(4 * FLIPPER) / 42, percentile(draws, 0.95)
    loss = result.adoption.loss

    assert loss.detectable_loss == pytest.approx(reach * spread, rel=1e-9)
    assert loss.detectable_loss_questions == pytest.approx(reach * spread * 42, rel=1e-9)
    assert loss.detectable_loss_upper == pytest.approx(reach * upper, rel=1e-9)
    assert loss.detectable_loss_upper_questions == pytest.approx(reach * upper * 42, rel=1e-9)


def test_sessions_at_two_commits_are_both_reported(numbers: ModuleType) -> None:
    other = "b" * 40
    first, second = quiet()
    records = [first, session(SECOND_ID, padded([DOWN, DOWN, UP, UP]), commit=other, first_look=6)]

    text = numbers.render(numbers.analyze(records_of(numbers, records)))

    assert f"at git:{COMMIT}, git:{other} (the sessions differ)" in text
    assert second.corpus_ref == f"git:{COMMIT}"


def test_fewer_than_five_kept_repeats_are_not_put_into_use_and_the_script_says_why(
    numbers: ModuleType,
) -> None:
    columns = padded([(1.0, 0.0)], fill=(0.5, 0.5))
    result = numbers.analyze(
        records_of(numbers, pair(columns, padded([(0.0, 1.0)], fill=(0.5,) * 2)))
    )

    assert result.repeats == 4
    assert result.adoption is numbers.NotAdopted.TOO_FEW_REPEATS
    assert result.size is None


def test_no_spread_at_all_is_not_put_into_use(numbers: ModuleType) -> None:
    result = numbers.analyze(records_of(numbers, flat()))

    assert result.summary.spread == 0.0
    assert result.adoption is numbers.NotAdopted.NO_SPREAD


# ---------------------------------------------------------------------------
# The size check
# ---------------------------------------------------------------------------


def test_the_size_threshold_is_one_question_over_the_reach_of_a_one_run_reading_at_ten_runs(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))

    assert result.size.threshold == pytest.approx(
        1 / 42 / ((3 + 0.8416) * math.sqrt(1.1)), rel=1e-9
    )
    assert result.size.threshold == pytest.approx(0.00591, abs=5e-6)


def test_the_bounds_of_the_check_are_the_stored_upper_bound_and_the_fifth_percentile(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, quiet()))
    draws = bootstrap(QUIET_VARIANCES, adoption_seed(FIRST_ID, SECOND_ID))

    assert result.size.upper == pytest.approx(percentile(draws, 0.95), rel=1e-9)
    assert result.size.lower == pytest.approx(percentile(draws, 0.05), rel=1e-9)


def test_a_failed_check_uses_the_spread_of_runs_with_its_chi_square_one_sided_bounds(
    numbers: ModuleType,
) -> None:
    result = numbers.analyze(records_of(numbers, in_step()))
    runs = math.sqrt(40 / 9) / 42

    assert result.size.upper == pytest.approx(runs * math.sqrt(9 / Q05_AT_9), rel=1e-3)
    assert result.size.lower == pytest.approx(runs * math.sqrt(9 / Q95_AT_9), rel=1e-3)


@pytest.mark.parametrize(
    ("upper", "lower", "expected"),
    [
        (0.005, 0.001, "shows"),  # U below the line
        (0.006, 0.001, "cannot tell"),  # U at the line is not below it
        (0.006, 0.0059, "cannot tell"),
        (0.009, 0.006, "does not show"),  # L at the line
        (0.009, 0.007, "does not show"),
    ],
)
def test_the_verdict_is_shows_below_it_and_does_not_show_at_or_above_it(
    numbers: ModuleType, upper: float, lower: float, expected: str
) -> None:
    assert numbers.size_verdict(upper, lower, 0.006).value == expected


@pytest.mark.parametrize(
    ("fixture", "verdict"),
    [(tiny, "shows"), (one_flipper, "cannot tell"), (quiet, "does not show")],
)
def test_the_verdict_of_a_fixture_follows_from_its_bounds(
    numbers: ModuleType, fixture: object, verdict: str
) -> None:
    result = numbers.analyze(records_of(numbers, fixture()))  # type: ignore[operator]
    size = result.size

    assert size.verdict.value == verdict
    assert (size.upper < size.threshold) == (verdict == "shows")
    assert (size.lower >= size.threshold) == (verdict == "does not show")


# ---------------------------------------------------------------------------
# The records read, the looks counted, what is refused
# ---------------------------------------------------------------------------


def test_a_topic_folder_stands_for_its_measurements_and_readings_and_unreadable_ones_are_counted(
    numbers: ModuleType, tmp_path: Path
) -> None:
    scored = reading(topic=TOPIC, reading_id="20261214T101500Z-1a2b3c4d", look=11)
    failed = reading(
        UnscoredReading(outcome=LookOutcome.FAILED),
        topic=TOPIC,
        reading_id="20261214T111500Z-1a2b3c4d",
        look=12,
    )
    folder = write_vault(tmp_path, [*quiet(), scored, failed])
    broken = tmp_path / TOPIC / MEASUREMENTS_FOLDER / "20261210T101500Z-deadbeef.json"
    broken.write_text("{not a record", encoding="utf-8")

    records = numbers.load_records([folder])
    result = numbers.analyze(records)

    assert (len(records.measurements), len(records.readings), records.skipped) == (2, 2, 1)
    assert "2 measurements, 2 readings (1 scored); skipped 1" in numbers.render(result)


def test_the_report_lists_every_look_in_its_numbers_order_with_who_took_it_and_what_it_gave(
    numbers: ModuleType, tmp_path: Path
) -> None:
    """Date, record kind, principal's kind, commit, outcome and scalar; a reading adds its pairing,
    the alarm it recorded and the conservative loss figure. A look that did not score shows none."""
    scored = reading(topic=TOPIC, reading_id="20261214T101500Z-1a2b3c4d", look=11)
    failed = reading(
        UnscoredReading(outcome=LookOutcome.FAILED),
        topic=TOPIC,
        reading_id="20261214T111500Z-1a2b3c4d",
        look=12,
    )
    records = numbers.load_records([write_vault(tmp_path, [failed, scored, *quiet()])])

    lines = numbers.looks.section(records).splitlines()

    at = f"git:{COMMIT[:8]}"
    assert lines[0] == "every look so far: 12 (2 measurements, 2 readings)"
    assert [line.split(":")[0] for line in lines[1:]] == [f"look {n}" for n in range(1, 13)]
    assert lines[1].startswith(
        f"look 1: 2026-12-08T10:15:00Z measurement, human, {at}, scored, scalar "
    )
    assert lines[6].startswith(
        f"look 6: 2026-12-09T10:15:00Z measurement, human, {at}, scored, scalar "
    )
    assert lines[11] == (
        f"look 11: 2026-12-14T10:15:00Z reading, human, {at}, scored, scalar 0.800000, "
        "paired with main generation 4, alarm quiet, "
        "detectable loss (upper) 0.050000 (0.100 questions)"
    )
    assert lines[12] == f"look 12: 2026-12-14T11:15:00Z reading, human, {at}, failed"


def test_a_reading_whose_alarm_was_not_armed_says_why_in_the_list_of_looks(
    numbers: ModuleType, tmp_path: Path
) -> None:
    unarmed = reading(
        scored_result(alarm=Unarmed(reason=LookReason.NO_BAND, adopted_at=None), loss=None),
        topic=TOPIC,
        reading_id="20261214T101500Z-1a2b3c4d",
        look=11,
    )
    records = numbers.load_records([write_vault(tmp_path, [*quiet(), unarmed])])

    assert (
        numbers.looks.section(records)
        .splitlines()[-1]
        .endswith("scalar 0.800000, paired with main generation 4, alarm unarmed (no-band)")
    )


def test_a_record_file_named_directly_is_parsed_as_what_it_is(
    numbers: ModuleType, tmp_path: Path
) -> None:
    folder = write_vault(
        tmp_path, [*quiet(), reading(topic=TOPIC, reading_id="20261214T101500Z-1a2b3c4d")]
    )
    files = sorted(folder.rglob("*.json"))

    records = numbers.load_records(files)

    assert (len(records.measurements), len(records.readings), records.skipped) == (2, 1, 0)


def test_two_sessions_are_needed_and_they_must_be_one_measurement(numbers: ModuleType) -> None:
    one, _ = quiet()
    third = session("20261210T101500Z-0a0b0c0d", padded([UP, UP, DOWN, DOWN]), first_look=11)
    other_questions = session(
        SECOND_ID, padded([DOWN, DOWN, UP, UP]), ids=[question_id(100 + i) for i in range(42)]
    )

    for given in ([one], [*quiet(), third], [one, other_questions]):
        with pytest.raises(numbers.UsageError):
            numbers.analyze(records_of(numbers, given))


def test_main_prints_the_report_and_a_usage_failure_names_no_record(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, [quiet()[0]])

    status = numbers.main([str(folder)])
    captured = capsys.readouterr()

    assert status == 2
    assert captured.out == ""
    assert "two sessions" in captured.err
    assert FIRST_ID not in captured.err


# ---------------------------------------------------------------------------
# The same records and the same seed print the same text
# ---------------------------------------------------------------------------


def test_the_same_records_and_seed_print_the_same_text_and_another_seed_another_interval(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, quiet())

    def run(*extra: str) -> str:
        assert numbers.main([*extra, *FEW_DRAWS, str(folder)]) == 0
        return capsys.readouterr().out

    first, second = run("--seed", "5"), run("--seed", "5")
    other = run("--seed", "6")

    assert first == second
    assert first != other
    assert "bootstrap seed: 5 (given)" in first
    assert f"bootstrap seed: {adoption_seed(FIRST_ID, SECOND_ID)} (the adoption's)" in run()


def test_the_report_prints_every_number_the_record_lists(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, quiet())

    assert numbers.main([*FEW_DRAWS, str(folder)]) == 0
    text = capsys.readouterr().out

    for label in (
        "repeats kept: 5 + 5, K = 10",
        "pooled spread (weight 1)",
        "spread of runs",
        "independence check: passed",
        "effective degrees of freedom: 36.00",
        "session 1 mean: 0.500000",
        "difference of the means",
        "between-session component",
        "size check",
        "band: spread",
        "baseline: 0.500000 over 10 runs",
        "detectable loss of a one-run reading",
        "upper",
    ):
        assert label in text, label
    assert "pooled spread (weight 1): 0.025097" in text


# ---------------------------------------------------------------------------
# Aggregates only: no question, answer, id or per-question result leaves the process
# ---------------------------------------------------------------------------

MARKER_QUESTION = "What does Zanzibar's marker paragraph say about tenebrous retries?"
MARKER_ID = "canary-c0ffee00c0ffee00"
MARKER_DIGEST = "ab" * 32


def plant(vault: Path) -> Path:
    """Records that carry a marker id and digest, and files of the set that carry the question."""
    ids = [MARKER_ID, *[question_id(index) for index in range(1, QUESTIONS)]]
    columns = padded([UP, UP, DOWN, DOWN])
    first = session(FIRST_ID, columns, ids=ids)
    second = session(SECOND_ID, padded([DOWN, DOWN, UP, UP]), ids=ids, first_look=6)
    marked = [_with_digest(record, MARKER_DIGEST) for record in (first, second)]
    folder = write_vault(
        vault, [*marked, reading(topic=TOPIC, reading_id="20261214T101500Z-1a2b3c4d")]
    )
    canary = folder / ".knotica" / "canary"
    (canary / "canary.jsonl").write_text(f'{{"question": "{MARKER_QUESTION}"}}\n', encoding="utf-8")
    (canary / "MANIFEST.json").write_text(f'{{"note": "{MARKER_QUESTION}"}}', encoding="utf-8")
    (canary / "measurements" / "20261210T101500Z-deadbeef.json").write_text(
        MARKER_QUESTION, encoding="utf-8"
    )
    return folder


def _with_digest(record: CanaryMeasurement, digest: str) -> CanaryMeasurement:
    import dataclasses

    rows = tuple(
        dataclasses.replace(
            row,
            scores=tuple(dataclasses.replace(score, answer_sha256=digest) for score in row.scores),
        )
        for row in record.per_question
    )
    return dataclasses.replace(record, per_question=rows)


def test_no_question_id_digest_or_planted_text_reaches_either_stream(
    numbers: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = plant(tmp_path)
    opened: list[str] = []
    real_read_text = Path.read_text

    def spy(self: Path, *args: object, **kwargs: object) -> str:
        opened.append(self.name)
        return real_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", spy)

    assert numbers.main([*FEW_DRAWS, str(folder)]) == 0
    out, err = capsys.readouterr()

    for stream in (out, err):
        assert MARKER_QUESTION not in stream
        assert "Zanzibar" not in stream
        assert MARKER_ID not in stream and "c0ffee00" not in stream
        assert MARKER_DIGEST not in stream and "abab" not in stream
        assert "canary-" not in stream
        assert not re.search(r"(?=[0-9a-f]*[a-f])[0-9a-f]{64}", stream)
    assert "skipped 1" in out
    assert "canary.jsonl" not in opened and "MANIFEST.json" not in opened


def test_a_usage_failure_prints_no_text_of_a_record(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / TOPIC / ".knotica" / "canary" / "measurements"
    folder.mkdir(parents=True)
    (folder / "20261210T101500Z-deadbeef.json").write_text(MARKER_QUESTION, encoding="utf-8")

    status = numbers.main([str(tmp_path / TOPIC)])
    out, err = capsys.readouterr()

    assert status == 2
    assert MARKER_QUESTION not in out + err


# ---------------------------------------------------------------------------
# Read-only, no configuration, nothing of the evals extra
# ---------------------------------------------------------------------------


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(path.relative_to(root)): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_it_writes_nothing_and_resolves_no_configuration_with_the_environment_emptied(
    numbers: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = tmp_path / "vault"
    folder = write_vault(vault, quiet())
    home = tmp_path / "home"
    home.mkdir()
    for name in [key for key in os.environ if key.startswith(("KNOTICA", "XDG_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(home))
    before = snapshot(vault)
    for path in sorted(vault.rglob("*"), reverse=True):
        path.chmod(0o555 if path.is_dir() else 0o444)
    try:
        assert numbers.main([*FEW_DRAWS, str(folder)]) == 0
    finally:
        for path in vault.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
    capsys.readouterr()

    assert snapshot(vault) == before
    assert list(home.rglob("*")) == []


def test_the_script_imports_no_configuration_store_or_loader() -> None:
    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    forbidden = ("config", "store", "evals", "vault_layout.resolve", "load")
    assert [
        name for name in imported if any(word in name.split(".")[-1] for word in forbidden)
    ] == []
    assert not any(name.startswith("knotica.evals") for name in imported)


def test_loading_the_script_loads_nothing_of_the_evals_extra_or_the_canarys_loader() -> None:
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(SCRIPT_PATH)!r})\n"
        "module = importlib.util.module_from_spec(spec); sys.modules['m'] = module\n"
        "spec.loader.exec_module(module)\n"
        "bad = [n for n in sys.modules if n == 'dspy' or n.startswith('knotica.evals.canary.load')]\n"
        "print(bad)\n"
    )
    done = subprocess.run(  # noqa: S603 -- our own interpreter, our own text
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=REPO_ROOT
    )

    assert done.stdout.strip() == "[]"


def test_the_script_stays_under_four_hundred_lines() -> None:
    assert len(SCRIPT_PATH.read_text(encoding="utf-8").splitlines()) < 400
