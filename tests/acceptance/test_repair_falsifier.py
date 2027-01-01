"""Acceptance: the falsifier's script decides by a rule fixed before it runs whether prompts
written by a model beat the fixed tweak.

It takes ten planted regressions in two halves. One that shows no fall, or a fall no prompt can
fix, costs one reading and is replaced by its half's spare. An admitted one is won when the
winner's fresh reading is above the tweak's beyond noise, and never without a winner. The script
stops at the eighth win as not fired and at the fifth not won as fired; a run that reaches
neither cannot tell. It never tries the last good prompt, which would beat both.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from drivers.repair_falsifier import (
    CANNOT_TELL,
    FIRED,
    NO_FALL,
    NO_PROMPT_CAN_FIX,
    NO_WINNER,
    NOT_FIRED,
    ONLY_AFRESH,
    ONLY_AT_FIRST,
    WIN,
    WITHIN_NOISE,
    Planted,
    damaged,
    staged_run,
)
from drivers.repair_models import WORKER, WRITER, Meter, always, variant_of
from drivers.repair_world import HEALTHY, LONG_GOLDEN, World, measured_topic

FALSIFIER_CAP_USD = 67.0
CAP_OF_ONE_REPAIR_USD = 10.0

#: The score of a topic whose first of five questions is graded 0.2, by the score's own formula.
SCORE_OF_THE_DAMAGE = 0.85 * (4 * (0.7 * 0.9 + 0.3) + (0.7 * 0.2 + 0.3)) / 5 + 0.15


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return measured_topic(template_vault, tmp_path_factory.getbasetemp())


@pytest.fixture
def costly_world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    """A topic of which one reading can cost about 8 dollars."""
    return measured_topic(template_vault, tmp_path_factory.getbasetemp(), LONG_GOLDEN)


def test_the_script_stops_at_the_eighth_win_as_not_fired(world: World) -> None:
    ran = staged_run(world, [WIN] * 10)

    assert ran.falsified.verdict == NOT_FIRED
    assert list(ran.won().values()) == [True] * 8
    assert _damaged_prompts_read(ran.meter) == set(ran.won())


def test_the_script_stops_at_the_fifth_not_won_as_fired_and_shows_each_damaged_score(
    world: World,
) -> None:
    ran = staged_run(world, [NO_WINNER] * 10)

    assert ran.falsified.verdict == FIRED
    assert list(ran.won().values()) == [False] * 5
    assert _damaged_prompts_read(ran.meter) == set(ran.won())
    scores = {round(one.score, 6) for one in ran.falsified.compared}
    assert scores == {round(SCORE_OF_THE_DAMAGE, 6)}


@pytest.mark.parametrize(
    ("planted", "spares", "missing"),
    [
        pytest.param(
            [WIN, WIN, NO_WINNER, WIN, WIN, NO_PROMPT_CAN_FIX, NO_WINNER, WIN, WIN, NO_WINNER],
            (NO_WINNER, WIN),
            "a",
            id="seven wins of ten, one of them the second half's spare",
        ),
        pytest.param(
            [WIN, WITHIN_NOISE, WIN, ONLY_AFRESH, WIN]
            + [ONLY_AT_FIRST, WIN, NO_WINNER, WIN, WITHIN_NOISE],
            (WIN, WIN),
            "ab",
            id="six wins of ten",
        ),
        pytest.param(
            [NO_FALL, WIN, NO_WINNER, WIN, NO_WINNER, WIN, NO_WINNER, WIN, NO_WINNER, WIN],
            (NO_FALL, WIN),
            "b",
            id="five wins of nine admitted",
        ),
    ],
)
def test_the_script_that_reaches_neither_end_cannot_tell(
    world: World, planted: Sequence[Planted], spares: tuple[Planted, Planted], missing: str
) -> None:
    ran = staged_run(world, planted, spares)

    expected = dict(zip([*"0123456789", "a", "b"], [*planted, *spares], strict=True))
    tried = {damaged(name): one.won for name, one in expected.items() if name not in missing}
    refused = {mark for mark, won in tried.items() if won is None}
    assert ran.falsified.verdict == CANNOT_TELL
    assert ran.won() == {mark: won for mark, won in tried.items() if won is not None}
    assert ran.not_admitted() == refused
    assert {ran.meter.readings_of(mark) for mark in tried} == {1}
    assert [mark for mark in refused if _asked_more_than_its_one_reading(ran.meter, mark)] == []
    assert HEALTHY not in {sent.mark for sent in ran.meter.sent_to(WORKER)}


def _damaged_prompts_read(meter: Meter) -> set[str]:
    return {damaged(name) for name in "0123456789ab" if meter.readings_of(damaged(name))}


def _asked_more_than_its_one_reading(meter: Meter, mark: str) -> bool:
    written_for = any(mark in sent.text for sent in meter.sent_to(WRITER))
    return written_for or meter.readings_of(variant_of(mark)) > 0


def test_the_script_out_of_money_cannot_tell_and_has_not_passed_its_cap(
    costly_world: World,
) -> None:
    meter = Meter(inflated=always, overlapping=True)

    ran = staged_run(costly_world, [WIN] * 10, meter=meter)

    assert ran.falsified.verdict == CANNOT_TELL
    assert meter.most_it_could_reach <= FALSIFIER_CAP_USD
    assert ran.falsified.spent_usd == pytest.approx(meter.billed_usd)
    assert meter.billed_usd > CAP_OF_ONE_REPAIR_USD
