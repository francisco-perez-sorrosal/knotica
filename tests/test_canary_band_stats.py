"""Behavior of ``knotica.core.canary_band_stats``: the upper bound of the canary's band.

Every expected value is worked out here by hand, with the arithmetic written beside
it, and never by calling the function under test or a library that implements the
same rule. The seed is a SHA-256 digest read off ``shasum`` for a string written out
in the test; the chi-square factors come from the published table of the 5th
percentile (3.3251 at 9 degrees of freedom, 0.7107 at 4); the pins on the generator
are literals, so a generator that draws differently fails by value.
"""

import ast
import random
import sys
from pathlib import Path

import pytest

import knotica.core.canary_band_stats as canary_band_stats
from knotica.core.canary_band_stats import (
    BOUND_FRACTION,
    bootstrap_seed,
    chi_square_bound,
    percentile,
    spread_upper,
)
from knotica.core.noise_stats import IndependenceCheck, bootstrap_pooled_spreads

# SHA-256 of the text "canary-m-001\ncanary-m-002" (no trailing newline): the two ids
# sorted and joined by one newline, as ``printf 'canary-m-001\ncanary-m-002' | shasum -a 256``.
DIGEST_OF_TWO_IDS = "935e8a2d2c8f2dae4acadccf92147fa4f75d1c7a5bb348eeded9c207deb87b54"
TWO_IDS = ("canary-m-001", "canary-m-002")

# Read off the generator seeded with that digest as one integer, once, on Python 3.13:
# ``random()`` is the one method the standard library promises stable across versions;
# ``choices`` is what the bootstrap draws with, built on ``random()`` but not promised.
FIRST_RANDOM_VALUES = [0.41769859127360087, 0.39641333389152156, 0.4007258178410654]
FIRST_CHOICES_OF_TEN = [4, 3, 4, 6, 4]

# Table values of chi-square's 5th percentile, and the factor each gives to four figures.
# K = 10 repeats, 9 degrees: sqrt(9 / 3.3251) = sqrt(2.70669) = 1.6452
# K = 5 repeats, 4 degrees:  sqrt(4 / 0.7107) = sqrt(5.62826) = 2.3724
FACTOR_AT_TEN_REPEATS = 1.6452
FACTOR_AT_FIVE_REPEATS = 2.3724
FACTOR_TOLERANCE = 1e-4


def test_the_seed_is_the_sha256_of_the_sorted_ids_joined_by_newlines_read_as_one_hex_integer() -> (
    None
):
    assert bootstrap_seed(TWO_IDS) == int(DIGEST_OF_TWO_IDS, 16)


def test_the_seed_is_the_same_whatever_order_the_ids_are_given_in() -> None:
    assert bootstrap_seed(reversed(TWO_IDS)) == bootstrap_seed(TWO_IDS)


def test_two_different_sets_of_ids_give_two_different_seeds() -> None:
    assert bootstrap_seed(("canary-m-001", "canary-m-003")) != bootstrap_seed(TWO_IDS)


def test_a_seed_with_no_id_is_refused_rather_than_made_constant() -> None:
    with pytest.raises(ValueError, match="at least one"):
        bootstrap_seed(())


def test_the_generator_seeded_from_the_ids_draws_the_pinned_values_by_value() -> None:
    generator = random.Random(bootstrap_seed(TWO_IDS))
    assert [generator.random() for _ in FIRST_RANDOM_VALUES] == FIRST_RANDOM_VALUES
    drawn = random.Random(bootstrap_seed(TWO_IDS)).choices(range(10), k=5)
    assert drawn == FIRST_CHOICES_OF_TEN


def test_the_bound_fraction_is_the_95th_percentile() -> None:
    assert BOUND_FRACTION == 0.95


def test_the_percentile_interpolates_between_the_two_nearest_ranks() -> None:
    draws = [10.0, 20.0, 30.0, 40.0]
    # 0.95: position 0.95 * (4 - 1) = 2.85, between ranks 2 (30) and 3 (40):
    # 30 + (40 - 30) * 0.85 = 38.5
    assert percentile(draws, 0.95) == pytest.approx(38.5)
    # 0.05: position 0.05 * 3 = 0.15, between ranks 0 (10) and 1 (20):
    # 10 + (20 - 10) * 0.15 = 11.5
    assert percentile(draws, 0.05) == pytest.approx(11.5)


def test_the_percentile_reads_the_draws_in_ascending_order_whatever_order_they_come_in() -> None:
    # sorted: 10, 20, 30, 40; the same position 2.85 as above gives 38.5
    assert percentile([30.0, 10.0, 40.0, 20.0], 0.95) == pytest.approx(38.5)


def test_the_percentile_lands_on_a_rank_when_the_position_is_whole() -> None:
    # 0.5 of 5 draws: position 0.5 * 4 = 2, exactly rank 2 of 1, 2, 3, 4, 5, which is 3
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.5) == 3.0
    # fractions 0 and 1 are the smallest and the largest draw
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.0) == 1.0
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 1.0) == 5.0


def test_the_percentile_of_one_draw_is_that_draw() -> None:
    # position 0.95 * (1 - 1) = 0: rank 0 both below and above
    assert percentile([0.07], 0.95) == 0.07


def test_the_percentile_of_equal_draws_is_that_value() -> None:
    # 3 + (3 - 3) * anything = 3
    assert percentile([0.3, 0.3, 0.3], 0.95) == pytest.approx(0.3)


def test_the_percentile_of_no_draw_or_of_a_fraction_outside_0_to_1_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one"):
        percentile([], 0.95)
    with pytest.raises(ValueError, match="between 0 and 1"):
        percentile([1.0, 2.0], 1.5)
    with pytest.raises(ValueError, match="between 0 and 1"):
        percentile([1.0, 2.0], -0.1)


def test_the_chi_square_bound_at_ten_repeats_is_the_spread_of_runs_times_1_6452() -> None:
    # 0.02 * sqrt(9 / 3.3251) = 0.02 * 1.6452 = 0.032904
    assert chi_square_bound(0.02, 10) == pytest.approx(0.032904, abs=FACTOR_TOLERANCE * 0.02)
    assert chi_square_bound(1.0, 10) == pytest.approx(FACTOR_AT_TEN_REPEATS, abs=FACTOR_TOLERANCE)


def test_the_chi_square_bound_at_five_repeats_is_the_spread_of_runs_times_2_3724() -> None:
    # 0.05 * sqrt(4 / 0.7107) = 0.05 * 2.3724 = 0.11862
    assert chi_square_bound(0.05, 5) == pytest.approx(0.11862, abs=FACTOR_TOLERANCE * 0.05)
    assert chi_square_bound(1.0, 5) == pytest.approx(FACTOR_AT_FIVE_REPEATS, abs=FACTOR_TOLERANCE)


def test_the_chi_square_bound_of_fewer_than_two_repeats_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 2 repeats"):
        chi_square_bound(0.02, 1)


def test_with_the_check_passed_the_bound_is_the_95th_percentile_of_the_draws() -> None:
    draws = [0.01, 0.02, 0.03, 0.04]
    # position 0.95 * 3 = 2.85: 0.03 + (0.04 - 0.03) * 0.85 = 0.0385
    bound = spread_upper(
        0.01,
        check=IndependenceCheck.PASSED,
        spread_of_runs=0.5,
        repeats=10,
        draws=draws,
    )
    assert bound == pytest.approx(0.0385)


def test_with_the_check_failed_the_bound_is_the_chi_square_bound_on_the_spread_of_runs() -> None:
    # the draws are huge on purpose: a failed check never reads them
    # 0.02 * 1.6452 = 0.032904, above the spread 0.02
    bound = spread_upper(
        0.02,
        check=IndependenceCheck.FAILED,
        spread_of_runs=0.02,
        repeats=10,
        draws=[9.0, 9.5, 10.0],
    )
    assert bound == pytest.approx(0.032904, abs=FACTOR_TOLERANCE * 0.02)


def test_the_bound_is_never_below_the_spread_when_every_draw_is_below_it() -> None:
    # every draw 0.01 < the spread 0.05: the percentile 0.01 is lifted to 0.05
    bound = spread_upper(
        0.05,
        check=IndependenceCheck.PASSED,
        spread_of_runs=0.05,
        repeats=10,
        draws=[0.01, 0.01, 0.01],
    )
    assert bound == 0.05


def test_the_bound_is_never_below_the_spread_when_the_chi_square_bound_is_below_it() -> None:
    # 0.01 * 1.6452 = 0.016452 < the spread 0.05: lifted to 0.05
    bound = spread_upper(
        0.05,
        check=IndependenceCheck.FAILED,
        spread_of_runs=0.01,
        repeats=10,
        draws=[0.001],
    )
    assert bound == 0.05


def test_the_same_measurements_give_the_same_bound_whatever_order_their_ids_come_in() -> None:
    qualities = [[0.9, 0.5, 0.7, 0.9, 0.3], [0.2, 0.2, 0.4, 0.0, 0.2], [1.0, 1.0, 0.6, 1.0, 0.8]]

    def bound_for(ids: tuple[str, ...]) -> float:
        rng = random.Random(bootstrap_seed(ids))
        return spread_upper(
            0.0,
            check=IndependenceCheck.PASSED,
            spread_of_runs=0.0,
            repeats=5,
            draws=bootstrap_pooled_spreads(qualities, rng),
        )

    assert bound_for(TWO_IDS) == bound_for(TWO_IDS[::-1])
    assert bound_for(TWO_IDS) > 0.0


def test_the_module_imports_nothing_outside_the_standard_library_and_noise_stats() -> None:
    tree = ast.parse(Path(canary_band_stats.__file__).read_text())
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        ("." * node.level) + (node.module or "")
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    outside = {
        name
        for name in imported
        if name.split(".")[0] not in set(sys.stdlib_module_names) | {"__future__"}
    }
    assert outside <= {"knotica.core.noise_stats"}
