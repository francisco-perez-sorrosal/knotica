"""Behavior of ``knotica.core.noise_stats``: the statistics of a repeat measurement.

Every estimator is checked against a case small enough to work by hand, the
independence check on both sides of its limit, and the exact chi-square quantile
against its published values.
"""

import ast
import math
import random
import sys
from pathlib import Path

import pytest

import knotica.core.noise_stats as noise_stats
from knotica.core.noise_stats import (
    IndependenceCheck,
    RepeatScores,
    accuracy_flip_rate,
    answer_change_rate,
    bootstrap_pooled_spreads,
    chi_square_quantile,
    citation_flip_rate,
    effective_degrees_of_freedom,
    flip_rate,
    independence_check,
    independence_limit,
    mean_scalar,
    pool_repeats,
    pooled_spread,
    regrade_flip_rate,
    select_spread,
    spread_of_runs,
    summarize,
    topic_flip_rate,
    variance_shares,
)

# One steady question and one that moves by 0.2 either way: its sample variance is
# 0.08 / 2 = 0.04, so the pooled spread is 0.85 * sqrt(0.04) / 2 questions = 0.085.
STEADY_AND_MOVING = ((1.0, 1.0, 1.0), (0.5, 0.7, 0.9))
THREE_SCALARS = (0.9, 0.95, 1.0)


def test_the_independence_limit_is_the_published_factor_at_five_and_ten_repeats() -> None:
    assert independence_limit(5) == pytest.approx(1.540, abs=5e-4)
    assert independence_limit(10) == pytest.approx(1.371, abs=5e-4)


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [(1, 3.841459), (4, 9.487729), (9, 16.918978), (30, 43.772972)],
)
def test_the_chi_square_95th_percentile_matches_the_tables_to_six_digits(
    degrees: int, expected: float
) -> None:
    assert chi_square_quantile(0.95, degrees) == pytest.approx(expected, rel=1e-6)


def test_a_chi_square_quantile_outside_its_domain_is_refused() -> None:
    with pytest.raises(ValueError):
        chi_square_quantile(1.0, 4)
    with pytest.raises(ValueError):
        chi_square_quantile(0.95, 0)


def test_the_mean_scalar_is_the_plain_mean_of_the_repeats() -> None:
    assert mean_scalar(THREE_SCALARS) == pytest.approx(0.95)


def test_the_pooled_spread_is_the_weighted_root_of_summed_question_variances() -> None:
    assert pooled_spread(STEADY_AND_MOVING) == pytest.approx(0.085)


# The first four are values whose mean, summed and divided in floating point, lands one
# unit in the last place off the value itself: centring on that mean makes identical
# repeats look spread. The last two are exact in binary and never did.
IDENTICAL_VALUES = (0.11, 0.21, 0.42, 0.81, 0.5, 1.0)


@pytest.mark.parametrize("repeats", [5, 10])
@pytest.mark.parametrize("value", IDENTICAL_VALUES)
def test_identical_repeats_have_a_spread_of_exactly_zero(value: float, repeats: int) -> None:
    assert spread_of_runs((value,) * repeats) == 0.0
    assert pooled_spread(((value,) * repeats, (value,) * repeats)) == 0.0


def test_the_spread_of_runs_divides_by_one_less_than_the_repeats() -> None:
    assert spread_of_runs(THREE_SCALARS) == pytest.approx(0.05)


def test_the_effective_degrees_of_freedom_follow_welch_satterthwaite() -> None:
    # Two questions of variance 0.04 at K = 3: (0.08)^2 / ((2 * 0.04^2) / 2) = 4.
    two_movers = ((0.5, 0.7, 0.9), (0.1, 0.3, 0.5))
    assert effective_degrees_of_freedom(two_movers) == pytest.approx(4.0)
    assert effective_degrees_of_freedom(((1.0, 1.0, 1.0),)) == 0.0


def test_the_check_passes_up_to_its_limit_and_fails_beyond_it() -> None:
    pooled = 0.01
    limit = independence_limit(5)
    assert independence_check(pooled, pooled * limit * 0.999, 5) is IndependenceCheck.PASSED
    assert independence_check(pooled, pooled * limit * 1.001, 5) is IndependenceCheck.FAILED


def test_a_runs_spread_above_a_pooled_spread_of_zero_fails_the_check() -> None:
    assert independence_check(0.0, 0.001, 5) is IndependenceCheck.FAILED
    assert independence_check(0.0, 0.0, 5) is IndependenceCheck.PASSED


def test_the_selected_spread_is_the_pooled_one_unless_the_check_failed() -> None:
    assert select_spread(IndependenceCheck.PASSED, 0.01, 0.02) == 0.01
    assert select_spread(IndependenceCheck.FAILED, 0.01, 0.02) == 0.02


def test_a_summary_reports_the_five_numbers_and_falls_back_on_a_shared_shock() -> None:
    steady = summarize(RepeatScores(THREE_SCALARS, STEADY_AND_MOVING))
    assert steady.mean_scalar == pytest.approx(0.95)
    assert steady.pooled_spread == pytest.approx(0.085)
    assert steady.spread_of_runs == pytest.approx(0.05)
    assert steady.independence_check is IndependenceCheck.PASSED
    assert steady.spread == steady.pooled_spread

    shocked = summarize(RepeatScores((0.5, 0.9, 0.95), STEADY_AND_MOVING))
    assert shocked.independence_check is IndependenceCheck.FAILED
    assert shocked.spread == shocked.spread_of_runs


def test_pair_rates_count_a_share_of_the_pairs_of_repeats() -> None:
    answers = ("a", "a", "b")
    grades = (1.0, 0.5, 0.5)
    assert flip_rate(grades) == pytest.approx(2 / 3)
    assert accuracy_flip_rate(grades) == pytest.approx(2 / 3)
    assert citation_flip_rate((1.0, 1.0, 0.0)) == pytest.approx(2 / 3)
    assert answer_change_rate(answers) == pytest.approx(2 / 3)
    # Only the first pair has the same text and a different grade.
    assert regrade_flip_rate(answers, grades) == pytest.approx(1 / 3)


def test_a_move_of_under_one_millionth_is_not_a_flip() -> None:
    assert flip_rate((0.5, 0.5 + 5e-7, 0.5)) == 0.0
    assert flip_rate((0.5, 0.5 + 2e-6)) == 1.0


def test_variance_shares_sum_to_one_and_are_null_when_nothing_moved() -> None:
    rows = ((1.0, 1.0, 1.0), (0.5, 0.7, 0.9), (0.1, 0.3, 0.5))
    shares = variance_shares(rows)
    assert shares == [pytest.approx(0.0), pytest.approx(0.5), pytest.approx(0.5)]
    assert variance_shares(((1.0, 1.0), (0.2, 0.2))) == [None, None]


def test_the_topic_flip_rate_is_the_mean_of_the_questions_rates() -> None:
    assert topic_flip_rate((0.0, 1 / 3, 2 / 3)) == pytest.approx(1 / 3)


def test_the_bootstrap_repeats_exactly_under_one_seed_and_differs_under_another() -> None:
    rows = tuple((0.1 * i, 0.1 * i + 0.05 * (i % 3), 0.1 * i - 0.02) for i in range(1, 9))
    first = bootstrap_pooled_spreads(rows, random.Random(7), resamples=50)
    again = bootstrap_pooled_spreads(rows, random.Random(7), resamples=50)
    other = bootstrap_pooled_spreads(rows, random.Random(8), resamples=50)
    assert first == again
    assert first != other
    assert len(first) == 50


def test_the_bootstrap_of_identical_questions_resamples_to_the_pooled_spread_at_any_size() -> None:
    rows = ((0.5, 0.7, 0.9),) * 6
    whole = bootstrap_pooled_spreads(rows, random.Random(1), resamples=5)
    assert whole == [pytest.approx(pooled_spread(rows))] * 5
    # Twenty questions of variance 0.04: 0.85 * sqrt(20 * 0.04) / 20.
    smaller = bootstrap_pooled_spreads(rows, random.Random(1), resamples=5, sample_size=20)
    assert smaller == [pytest.approx(0.85 * (20 * 0.04) ** 0.5 / 20)] * 5


def test_pooling_measurements_equals_one_measurement_of_the_concatenated_repeats() -> None:
    first = RepeatScores((0.9, 0.95), ((0.5, 0.7), (1.0, 0.8)))
    second = RepeatScores((1.0, 0.92, 0.97), ((0.9, 0.6, 0.8), (0.9, 1.0, 0.7)))
    whole = RepeatScores(
        (0.9, 0.95, 1.0, 0.92, 0.97),
        ((0.5, 0.7, 0.9, 0.6, 0.8), (1.0, 0.8, 0.9, 1.0, 0.7)),
    )
    assert pool_repeats([first, second]) == whole
    assert summarize(pool_repeats([first, second])) == summarize(whole)


def test_pooling_refuses_measurements_of_different_questions_or_none_at_all() -> None:
    one_question = RepeatScores((0.9, 0.95), ((0.5, 0.7),))
    two_questions = RepeatScores((0.9, 0.95), ((0.5, 0.7), (1.0, 0.8)))
    with pytest.raises(ValueError):
        pool_repeats([one_question, two_questions])
    with pytest.raises(ValueError):
        pool_repeats([])


def test_scores_with_a_missing_repeat_or_a_single_repeat_are_refused() -> None:
    with pytest.raises(ValueError):
        RepeatScores((0.9, 0.95), ((0.5, 0.7), (1.0,)))
    with pytest.raises(ValueError):
        RepeatScores((0.9,), ((0.5,),))
    with pytest.raises(ValueError):
        RepeatScores((0.9, 0.95), ())


def test_the_quality_weight_is_the_complement_of_the_scalars_lint_weight() -> None:
    from knotica.evals.scalar import W_LINT

    assert noise_stats.QUALITY_WEIGHT == pytest.approx(1.0 - W_LINT)


def test_the_module_imports_nothing_outside_the_standard_library() -> None:
    tree = ast.parse(Path(noise_stats.__file__).read_text())
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}


# --- the weight of quality in the spread --------------------------------------------

# Three questions over five repeats. Each question's sum of squared deviations from its
# own mean, worked by hand: 0.052, 0.028 and 0.032; divided by 4 they are the sample
# variances 0.013, 0.007 and 0.008, which add up to 0.028.
THREE_BY_FIVE = (
    (0.9, 0.8, 1.0, 0.7, 0.9),
    (0.5, 0.6, 0.4, 0.6, 0.5),
    (1.0, 1.0, 0.8, 1.0, 0.9),
)
FIVE_SCALARS = (0.84, 0.80, 0.85, 0.78, 0.83)
SUMMED_VARIANCES = 0.052 / 4 + 0.028 / 4 + 0.032 / 4

# What the functions returned before they took a weight, to the last digit.
PINNED_POOLED_SPREAD = 0.047410734836930944
PINNED_SPREAD_OF_RUNS = 0.029154759474226473
PINNED_SEEDED_BOOTSTRAP = [
    0.051470056019657366,
    0.046556417387939114,
    0.051470056019657366,
    0.051470056019657366,
]


def test_the_default_weight_leaves_every_statistic_as_it_was() -> None:
    summary = summarize(RepeatScores(FIVE_SCALARS, THREE_BY_FIVE))

    assert summary.pooled_spread == PINNED_POOLED_SPREAD
    assert summary.spread_of_runs == PINNED_SPREAD_OF_RUNS
    assert summary.spread == PINNED_POOLED_SPREAD
    assert summary.mean_scalar == pytest.approx(0.82)
    assert pooled_spread(THREE_BY_FIVE) == PINNED_POOLED_SPREAD
    assert bootstrap_pooled_spreads(THREE_BY_FIVE, random.Random(7), resamples=4) == (
        PINNED_SEEDED_BOOTSTRAP
    )


def test_an_explicit_weight_of_the_scalars_quality_share_equals_the_default() -> None:
    weight = noise_stats.QUALITY_WEIGHT

    assert pooled_spread(THREE_BY_FIVE, weight=weight) == pooled_spread(THREE_BY_FIVE)
    assert summarize(RepeatScores(FIVE_SCALARS, THREE_BY_FIVE), weight=weight) == summarize(
        RepeatScores(FIVE_SCALARS, THREE_BY_FIVE)
    )
    assert bootstrap_pooled_spreads(
        THREE_BY_FIVE, random.Random(7), resamples=4, weight=weight
    ) == bootstrap_pooled_spreads(THREE_BY_FIVE, random.Random(7), resamples=4)


def test_a_spread_at_weight_one_is_the_root_of_the_summed_variances_over_the_questions() -> None:
    expected = math.sqrt(SUMMED_VARIANCES) / 3

    assert pooled_spread(THREE_BY_FIVE, weight=1.0) == pytest.approx(expected, rel=1e-12)
    assert summarize(RepeatScores(FIVE_SCALARS, THREE_BY_FIVE), weight=1.0).pooled_spread == (
        pytest.approx(expected, rel=1e-12)
    )


def test_a_weight_moves_the_pooled_spread_only_and_not_the_spread_of_runs() -> None:
    scores = RepeatScores(FIVE_SCALARS, THREE_BY_FIVE)

    assert summarize(scores, weight=1.0).spread_of_runs == summarize(scores).spread_of_runs
    assert summarize(scores, weight=1.0).spread == pytest.approx(
        summarize(scores).spread / noise_stats.QUALITY_WEIGHT, rel=1e-12
    )


def test_the_seeded_bootstrap_at_weight_one_is_the_default_draws_scaled_by_the_weight() -> None:
    default = bootstrap_pooled_spreads(THREE_BY_FIVE, random.Random(7), resamples=50)
    at_one = bootstrap_pooled_spreads(THREE_BY_FIVE, random.Random(7), resamples=50, weight=1.0)

    assert at_one == pytest.approx([d / noise_stats.QUALITY_WEIGHT for d in default], rel=1e-12)
