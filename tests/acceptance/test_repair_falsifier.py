"""Acceptance: the falsifier's script decides by a rule fixed before it runs whether prompts
written by a model beat the fixed tweak.

Over ten planted regressions, eight wins read as not fired, six or seven as cannot tell, and five
or fewer as fired. The script stops as soon as the answer is certain, at the eighth win or at the
fifth regression not won, and a run that reaches its cap cannot tell. It never tries the last
good prompt, which would beat both.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from drivers.repair_falsifier import (
    CANNOT_TELL,
    DAMAGE,
    FIRED,
    NO_WINNER,
    NOT_FIRED,
    WIN,
    WITHIN_NOISE,
    Planted,
    staged_run,
)
from drivers.repair_models import WORKER, Meter, always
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


@pytest.mark.parametrize(
    ("planted", "verdict", "tried"),
    [
        pytest.param([WIN] * 10, NOT_FIRED, 8, id="eight wins, the last two never tried"),
        pytest.param([NO_WINNER] * 3 + [WIN] * 7, CANNOT_TELL, 10, id="seven wins"),
        pytest.param([*[WIN] * 6, *[NO_WINNER] * 4], CANNOT_TELL, 10, id="six wins"),
        pytest.param([*[WIN] * 5, *[NO_WINNER] * 5], FIRED, 10, id="five wins"),
        pytest.param(
            [NO_WINNER, WITHIN_NOISE, NO_WINNER, WITHIN_NOISE, NO_WINNER, *[WIN] * 5],
            FIRED,
            5,
            id="five not won, the last five never tried",
        ),
    ],
)
def test_the_script_reads_its_rule_and_stops_when_the_answer_is_certain(
    world: World, planted: Sequence[Planted], verdict: str, tried: int
) -> None:
    ran = staged_run(world, planted)

    won = [compared.won for compared in ran.falsified.compared]
    assert ran.falsified.verdict == verdict
    assert won == [regression is WIN for regression in planted[:tried]]
    assert ran.tried() == list(range(tried))
    assert HEALTHY not in {sent.mark for sent in ran.meter.sent_to(WORKER)}


def test_a_regression_without_a_winner_counts_with_the_score_of_its_damaged_prompt(
    world: World,
) -> None:
    assert DAMAGE[0].accuracy == 0.2

    ran = staged_run(world, [NO_WINNER] * 10)

    scores = {round(compared.score, 6) for compared in ran.falsified.compared}
    assert scores == {round(SCORE_OF_THE_DAMAGE, 6)}


def test_the_script_out_of_money_cannot_tell_and_has_not_passed_its_cap(
    costly_world: World,
) -> None:
    meter = Meter(inflated=always, overlapping=True)

    ran = staged_run(costly_world, [WIN] * 10, meter=meter)

    assert ran.falsified.verdict == CANNOT_TELL
    assert meter.most_it_could_reach <= FALSIFIER_CAP_USD
    assert ran.falsified.spent_usd == pytest.approx(meter.billed_usd)
    assert meter.billed_usd > CAP_OF_ONE_REPAIR_USD
