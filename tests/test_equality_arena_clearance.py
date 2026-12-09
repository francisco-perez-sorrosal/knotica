"""The arena's clearance, at equality and beyond it.

A race promotes its best variant only when that variant is better than the baseline it raced
against: one strictly above it clears, one equal to it or below it does not, and a race with no
variant to score reverts. Where a band is in use on the topic (the baseline's instrument, the
golden set in force), the best variant must be better by more than the band's margin; a gain
inside the noise does not clear. A baseline that is not a finite number is cleared by nothing.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from support.bands import GOLDEN, put_a_band_in_use
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import (
    ArenaStage,
    ScorerInfo,
    VariantSpec,
    load_base_query_body,
    query_prompt_path,
    race_variants,
)
from support.principal import TEST_PRINCIPAL

from knotica.core.arena import ArenaState
from knotica.store import LocalFSStore

BASELINE = 0.50
#: Well inside the margin a band of the shared spread sets, and well beyond it.
INSIDE_THE_NOISE = 0.01
BEYOND_THE_NOISE = 0.20

_COMPARABLE_SCORER = ScorerInfo(id="fake-arena", comparable_to_eval=True)


def _race(vault: Path, baseline: float, scalars: list[float]) -> ArenaState:
    """Race one variant per scalar, each scoring the scalar its label names."""
    store = LocalFSStore(vault)
    base = load_base_query_body(store, TOPIC)
    variants = [
        VariantSpec(id=f"v{index}", label=f"v{index}", body=f"{base}\n# variant {index}\n")
        for index, _ in enumerate(scalars)
    ]
    by_body = {variant.body: scalar for variant, scalar in zip(variants, scalars, strict=True)}
    return race_variants(
        store,
        vault,
        TOPIC,
        variants,
        baseline_scalar=baseline,
        score=lambda _topic, _root, body: by_body[body],
        scorer=_COMPARABLE_SCORER,
        principal=TEST_PRINCIPAL,
    )


def _promoted(vault: Path) -> bool:
    """Whether the race wrote a topic override of the query prompt."""
    return LocalFSStore(vault).exists(query_prompt_path(TOPIC))


# --- with no band in use: at equality, below and above ------------------------------------


def test_a_best_variant_above_the_baseline_clears_however_small_the_gain(
    template_vault: Path,
) -> None:
    state = _race(template_vault, BASELINE, [BASELINE - 0.1, BASELINE + 0.001])

    assert state.stage == ArenaStage.completed
    assert state.winner_id == "v1"
    assert _promoted(template_vault)


def test_a_best_variant_below_the_baseline_reverts(template_vault: Path) -> None:
    state = _race(template_vault, BASELINE, [BASELINE - 0.1, BASELINE - 0.001])

    assert state.stage == ArenaStage.reverted
    assert state.winner_id is None
    assert not _promoted(template_vault)


def test_a_race_with_no_variant_reverts(template_vault: Path) -> None:
    state = _race(template_vault, BASELINE, [])

    assert state.stage == ArenaStage.reverted
    assert state.message == "no variants to race"
    assert not _promoted(template_vault)


def test_a_best_variant_equal_to_the_baseline_reverts(template_vault: Path) -> None:
    state = _race(template_vault, BASELINE, [BASELINE - 0.1, BASELINE])

    assert state.stage == ArenaStage.reverted
    assert state.winner_id is None
    assert {row.status for row in state.variants} == {"lost"}
    assert not _promoted(template_vault)


# --- with a band in use on the topic -------------------------------------------------------


def test_a_gain_inside_the_band_does_not_clear(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    state = _race(template_vault, BASELINE, [BASELINE + INSIDE_THE_NOISE])

    assert state.stage == ArenaStage.reverted
    assert not _promoted(template_vault)


def test_a_gain_beyond_the_band_clears(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    state = _race(template_vault, BASELINE, [BASELINE + BEYOND_THE_NOISE])

    assert state.stage == ArenaStage.completed
    assert _promoted(template_vault)


def test_a_band_measured_on_another_golden_set_is_not_in_use(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault, golden_in_force="b" * len(GOLDEN))

    state = _race(template_vault, BASELINE, [BASELINE + INSIDE_THE_NOISE])

    assert state.stage == ArenaStage.completed


# --- a baseline that is not a finite number ------------------------------------------------


@pytest.mark.parametrize("baseline", [math.nan, math.inf, -math.inf], ids=["nan", "+inf", "-inf"])
def test_a_baseline_that_is_not_a_finite_number_is_cleared_by_nothing(
    template_vault: Path, baseline: float
) -> None:
    state = _race(template_vault, baseline, [BASELINE, 1.0])

    assert state.stage == ArenaStage.reverted
    assert not _promoted(template_vault)
