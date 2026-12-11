"""The source candidate's gate, at equality and under a band.

A source candidate holds the baseline when its reading is not worse than it, beyond the
worse multiple of the comparison's standard error. With no band that margin is zero: a
reading equal to the baseline is merged and one below it is refused and quarantined, as
before the decision existed. With a band in use the margin is the band's, and a reading below
the baseline but within it is still merged. A band that is stale changes nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support.bands import GOLDEN
from support.bands import evaluating as _evaluating
from support.bands import put_a_band_in_use as _put_a_band_in_use
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, LoopRunner
from support.source_candidate import (
    approved_suggestion,
    publish_source_candidate,
    stub_headless_trainset_grower,
)

from knotica.core.loop import LoopCycleResult
from knotica.store import LocalFSStore

BASELINE = 0.60
# One run on each side: the standard error is SPREAD * sqrt(2), about 0.0283, and the default
# worse multiple of two puts the margin at about 0.0566 below the baseline.
WITHIN_THE_MARGIN = BASELINE - 0.04
BEYOND_THE_MARGIN = BASELINE - 0.12


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _gated(
    vault: Path, reading: float, *, banded: bool = False, golden: str = GOLDEN
) -> LoopCycleResult:
    """Gate a published source candidate whose evaluation reads ``reading`` against ``BASELINE``."""
    set_by_hand(vault, BASELINE)
    if banded:
        _put_a_band_in_use(vault, golden_in_force=golden)
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(
        vault, store, qa_id="golden-equality", gap_id="gap-equality"
    )
    publish_source_candidate(vault, store, suggestion_id)
    runner = LoopRunner(
        vault,
        TOPIC,
        evaluate=_evaluating(reading),
        branch_prefix="loop/c/",
        arena_enabled=False,
    )
    return runner.poll_once()


def _merged(result: LoopCycleResult) -> bool:
    return result.decision is LoopDecision.pass_


# --- with no band, at equality -------------------------------------------------------


def test_a_source_reading_equal_to_the_baseline_is_merged(template_vault: Path) -> None:
    assert _merged(_gated(template_vault, BASELINE))


def test_a_source_reading_below_the_baseline_is_refused_and_quarantined(
    template_vault: Path,
) -> None:
    result = _gated(template_vault, BASELINE - 0.001)

    assert result.decision is LoopDecision.fail
    assert result.message is not None
    assert result.message.startswith(f"source refused; quarantined at loop/x/{TOPIC}/source-")


def test_a_source_reading_above_the_baseline_is_merged(template_vault: Path) -> None:
    assert _merged(_gated(template_vault, BASELINE + 0.05))


# --- under a band --------------------------------------------------------------------


def test_a_source_reading_below_the_baseline_but_within_the_band_is_merged(
    template_vault: Path,
) -> None:
    assert _merged(_gated(template_vault, WITHIN_THE_MARGIN, banded=True))


def test_a_source_reading_below_the_baseline_beyond_the_band_is_refused(
    template_vault: Path,
) -> None:
    result = _gated(template_vault, BEYOND_THE_MARGIN, banded=True)

    assert result.decision is LoopDecision.fail


def test_a_band_measured_on_another_golden_set_applies_no_margin_to_the_source_gate(
    template_vault: Path,
) -> None:
    result = _gated(template_vault, WITHIN_THE_MARGIN, banded=True, golden="b" * 64)

    assert result.decision is LoopDecision.fail
