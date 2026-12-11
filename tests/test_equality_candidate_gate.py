"""The prompt candidate's gate, at equality and under a band.

A prompt candidate holds the baseline when its reading is not worse than it, beyond the worse
multiple of the comparison's standard error. With no band that margin is zero: a reading equal
to the baseline is kept and one below it is discarded, as before the decision existed. With a
band in use the margin is the band's, and a reading below the baseline but within it is still
kept. A band that is stale changes nothing. A baseline a person clears while the candidate
evaluates is compared with zero, under no band.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from support.baseline_moved import TOPIC, clear_by_hand, set_by_hand
from support.bands import GOLDEN
from support.bands import evaluating as _evaluating
from support.bands import open_prompt_candidate as _open_prompt_candidate
from support.bands import put_a_band_in_use as _put_a_band_in_use
from support.bound import LoopDecision, LoopRunner

from knotica.core.loop import LoopCycleResult

BASELINE = 0.60
CANDIDATE = "loop/c/equality"
# One run on each side: the standard error is SPREAD * sqrt(2), about 0.0283, and the default
# worse multiple of two puts the margin at about 0.0566 below the baseline.
WITHIN_THE_MARGIN = BASELINE - 0.04
BEYOND_THE_MARGIN = BASELINE - 0.12


def _gated(
    vault: Path,
    reading: float,
    *,
    banded: bool = False,
    golden: str = GOLDEN,
    during: Callable[[], None] = lambda: None,
) -> LoopCycleResult:
    """Gate a prompt candidate whose evaluation reads ``reading`` against ``BASELINE``."""
    set_by_hand(vault, BASELINE)
    if banded:
        _put_a_band_in_use(vault, golden_in_force=golden)
    _open_prompt_candidate(vault, CANDIDATE)
    runner = LoopRunner(
        vault,
        TOPIC,
        evaluate=_evaluating(reading, during=during),
        branch_prefix="loop/c/",
        arena_enabled=False,
    )
    return runner.poll_once()


def _kept(result: LoopCycleResult) -> bool:
    return result.decision is LoopDecision.pass_


# --- with no band, at equality -------------------------------------------------------


def test_a_prompt_reading_equal_to_the_baseline_is_kept(template_vault: Path) -> None:
    assert _kept(_gated(template_vault, BASELINE))


def test_a_prompt_reading_below_the_baseline_is_discarded(template_vault: Path) -> None:
    result = _gated(template_vault, BASELINE - 0.001)

    assert (result.decision, result.message) == (
        LoopDecision.fail,
        f"failed gate; deleted {CANDIDATE}",
    )


def test_a_prompt_reading_above_the_baseline_is_kept(template_vault: Path) -> None:
    assert _kept(_gated(template_vault, BASELINE + 0.05))


def test_a_reading_is_compared_with_zero_when_the_baseline_is_cleared_while_it_evaluates(
    template_vault: Path,
) -> None:
    result = _gated(template_vault, 0.01, during=lambda: clear_by_hand(template_vault))

    assert _kept(result)


# --- under a band --------------------------------------------------------------------


def test_a_prompt_reading_below_the_baseline_but_within_the_band_is_kept(
    template_vault: Path,
) -> None:
    assert _kept(_gated(template_vault, WITHIN_THE_MARGIN, banded=True))


def test_a_prompt_reading_below_the_baseline_beyond_the_band_is_discarded(
    template_vault: Path,
) -> None:
    result = _gated(template_vault, BEYOND_THE_MARGIN, banded=True)

    assert result.decision is LoopDecision.fail


def test_a_band_measured_on_another_golden_set_applies_no_margin_to_the_prompt_gate(
    template_vault: Path,
) -> None:
    result = _gated(template_vault, WITHIN_THE_MARGIN, banded=True, golden="b" * 64)

    assert result.decision is LoopDecision.fail
