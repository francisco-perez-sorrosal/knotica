"""Acceptance: a repair never spends past its cap, whatever its models report.

Before each request the repair adds what was billed, what the requests under way could cost at
worst and what this one could. The stand-ins keep the same sum and report, where a scenario says
so, the worst case itself. An attempt is begun only when its score and its fresh reading can
still be paid for, and every billed reply counts.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from drivers.repair_models import (
    ALL_GOOD,
    UNUSABLE,
    WRITER,
    Grade,
    Meter,
    Readers,
    Reading,
    Wrote,
    always,
    once_written,
)
from drivers.repair_world import (
    DAMAGED,
    LONG_GOLDEN,
    World,
    a_pass_of_the_loop,
    fallen_topic,
    prompt,
    prompt_in_use,
)
from drivers.repairs import NO_CURE_FOUND, OUT_OF_MONEY, staged

CAP_USD = 10.0
FIRST, SECOND, THIRD = "zqfirst", "zqsecond", "zqthird"
FALLEN: Reading = {0: Grade(0.2)}

Inflated = Callable[[Meter, str, str | None], bool]


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


@pytest.fixture
def costly_world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    """A topic of which one reading can cost about 8 dollars."""
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp(), LONG_GOLDEN)


@pytest.mark.parametrize(
    ("inflated", "cap_usd"),
    [
        pytest.param(always, 5.0, id="during the confirming reading"),
        pytest.param(always, None, id="after the confirming reading, at the cap as shipped"),
        pytest.param(once_written, 5.0, id="while an attempt is scored"),
        pytest.param(once_written, None, id="in the fresh reading, at the cap as shipped"),
    ],
)
def test_a_repair_out_of_money_has_started_no_request_that_could_pass_its_cap(
    costly_world: World, inflated: Inflated, cap_usd: float | None
) -> None:
    meter = Meter(inflated=inflated, overlapping=True)
    readings = {DAMAGED: [FALLEN], FIRST: [ALL_GOOD]}

    ended = staged(costly_world, readings, [Wrote(prompt(FIRST))], cap_usd=cap_usd, meter=meter)

    assert meter.most_it_could_reach <= (cap_usd or CAP_USD)
    assert ended.repair.spent_usd == pytest.approx(meter.billed_usd)
    assert (ended.repair.outcome, ended.repair.winner) == (OUT_OF_MONEY, None)
    assert prompt_in_use(costly_world.vault) == prompt(DAMAGED)


def _price_of_one_reading(world: World) -> float:
    """What one reading of the prompt in use costs when every request costs its worst."""
    readers = Readers(world.questions, {DAMAGED: [FALLEN]}, Meter(inflated=always))
    a_pass_of_the_loop(world, readers)
    return readers.meter.billed_usd


def test_no_attempt_is_begun_when_what_is_left_pays_for_its_score_alone(world: World) -> None:
    cap_usd = 2.5 * _price_of_one_reading(world)

    ended = staged(
        world,
        {DAMAGED: [FALLEN], FIRST: [ALL_GOOD]},
        [Wrote(prompt(FIRST))],
        cap_usd=cap_usd,
        meter=Meter(inflated=always),
    )

    assert ended.meter.readings_of(DAMAGED) == 1
    assert (ended.repair.outcome, len(ended.meter.sent_to(WRITER))) == (OUT_OF_MONEY, 0)


def test_each_attempt_is_begun_with_enough_left_for_its_score_and_its_fresh_reading(
    world: World,
) -> None:
    one_reading = _price_of_one_reading(world)
    cap_usd = 4.5 * one_reading
    still = [FALLEN]

    ended = staged(
        world,
        {DAMAGED: still, FIRST: still, SECOND: still, THIRD: still},
        [Wrote(prompt(mark)) for mark in (FIRST, SECOND, THIRD)],
        cap_usd=cap_usd,
        meter=Meter(inflated=always),
    )

    left = [cap_usd - sent.billed_before for sent in ended.meter.sent_to(WRITER)]
    assert [usd for usd in left if usd < 2 * one_reading] == []
    assert ended.repair.outcome == OUT_OF_MONEY


def test_replies_that_cannot_be_used_are_counted_in_what_was_spent(world: World) -> None:
    ended = staged(world, {DAMAGED: [FALLEN]}, list(UNUSABLE), meter=Meter(inflated=once_written))

    assert ended.repair.outcome == NO_CURE_FOUND
    assert ended.repair.spent_usd == pytest.approx(ended.meter.billed_usd)
