"""The false-alarm rates of the canary's alarm, by simulation and by resampling.

Each method is tested on a case whose true rate is known: a band so wide nothing fires, a
band so narrow everything does, and one case computed by hand in between. The rest pins the
rules around them (the seed, the tally, the interval, the rule that picks the honest figure)
and that the section the script prints holds aggregates only.
"""

from __future__ import annotations

import importlib.util
import math
import random
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from test_canary_holdout_numbers import (
    FIRST_ID,
    MARKER_DIGEST,
    MARKER_ID,
    MARKER_QUESTION,
    QUESTIONS,
    SCRIPT_PATH,
    SECOND_ID,
    TOPIC,
    flat,
    in_step,
    plant,
    quiet,
    write_vault,
)

from knotica.core import noise_stats as stats

RATES_PATH = SCRIPT_PATH.with_name("canary_holdout_rates.py")
DRAWS = 20_000
FEW = "200"
SIGMAS = 4.0


@pytest.fixture(scope="module")
def rates() -> ModuleType:
    spec = importlib.util.spec_from_file_location("canary_holdout_rates", RATES_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def numbers(rates: ModuleType) -> ModuleType:
    spec = importlib.util.spec_from_file_location("canary_holdout_numbers", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


FLIPPING = ((0.0, 1.0, 0.0, 1.0, 1.0),) * 8
STILL_HALF = ((0.5,) * 5,) * 6


def world(
    rates: ModuleType,
    *,
    multiple: float,
    qualities: tuple[tuple[float, ...], ...] = FLIPPING,
    runs: int = 1,
    degrees: float = 4.0,
    shift: float = 0.0,
) -> object:
    return rates.World(
        qualities=qualities,
        baseline_runs=runs,
        band_degrees=degrees,
        between_spread=shift,
        alarm_multiple=multiple,
    )


def within_sigmas(rate: Any, exact: float) -> bool:
    """Is the measured rate within four standard errors of ``draws`` draws of the true one?"""
    error = math.sqrt(exact * (1 - exact) / rate.draws)
    return bool(abs(rate.value - exact) <= SIGMAS * error)


# ---------------------------------------------------------------------------
# Counted by hand: the tally, the threshold, the interval
# ---------------------------------------------------------------------------


def test_a_tally_of_five_worlds_is_counted_by_hand(rates: ModuleType) -> None:
    found = rates.tally([1, 4, None, 12, None])

    assert [(rate.looks, rate.hits, rate.draws) for rate in found] == [
        (1, 1, 5),
        (10, 2, 5),
        (50, 3, 5),
    ]


def test_a_reading_fires_below_the_baseline_by_more_than_multiple_times_band_times_root(
    rates: ModuleType,
) -> None:
    threshold = rates.alarm_threshold(0.1, 3, 3.0)  # 3 x 0.1 x sqrt(1 + 1/3)

    assert threshold == pytest.approx(0.3 * math.sqrt(4 / 3))
    below, edge, above = 0.5 - threshold - 0.001, 0.5 - threshold + 0.001, 0.5
    assert rates.first_fire([above, above, below], 0.5, threshold) == 3
    assert rates.first_fire([edge, above], 0.5, threshold) is None


def test_the_interval_of_fifty_in_a_hundred_is_the_wilson_one(rates: ModuleType) -> None:
    low, high = rates.Rate(10, 50, 100).interval

    assert (low, high) == pytest.approx((0.4038, 0.5962), abs=1e-3)


def test_the_interval_of_no_hit_in_many_draws_reaches_zero_and_has_the_rule_of_three_upper(
    rates: ModuleType,
) -> None:
    low, high = rates.Rate(10, 0, 40_000).interval

    assert low == 0.0
    assert high == pytest.approx(3.84 / (40_000 + 3.84), rel=1e-2)


def test_a_rate_refuses_hits_beyond_its_draws(rates: ModuleType) -> None:
    with pytest.raises(ValueError):
        rates.Rate(1, 6, 5)


# ---------------------------------------------------------------------------
# Each method on a case whose true rate is known
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["simulation", "resampling"])
def test_a_band_so_wide_nothing_fires_and_so_narrow_everything_does(
    rates: ModuleType, method: str
) -> None:
    wide = rates.estimate(world(rates, multiple=1000.0), seed=1, draws=2000)
    narrow = rates.estimate(world(rates, multiple=-1000.0), seed=1, draws=2000)

    assert [rate.hits for rate in getattr(wide, method).rates] == [0, 0, 0]
    assert [rate.hits for rate in getattr(narrow, method).rates] == [2000] * 3


def test_a_world_with_no_variance_never_fires_by_resampling(rates: ModuleType) -> None:
    found = rates.estimate(world(rates, multiple=0.0, qualities=STILL_HALF), seed=2, draws=500)

    assert [rate.hits for rate in found.resampling.rates] == [0, 0, 0]


def test_simulation_at_a_threshold_of_zero_fires_k_in_k_plus_one_looks_of_a_one_run_baseline(
    rates: ModuleType,
) -> None:
    """With a baseline of one run the baseline and the looks are exchangeable, so the
    baseline is the lowest of the k + 1 with probability 1 / (k + 1)."""
    found = rates.estimate(world(rates, multiple=0.0), seed=3, draws=DRAWS).simulation

    for rate in found.rates:
        assert within_sigmas(rate, rate.looks / (rate.looks + 1))


def test_simulation_with_an_exact_band_fires_at_the_gaussian_rate_whatever_the_baseline_runs(
    rates: ModuleType,
) -> None:
    """A reading less the mean of 4 has variance 1 + 1/4, and the threshold is scaled by that
    root: one look fires with probability Phi(-1) = 0.158655 once the band is all but exact."""
    exact = world(rates, multiple=1.0, runs=4, degrees=1e8)
    found = rates.estimate(exact, seed=6, draws=DRAWS).simulation

    assert within_sigmas(found.rate(1), 0.158655)


def test_resampling_one_question_of_scores_0_and_1_in_two_repeats_fires_as_counted_by_hand(
    rates: ModuleType,
) -> None:
    """The baseline is 0, 1/2 or 1 with probabilities 1/4, 1/2, 1/4 and a look reads 0 or 1
    alike; at a threshold of zero it fires on a 0 below a baseline above 0: 3/4 x (1 - 2^-k)."""
    one = world(rates, multiple=0.0, qualities=((0.0, 1.0),), degrees=1.0)
    found = rates.estimate(one, seed=4, draws=DRAWS).resampling

    for rate in found.rates:
        assert within_sigmas(rate, 0.75 * (1 - 0.5**rate.looks))


def test_a_shift_between_sessions_raises_the_resampled_rate_and_not_the_simulated_one(
    rates: ModuleType,
) -> None:
    plain = rates.estimate(world(rates, multiple=3.0, qualities=FLIPPING), seed=5, draws=4000)
    shifted = rates.estimate(
        world(rates, multiple=3.0, qualities=FLIPPING, shift=0.5), seed=5, draws=4000
    )

    assert shifted.resampling.rate(50).hits > plain.resampling.rate(50).hits
    assert shifted.simulation == plain.simulation


# ---------------------------------------------------------------------------
# The band the resampling adopts is the adoption's own
# ---------------------------------------------------------------------------


def recorded_matrix(records: list[Any]) -> tuple[tuple[float, ...], ...]:
    """The quality matrix of two sessions as the script pools it: a row per question by id."""
    pooled = stats.pool_repeats(
        [
            stats.RepeatScores(
                scalars=record.scalars,
                qualities=tuple(
                    tuple(score.quality for score in row.scores)
                    for row in sorted(record.per_question, key=lambda row: row.id)
                ),
            )
            for record in records
        ]
    )
    return pooled.qualities


@pytest.mark.parametrize("records", [quiet, in_step], ids=["passed-check", "failed-check"])
def test_the_band_and_baseline_of_a_resample_are_what_summarize_gives_at_weight_one(
    rates: ModuleType, records: Callable[[], list[Any]]
) -> None:
    """Fast variances stand in for `summarize`'s exact ones; they must give its answer,
    the independence check's choice of spread included."""
    one = world(rates, multiple=3.0, qualities=recorded_matrix(records()), runs=10)
    recorded = rates._recorded(one)
    rng = random.Random(9)
    drawn = [[rng.choices(row, k=recorded.repeats) for row in recorded.varying] for _ in range(25)]
    still = [(0.5,) * recorded.repeats] * (recorded.questions - len(recorded.varying))

    for rows in drawn:
        columns = list(zip(*rows, *still, strict=True))
        summary = stats.summarize(
            stats.RepeatScores(
                scalars=tuple(math.fsum(column) / recorded.questions for column in columns),
                qualities=tuple(tuple(row) for row in (*rows, *still)),
            ),
            weight=1.0,
        )

        band, baseline = rates._adopted(recorded, rows)

        assert band == pytest.approx(summary.spread, rel=1e-9, abs=1e-12)
        assert baseline == pytest.approx(summary.mean_scalar, rel=1e-9)


# ---------------------------------------------------------------------------
# The seed
# ---------------------------------------------------------------------------


def test_one_seed_gives_each_method_its_own_seed_and_reproduces_both(rates: ModuleType) -> None:
    one = world(rates, multiple=3.0)

    first = rates.estimate(one, seed=11, draws=300)
    second = rates.estimate(one, seed=11, draws=300)
    other = rates.estimate(one, seed=12, draws=300)

    assert first == second
    assert first.simulation.seed != first.resampling.seed
    assert first.simulation.seed == rates.derive_seed(11, rates.Method.SIMULATION)
    assert (first.simulation.seed, first.resampling.seed) != (
        other.simulation.seed,
        other.resampling.seed,
    )
    assert first.simulation != other.simulation


def test_the_default_is_forty_thousand_worlds_and_the_looks_are_one_ten_and_fifty(
    rates: ModuleType,
) -> None:
    assert rates.DEFAULT_DRAWS == 40_000
    assert rates.LOOK_COUNTS == (1, 10, 50)


# ---------------------------------------------------------------------------
# The rule that picks the honest figure
# ---------------------------------------------------------------------------


def run_of(rates: ModuleType, method: object, hits_at_ten: int, draws: int = 1000) -> object:
    return rates.MethodRun(
        method,
        1,
        tuple(rates.Rate(k, hits_at_ten, draws) for k in (1, 10, 50)),
    )


def verdict(
    rates: ModuleType, simulated: int, resampled: int, draws: int = 1000
) -> tuple[str, str, bool]:
    sim = run_of(rates, rates.Method.SIMULATION, simulated, draws)
    res = run_of(rates, rates.Method.RESAMPLING, resampled, draws)
    stood, other, differ = rates.honest(sim, res)
    return stood.method.value, other.method.value, differ


def test_at_exactly_one_and_a_half_times_the_simulated_figure_stands(rates: ModuleType) -> None:
    assert verdict(rates, 2, 3, draws=8) == ("simulation", "resampling", False)
    assert verdict(rates, 3, 2, draws=8) == ("simulation", "resampling", False)


def test_beyond_one_and_a_half_times_the_larger_stands_whichever_it_is(rates: ModuleType) -> None:
    assert verdict(rates, 250, 376) == ("resampling", "simulation", True)
    assert verdict(rates, 376, 250) == ("simulation", "resampling", True)


def test_zero_against_above_zero_is_a_disagreement_in_both_directions(rates: ModuleType) -> None:
    assert verdict(rates, 0, 1) == ("resampling", "simulation", True)
    assert verdict(rates, 1, 0) == ("simulation", "resampling", True)
    assert verdict(rates, 0, 0) == ("simulation", "resampling", False)


def test_the_canarys_size_over_the_eligible_records_is_the_share_it_reaches(
    rates: ModuleType,
) -> None:
    assert rates.damage_reach(42, 1000) == pytest.approx(0.042)
    assert rates.damage_reach(42, 10) == 1.0


# ---------------------------------------------------------------------------
# The section as printed
# ---------------------------------------------------------------------------


def section(rates: ModuleType, eligible: int | None = None) -> str:
    found = rates.estimate(world(rates, multiple=3.0, shift=0.01), seed=7, draws=300)
    return str(rates.render(found, size=QUESTIONS, eligible=eligible))


def test_the_section_prints_each_method_with_its_seed_draws_interval_and_its_limits(
    rates: ModuleType,
) -> None:
    text = section(rates, eligible=1000)
    found = rates.estimate(world(rates, multiple=3.0, shift=0.01), seed=7, draws=300)

    assert f"simulation (seed {found.simulation.seed}, 300 draws)" in text
    assert f"resampling (seed {found.resampling.seed}, 300 draws)" in text
    assert len(re.findall(r"\(\d+\.\d\d% to \d+\.\d\d%\)", text)) == 6
    assert "one look: 0.13%" in text
    assert "cannot produce a flip never seen in the recorded repeats" in text
    assert "assumes" in text and "disagree" in text
    assert "42 questions / 1000 eligible records" in text and "4.20%" in text
    assert "honest figure at 10 looks" in text


def test_the_damage_share_is_not_computed_without_the_number_of_eligible_records(
    rates: ModuleType,
) -> None:
    assert "not computed (give --eligible-records)" in section(rates)


# ---------------------------------------------------------------------------
# In the script's report
# ---------------------------------------------------------------------------


def test_the_script_prints_the_section_last_under_the_seed_it_was_given(
    numbers: ModuleType, rates: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, quiet())

    assert (
        numbers.main(["--seed", "5", "--draws", FEW, "--eligible-records", "500", str(folder)]) == 0
    )
    out = capsys.readouterr().out

    assert out.index("bootstrap seed: 5") < out.index("false alarms on an unchanged wiki")
    assert f"simulation (seed {rates.derive_seed(5, rates.Method.SIMULATION)}, {FEW} draws)" in out
    assert f"resampling (seed {rates.derive_seed(5, rates.Method.RESAMPLING)}, {FEW} draws)" in out
    assert "42 questions / 500 eligible records" in out
    assert out.rstrip().splitlines()[-1].startswith("damage confined to one record")


def test_the_same_seed_gives_the_same_text_and_another_seed_another_one(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, quiet())

    def run(seed: str) -> str:
        assert numbers.main(["--seed", seed, "--draws", FEW, str(folder)]) == 0
        return capsys.readouterr().out

    assert run("5") == run("5")
    assert run("5") != run("6")


def test_a_wiki_whose_adoption_would_not_stand_gets_no_rates_and_the_reason(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, flat())

    assert numbers.main(["--draws", FEW, str(folder)]) == 0

    assert "false-alarm rates: not made (the spread is zero)" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--draws", "--eligible-records"])
def test_a_count_that_is_not_a_positive_whole_number_is_a_usage_failure(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    folder = write_vault(tmp_path, quiet())

    with pytest.raises(SystemExit) as stopped:
        numbers.main([flag, "0", str(folder)])

    assert stopped.value.code == 2
    assert capsys.readouterr().out == ""


def test_no_question_id_digest_or_planted_text_reaches_the_section(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = plant(tmp_path)

    assert numbers.main(["--draws", FEW, "--eligible-records", "900", str(folder)]) == 0
    out, err = capsys.readouterr()
    rates_section = out[out.index("false alarms on an unchanged wiki") :]

    for stream in (rates_section, err):
        for planted in (MARKER_QUESTION, "Zanzibar", MARKER_ID, MARKER_DIGEST, "canary-"):
            assert planted not in stream
        assert FIRST_ID not in stream and SECOND_ID not in stream
        assert TOPIC not in stream
        assert not re.search(r"(?=[0-9a-f]*[a-f])[0-9a-f]{64}", stream)
