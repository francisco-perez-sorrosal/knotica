"""The false-alarm rates of the canary's alarm, by simulation and by resampling.

Each method is tested on a case whose true rate is known: a band so wide nothing fires, a
band so narrow everything does, and one case computed by hand in between. The rest pins the
rules around them (the seed, the tally, the interval, the rule that picks the honest figure)
and that the section the script prints holds aggregates only.
"""

from __future__ import annotations

import importlib.util
import math
import platform
import random
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import test_adopt_canary_band as adoption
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
from knotica.core.errors import KnoticaError

RATES_PATH = SCRIPT_PATH.with_name("canary_holdout_rates.py")
DRAWS = 20_000
FEW = "200"
SIGMAS = 4.0
INTERPRETER = "CPython 3.99.1"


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


ZERO_ONE = ((0.0, 1.0, 0.0, 1.0, 1.0),)


def test_resampling_one_question_of_scores_0_and_1_in_five_repeats_fires_as_counted_by_hand(
    rates: ModuleType,
) -> None:
    """A resample of five repeats from three 1s and two 0s is all alike with probability
    0.6^5 + 0.4^5: then the pooled spread is zero, the adoption puts no band into use and the
    world fires at no look. Otherwise the baseline is above 0 and, at a multiple of zero, a
    look fires on a 0 (probability 0.4 each), so a world fires within k looks with
    probability (1 - 0.6^5 - 0.4^5) x (1 - 0.6^k)."""
    none = 0.6**5 + 0.4**5
    one = world(rates, multiple=0.0, qualities=ZERO_ONE, degrees=4.0)
    found = rates.estimate(one, seed=4, draws=DRAWS).resampling

    for rate in found.rates:
        assert within_sigmas(rate, (1 - none) * (1 - 0.6**rate.looks))
    assert within_share(found.no_band, DRAWS, none)


def within_share(count: int, draws: int, exact: float) -> bool:
    """Is ``count`` of ``draws`` worlds within four standard errors of the exact share?"""
    return bool(abs(count / draws - exact) <= SIGMAS * math.sqrt(exact * (1 - exact) / draws))


# ---------------------------------------------------------------------------
# A world the adoption would not put a band into use for fires at no look
# ---------------------------------------------------------------------------

#: One of 42 questions scores 0 once in ten repeats and 1 in the nine others; the rest never move.
ONE_FLIP = ((1.0,) * 9 + (0.0,),) + ((1.0,) * 10,) * 41
MULTIPLE = 3.0


def fires_with(zeros: int) -> bool:
    """Whether a look that draws the flipping question's 0 fires in a world whose resample of
    that question holds ``zeros`` zeros in ten repeats, by the alarm's arithmetic.

    The baseline is the mean of the ten scalars, 1 - zeros / (42 x 10). The question's sample
    variance is zeros x (10 - zeros) / (10 x 9), the band that root over 42 questions, and a
    one-run reading that drew its 0 is 1 - 1/42. It fires when it falls below the baseline by
    more than MULTIPLE x band x sqrt(1 + 1/10)."""
    baseline = 1 - zeros / 420
    band = math.sqrt(zeros * (10 - zeros) / 90) / 42
    return (1 - 1 / 42) < baseline - MULTIPLE * band * math.sqrt(1 + 1 / 10)


def test_a_resample_with_a_zero_the_adoption_refuses_and_none_that_it_takes_can_fire(
    rates: ModuleType,
) -> None:
    """With 1 to 9 zeros the baseline's loss is under the threshold whatever the look draws
    (checked here for each count), and with none or ten every repeat is alike, the pooled
    spread is zero and no band is put into use: so no world fires at any number of looks."""
    assert [zeros for zeros in range(1, 10) if fires_with(zeros)] == []

    found = rates.estimate(
        world(rates, multiple=MULTIPLE, qualities=ONE_FLIP, runs=10, degrees=9.0),
        seed=20261214,
        draws=DRAWS,
    ).resampling

    assert [rate.hits for rate in found.rates] == [0, 0, 0]


def test_the_worlds_with_no_band_are_counted_and_are_the_ones_whose_repeats_are_all_alike(
    rates: ModuleType,
) -> None:
    """The flipping question is constant in a resample with probability 0.9^10 + 0.1^10."""
    share = 0.9**10 + 0.1**10

    found = rates.estimate(
        world(rates, multiple=MULTIPLE, qualities=ONE_FLIP, runs=10, degrees=9.0),
        seed=20261214,
        draws=DRAWS,
    )

    assert within_share(found.resampling.no_band, DRAWS, share)
    assert found.simulation.no_band == 0


def test_fewer_repeats_than_a_band_rests_on_leave_no_world_a_band(rates: ModuleType) -> None:
    few = world(rates, multiple=-1000.0, qualities=((0.0, 1.0, 0.0),), degrees=2.0)

    found = rates.estimate(few, seed=1, draws=400).resampling

    assert found.no_band == 400
    assert [rate.hits for rate in found.rates] == [0, 0, 0]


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
    return str(rates.render(found, size=QUESTIONS, eligible=eligible, interpreter=INTERPRETER))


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


def test_the_section_names_the_interpreter_and_says_why_a_figure_needs_it(
    rates: ModuleType,
) -> None:
    text = section(rates)

    assert f"drawn on {INTERPRETER}" in text
    assert "gauss, gammavariate and choices" in text
    assert "does not promise equal across versions" in text
    assert "reproducible on the interpreter named" in text


def test_the_section_says_how_many_worlds_had_no_band_and_that_the_rates_are_over_all(
    rates: ModuleType,
) -> None:
    one = world(rates, multiple=MULTIPLE, qualities=ONE_FLIP, runs=10, degrees=9.0)
    found = rates.estimate(one, seed=3, draws=300)

    text = rates.render(found, size=42, eligible=None, interpreter=INTERPRETER)

    no_band = found.resampling.no_band
    assert no_band > 0
    assert (
        f"resampling: {no_band} of 300 worlds had no band (the adoption refuses a spread of zero"
        in text
    )
    assert "fire at no look and count in every rate above" in text


def test_the_script_names_the_interpreter_it_drew_on(
    numbers: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = write_vault(tmp_path, quiet())

    assert numbers.main(["--seed", "5", "--draws", FEW, str(folder)]) == 0

    assert f"drawn on {platform.python_implementation()} {platform.python_version()}" in (
        capsys.readouterr().out
    )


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


# ---------------------------------------------------------------------------
# What the adoption would do with a resample is what the script does with it
# ---------------------------------------------------------------------------


BOTH = (adoption.FIRST_ID, adoption.SECOND_ID)


def adoption_stands(vault: Path, rows: tuple[tuple[float, ...], ...], ids: tuple[str, ...]) -> bool:
    """Whether the real adoption puts the measurements of ``rows`` into use."""
    adoption.build_world(vault, rows)
    try:
        adoption.adopt(vault, ids=ids)
    except KnoticaError:
        return False
    return True


def script_adopts(rates: ModuleType, rows: tuple[tuple[float, ...], ...]) -> bool:
    one = world(rates, multiple=MULTIPLE, qualities=rows)
    recorded = rates._recorded(one)
    return bool(rates._adopted(recorded, [list(row) for row in recorded.varying]) is not None)


@pytest.mark.parametrize(
    ("rows", "ids"),
    [
        (adoption.STEADY, BOTH),
        (((1.0,) * 5, (0.5,) * 5, (0.8,) * 5), BOTH),
        (adoption.STEADY, (adoption.FIRST_ID,)),
    ],
    ids=["a-spread", "no-spread", "three-repeats"],
)
def test_a_resample_gets_a_band_exactly_when_the_real_adoption_would_put_one_into_use(
    rates: ModuleType,
    template_vault: Path,
    rows: tuple[tuple[float, ...], ...],
    ids: tuple[str, ...],
) -> None:
    """The refusal's two conditions live inline in the adoption (no function to call): the
    script restates them, and this holds the restatement to the adoption's own behaviour."""
    kept = tuple(row[:3] for row in rows) if len(ids) == 1 else rows

    assert script_adopts(rates, kept) is adoption_stands(template_vault, rows, ids)


# ---------------------------------------------------------------------------
# One figure pinned, so a change of interpreter is seen as one
# ---------------------------------------------------------------------------


def test_the_resampled_rate_and_no_band_count_at_a_fixed_seed_are_these_numbers(
    rates: ModuleType,
) -> None:
    """Drawn on CPython 3.13.1 (`gauss` and `choices` are not promised equal across versions).
    If another interpreter moves these two literals, that is the drift this test is here to
    show, not a defect: re-draw on it, state its version in this comment, and replace them,
    after checking that the hand-counted cases above still pass there (they hold on any)."""
    shifted = world(rates, multiple=0.0, qualities=ZERO_ONE, shift=0.2, degrees=4.0)

    found = rates.estimate(shifted, seed=8, draws=2000).resampling

    assert (found.rate(10).hits, found.no_band) == (1802, 189)
