"""A topic's trend: the newest evaluation record against the one before it.

The expectation is the specification's rule coded once here (``expected_trend``), never read
from the module. The spread is a power of two, so ``alarm * spread * sqrt(2)`` is the same
float whichever order it is multiplied in, and a reading of ``2 * margin`` against one of
``margin`` differs by exactly the margin.
"""

from __future__ import annotations

import math
import random
from datetime import UTC, datetime
from typing import Any

import pytest

from knotica.core.band import Band, BandStatus, InUse, Multiples, NoBand, Stale
from knotica.core.records.metrics import MetricsComponents, MetricsRecord
from knotica.core.topic_trend import (
    Direction,
    Known,
    TrendInputs,
    TrendReason,
    Unknown,
    decide_trend,
    render_trend,
)

HARNESS = "harness-1"
OTHER_HARNESS = "harness-2"
GOLDEN = "golden-sha-1"
DIGEST = "dataset-sha-1"
OTHER_DIGEST = "dataset-sha-2"
SPREAD = 2.0**-8
ALARM = 2.0
ONE_RUN_EACH_SIDE = math.sqrt(2.0)


def _margin(spread: float = SPREAD, alarm: float = ALARM) -> float:
    return alarm * (spread * ONE_RUN_EACH_SIDE)


MARGIN = _margin()


def _record(generation: int, scalar: float, harness: str = HARNESS) -> MetricsRecord:
    return MetricsRecord(
        topic="memory-core",
        timestamp="2026-12-10T10:00:00Z",
        generation=generation,
        harness_version=harness,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=20,
        corpus_ref="git:abc1234",
        artifact_ref=None,
    )


def _band(*, spread: float = SPREAD, alarm: float = ALARM, harness: str = HARNESS) -> Band:
    return Band(
        spread=spread,
        repeats=5,
        questions=20,
        measurement_ids=("20261208T100000Z-aaaaaaaa",),
        harness_version=harness,
        golden_manifest_sha=GOLDEN,
        adopted_at=datetime(2026, 12, 8, 10, 30, tzinfo=UTC),
        multiples=Multiples(alarm=alarm),
    )


def _inputs(**overrides: Any) -> TrendInputs:
    """Two comparable records a margin apart under a band in use."""
    fields: dict[str, Any] = {
        "newest": _record(2, 2 * MARGIN),
        "previous": _record(1, MARGIN),
        "newest_digest": DIGEST,
        "previous_digest": DIGEST,
        "band": InUse(_band()),
    }
    return TrendInputs(**{**fields, **overrides})


def _between(newest: float, previous: float, **overrides: Any) -> TrendInputs:
    return _inputs(newest=_record(2, newest), previous=_record(1, previous), **overrides)


# --- the reasons, each where it applies ---------------------------------------------


def test_a_topic_with_no_evaluation_record_is_unknown_for_no_record() -> None:
    assert decide_trend(_inputs(newest=None, previous=None)) == Unknown(TrendReason.NO_RECORD)


def test_a_topic_with_one_evaluation_record_is_unknown_for_one_record() -> None:
    assert decide_trend(_inputs(previous=None)) == Unknown(TrendReason.ONE_RECORD)


@pytest.mark.parametrize(
    "overrides",
    [
        {"previous": _record(1, MARGIN, harness=OTHER_HARNESS)},
        {"newest_digest": None},
        {"previous_digest": None},
        {"previous_digest": OTHER_DIGEST},
    ],
    ids=[
        "harness-versions-differ",
        "newest-digest-unread",
        "previous-digest-unread",
        "sets-differ",
    ],
)
def test_two_records_that_cannot_be_set_side_by_side_are_unknown_for_not_comparable(
    overrides: dict[str, Any],
) -> None:
    assert decide_trend(_inputs(**overrides)) == Unknown(TrendReason.NOT_COMPARABLE)


@pytest.mark.parametrize(
    "band",
    [
        NoBand(),
        Stale(_band(), "golden set"),
        Stale(_band(), "instrument"),
        InUse(_band(harness=OTHER_HARNESS)),
    ],
    ids=["none", "stale-golden-set", "stale-instrument", "measured-under-another-harness"],
)
def test_a_band_that_is_not_in_use_under_the_records_harness_is_unknown_for_no_band(
    band: BandStatus,
) -> None:
    assert decide_trend(_inputs(band=band)) == Unknown(TrendReason.NO_BAND)


def test_the_reasons_are_declared_in_the_order_they_are_checked() -> None:
    assert list(TrendReason) == [
        TrendReason.NO_RECORD,
        TrendReason.ONE_RECORD,
        TrendReason.NOT_COMPARABLE,
        TrendReason.NO_BAND,
    ]
    assert [reason.value for reason in TrendReason] == [
        "no_record",
        "one_record",
        "not_comparable",
        "no_band",
    ]


def test_with_every_reason_applying_the_first_is_the_one_given() -> None:
    everything_wrong: dict[str, Any] = {
        "previous": _record(1, MARGIN, harness=OTHER_HARNESS),
        "previous_digest": OTHER_DIGEST,
        "band": NoBand(),
    }

    no_record = _inputs(**{**everything_wrong, "newest": None, "previous": None})
    one_record = _inputs(**{**everything_wrong, "previous": None})

    assert decide_trend(no_record) == Unknown(TrendReason.NO_RECORD)
    assert decide_trend(one_record) == Unknown(TrendReason.ONE_RECORD)
    assert decide_trend(_inputs(**everything_wrong)) == Unknown(TrendReason.NOT_COMPARABLE)


def test_a_comparable_pair_without_a_band_is_unknown_for_no_band_whatever_the_move() -> None:
    assert decide_trend(_between(1.0, 0.0, band=NoBand())) == Unknown(TrendReason.NO_BAND)


# --- the directions, each at its edge -----------------------------------------------


def test_a_difference_exactly_on_the_margin_is_level_either_way() -> None:
    assert decide_trend(_between(2 * MARGIN, MARGIN)) == Known(Direction.LEVEL)
    assert decide_trend(_between(MARGIN, 2 * MARGIN)) == Known(Direction.LEVEL)


def test_one_ulp_past_the_margin_is_rising_or_falling() -> None:
    assert decide_trend(_between(math.nextafter(2 * MARGIN, math.inf), MARGIN)) == Known(
        Direction.RISING
    )
    assert decide_trend(_between(math.nextafter(MARGIN, -math.inf), 2 * MARGIN)) == Known(
        Direction.FALLING
    )


def test_one_ulp_inside_the_margin_is_level() -> None:
    assert decide_trend(_between(math.nextafter(2 * MARGIN, 0.0), MARGIN)) == Known(Direction.LEVEL)


def test_no_move_is_level() -> None:
    assert decide_trend(_between(0.9, 0.9)) == Known(Direction.LEVEL)


def test_a_large_rise_and_a_large_fall_are_read_in_their_own_direction() -> None:
    assert decide_trend(_between(0.9, 0.5)) == Known(Direction.RISING)
    assert decide_trend(_between(0.5, 0.9)) == Known(Direction.FALLING)


@pytest.mark.parametrize("alarm", [1.0, 2.0, 4.0])
def test_the_margin_follows_the_bands_own_alarm_multiple(alarm: float) -> None:
    margin = _margin(alarm=alarm)
    band = InUse(_band(alarm=alarm))

    assert decide_trend(_between(2 * margin, margin, band=band)) == Known(Direction.LEVEL)
    assert decide_trend(_between(math.nextafter(2 * margin, math.inf), margin, band=band)) == Known(
        Direction.RISING
    )


def test_the_margin_follows_the_bands_own_spread() -> None:
    margin = _margin(spread=2.0**-4)
    band = InUse(_band(spread=2.0**-4))

    assert decide_trend(_between(2 * margin, margin, band=band)) == Known(Direction.LEVEL)


# --- the rendering ------------------------------------------------------------------


@pytest.mark.parametrize("direction", [Direction.RISING, Direction.FALLING, Direction.LEVEL])
def test_a_known_trend_renders_its_direction_and_no_reason_key(direction: Direction) -> None:
    assert render_trend(Known(direction)) == {"direction": direction.value}


@pytest.mark.parametrize("reason", list(TrendReason))
def test_an_unknown_trend_renders_exactly_one_reason(reason: TrendReason) -> None:
    assert render_trend(Unknown(reason)) == {"direction": "unknown", "reason": reason.value}


def test_the_directions_are_the_four_words() -> None:
    assert [direction.value for direction in Direction] == [
        "rising",
        "falling",
        "level",
        "unknown",
    ]


# --- a seeded property test over generated histories and bands ----------------------

SEED = 20261214
GENERATED_CASES = 2000


def expected_trend(inputs: TrendInputs) -> dict[str, object]:
    """The specification's rule, once: the first reason that applies, else the direction."""
    newest, previous, band = inputs.newest, inputs.previous, inputs.band
    if newest is None:
        return {"direction": "unknown", "reason": "no_record"}
    if previous is None:
        return {"direction": "unknown", "reason": "one_record"}
    digests = (inputs.newest_digest, inputs.previous_digest)
    if (
        previous.harness_version != newest.harness_version
        or None in digests
        or digests[0] != digests[1]
    ):
        return {"direction": "unknown", "reason": "not_comparable"}
    if not isinstance(band, InUse) or band.band.harness_version != newest.harness_version:
        return {"direction": "unknown", "reason": "no_band"}
    margin = band.band.multiples.alarm * (band.band.spread * ONE_RUN_EACH_SIDE)
    difference = newest.scalar - previous.scalar
    if difference > margin:
        return {"direction": "rising"}
    if difference < -margin:
        return {"direction": "falling"}
    return {"direction": "level"}


def _generated_inputs(generator: random.Random) -> TrendInputs:
    harnesses = (HARNESS, OTHER_HARNESS)
    spread = generator.choice((2.0**-8, 0.00288, 0.0156))
    alarm = generator.choice((0.0, 1.0, 3.0, 10.0))
    band_choices: tuple[BandStatus, ...] = (
        NoBand(),
        Stale(_band(spread=spread, alarm=alarm), "golden set"),
        InUse(_band(spread=spread, alarm=alarm, harness=generator.choice(harnesses))),
        InUse(_band(spread=spread, alarm=alarm)),
        InUse(_band(spread=spread, alarm=alarm)),
    )
    newest_scalar = round(generator.random(), generator.choice((1, 3, 6)))
    previous_scalar = newest_scalar + generator.choice((0.0, 1.0, -1.0)) * _margin(spread, alarm)
    return TrendInputs(
        newest=generator.choice((None, _record(3, newest_scalar, generator.choice(harnesses)))),
        previous=generator.choice((None, _record(2, previous_scalar, generator.choice(harnesses)))),
        newest_digest=generator.choice((None, DIGEST, DIGEST, OTHER_DIGEST)),
        previous_digest=generator.choice((None, DIGEST, DIGEST, OTHER_DIGEST)),
        band=generator.choice(band_choices),
    )


def test_every_generated_history_gets_exactly_the_first_outcome_that_applies() -> None:
    generator = random.Random(SEED)
    histories = [_generated_inputs(generator) for _ in range(GENERATED_CASES)]

    decided = [render_trend(decide_trend(history)) for history in histories]

    assert decided == [expected_trend(history) for history in histories]


def test_the_generated_histories_reach_every_reason_and_every_direction() -> None:
    generator = random.Random(SEED)
    histories = [_generated_inputs(generator) for _ in range(GENERATED_CASES)]

    reached = {render_trend(decide_trend(history)).get("reason", "") for history in histories}
    directions = {render_trend(decide_trend(history))["direction"] for history in histories}

    assert reached == {"", *(reason.value for reason in TrendReason)}
    assert directions == {direction.value for direction in Direction}
