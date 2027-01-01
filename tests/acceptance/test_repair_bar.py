"""Acceptance: a prompt clears the bar only back at the baseline and above the confirming
reading, and has to clear it twice.

With a spread of 0.0012, a reading differs from a baseline of nine runs beyond noise at 0.00253,
and from one other reading at 0.00339: two standard errors of each comparison.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from drivers.repair_models import ALL_GOOD, WRITER, Grade, Reading, Wrote
from drivers.repair_world import (
    BASELINE_RUNS,
    DAMAGED,
    SPREAD,
    World,
    fallen_topic,
    moved,
    prompt,
    prompt_in_use,
)
from drivers.repairs import NO_CURE_FOUND, NOT_CONFIRMED, WON, clears_the_bar, staged

BASELINE = 0.9405
FAR_BELOW = BASELINE - 0.08

TRIED, NEVER_WRITTEN = "zqtried", "zqneverwritten"
FALLEN: Reading = {0: Grade(0.2)}


@pytest.mark.parametrize(
    ("score", "confirming", "clears"),
    [
        pytest.param(BASELINE, FAR_BELOW, True, id="equal to the baseline"),
        pytest.param(BASELINE - 0.0025, FAR_BELOW, True, id="0.0025 below the baseline"),
        pytest.param(BASELINE - 0.0026, FAR_BELOW, False, id="0.0026 below the baseline"),
        pytest.param(BASELINE, BASELINE - 0.0035, True, id="0.0035 above the confirming reading"),
        pytest.param(BASELINE, BASELINE - 0.0033, False, id="0.0033 above the confirming reading"),
        pytest.param(math.nan, FAR_BELOW, False, id="not a number"),
    ],
)
def test_the_bar_is_back_at_the_baseline_and_above_the_confirming_reading_beyond_noise(
    score: float, confirming: float, clears: bool
) -> None:
    assert (
        clears_the_bar(
            score,
            confirming=confirming,
            baseline=BASELINE,
            baseline_runs=BASELINE_RUNS,
            spread=SPREAD,
        )
        is clears
    )


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


@pytest.mark.parametrize(
    ("confirming", "attempt"),
    [
        pytest.param(FALLEN, moved(0, -0.0026), id="0.0026 below the baseline"),
        pytest.param(moved(0, -0.0030), moved(0, 0.0003), id="0.0033 above the confirming reading"),
    ],
)
def test_an_attempt_under_the_bar_is_not_read_again_and_the_writing_goes_on(
    world: World, confirming: Reading, attempt: Reading
) -> None:
    replies = [Wrote(prompt(TRIED))] * 3

    ended = staged(world, {DAMAGED: [confirming], TRIED: [attempt]}, replies)

    assert ended.repair.outcome == NO_CURE_FOUND
    assert (len(ended.meter.sent_to(WRITER)), ended.meter.readings_of(TRIED)) == (3, 3)


def test_an_attempt_equal_to_the_baseline_wins_after_one_fresh_reading(world: World) -> None:
    ended = staged(world, {DAMAGED: [FALLEN], TRIED: [ALL_GOOD]}, [Wrote(prompt(TRIED))])

    assert ended.repair.outcome == WON
    assert ended.repair.attempts[0].score == pytest.approx(world.baseline, abs=1e-9)
    assert ended.meter.readings_of(TRIED) == 2


def test_an_attempt_that_misses_the_bar_when_read_afresh_ends_the_repair_as_not_confirmed(
    world: World,
) -> None:
    lucky_once = {DAMAGED: [FALLEN], TRIED: [ALL_GOOD, FALLEN]}

    ended = staged(world, lucky_once, [Wrote(prompt(TRIED)), Wrote(prompt(NEVER_WRITTEN))])

    assert (ended.repair.outcome, ended.repair.winner) == (NOT_CONFIRMED, None)
    assert (len(ended.meter.sent_to(WRITER)), ended.meter.readings_of(TRIED)) == (1, 2)
    assert prompt_in_use(world.vault) == prompt(DAMAGED)
