"""A look's plan carries why it is at its commit and the canary band it would be decided under.

The command prints both in its preview and the act reads the band again when it decides, so the
plan is where each is worked out, once: the preview never re-derives the rule for the default
commit nor re-reads the state file. The cases run on the plan's own world, a real temporary
vault with git and no model client.
"""

from datetime import UTC, datetime
from typing import Any, get_args

import pytest

from knotica.core.band import (
    CanaryBand,
    CanaryBandStatus,
    CanaryBaseline,
    CanaryInUse,
    CanaryNoBand,
    CanaryStale,
    CanaryState,
    Multiples,
)
from knotica.evals.canary import look_output, look_plan
from knotica.evals.canary.seal import canary_state_path
from test_canary_look_plan import (
    INSTRUMENT,
    LOOP_STATE,
    TOPIC,
    World,
    keep_baseline,
    keep_history,
    looked,
    measured,
    metrics_record,
    put,
)
import test_canary_look_plan as plan_tests


#: The plan tests' own world: a real vault with git, four commits and a canary of three questions.
world = plan_tests.world

ADOPTED_AT = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
OTHER_SET = "f" * 64
MEASUREMENTS = ("20261208T100000Z-aaaaaaaa", "20261208T110000Z-bbbbbbbb")


def keep_canary_state(world: World, *, band_set: str, with_baseline: bool = True) -> None:
    band = CanaryBand(
        spread=0.02,
        spread_upper=0.03,
        repeats=5,
        questions=3,
        measurement_ids=MEASUREMENTS,
        harness_version=INSTRUMENT,
        judge_samples=3,
        canary_manifest_sha=band_set,
        adopted_at=ADOPTED_AT,
        multiples=Multiples(),
    )
    baseline = CanaryBaseline(
        scalar=0.8,
        baseline_runs=5,
        harness_version=INSTRUMENT,
        judge_samples=3,
        canary_manifest_sha=band_set,
        baseline_corpus_ref=f"git:{world.whole}",
        measurement_ids=MEASUREMENTS,
    )
    state = CanaryState(topic=TOPIC, band=band, baseline=baseline if with_baseline else None)
    put(world, canary_state_path(TOPIC), state.model_dump_json())


# --- why a look is at its commit ------------------------------------------------------------


def test_a_look_with_no_ref_and_no_main_reading_is_at_the_head(world: World) -> None:
    assert looked(world).why == "head"


def test_a_look_is_at_the_ref_it_was_given_even_when_that_is_the_newest_main_readings_commit(
    world: World,
) -> None:
    keep_history(world, metrics_record(1, world.whole))

    assert looked(world, ref=world.whole).why == "ref"


def test_a_look_is_at_the_newest_main_readings_commit_when_none_was_named(world: World) -> None:
    keep_history(world, metrics_record(1, world.whole))

    assert looked(world).why == "main-reading"


def test_a_main_reading_on_another_instrument_does_not_choose_the_commit(world: World) -> None:
    keep_history(world, metrics_record(1, world.whole, harness_version="instrument-then"))

    assert looked(world).why == "head"


def test_a_measurement_is_at_the_stored_baselines_commit_before_any_main_reading(
    world: World,
) -> None:
    keep_history(world, metrics_record(1, world.partial))
    keep_baseline(world, commit=world.whole)

    assert measured(world).why == "main-baseline"


def test_a_measurement_without_a_baseline_is_at_the_newest_main_readings_commit(
    world: World,
) -> None:
    keep_history(world, metrics_record(1, world.whole))

    assert measured(world).why == "main-reading"


def test_a_measurement_with_a_ref_is_at_the_ref_and_without_any_history_at_the_head(
    world: World,
) -> None:
    assert (measured(world, ref=world.whole).why, measured(world).why) == ("ref", "head")


def test_a_baseline_that_is_not_a_commit_id_does_not_say_it_chose_the_commit(
    world: World,
) -> None:
    keep_history(world, metrics_record(1, world.whole))
    put(
        world,
        LOOP_STATE,
        '{"topic": "memory-core", "baseline_scalar": 0.8, "baseline_corpus_ref": "git:--output=x"}',
    )

    assert measured(world).why == "main-reading"


def test_the_reasons_a_plan_gives_are_the_ones_the_preview_prints() -> None:
    assert get_args(look_plan.LookCommitWhy) == get_args(look_output.LookCommitWhy)
    assert get_args(look_plan.MeasurementCommitWhy) == get_args(look_output.MeasurementCommitWhy)


# --- the band a look is planned under --------------------------------------------------------


def test_a_look_is_planned_under_no_band_when_none_was_put_into_use(world: World) -> None:
    assert looked(world).band == CanaryNoBand()


def test_a_look_is_planned_under_the_band_put_into_use_for_the_set_in_force(world: World) -> None:
    keep_canary_state(world, band_set=world.set_sha)

    band: CanaryBandStatus = looked(world).band

    assert isinstance(band, CanaryInUse)
    assert band.band.spread == 0.02


@pytest.mark.parametrize("with_baseline", [True, False], ids=["with-baseline", "band-only"])
def test_a_band_measured_on_another_set_is_planned_as_stale(
    world: World, with_baseline: bool
) -> None:
    keep_canary_state(world, band_set=OTHER_SET, with_baseline=with_baseline)

    band: Any = looked(world).band

    assert isinstance(band, CanaryStale)
    assert band.reason == "canary-set"


def test_a_state_file_that_cannot_be_read_is_planned_as_no_band(world: World) -> None:
    put(world, canary_state_path(TOPIC), "{not json")

    assert looked(world).band == CanaryNoBand()
