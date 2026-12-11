"""The high-water raise under the baseline policy ``best``, at equality and under a band.

A pass that reads a scalar above its baseline raises the baseline to it under ``best``,
by the margin the band in use puts around the baseline, the alarm multiple of the
comparison's standard error. With no band that margin is zero: a reading equal to the
baseline does not raise it and one above does, as before the decision existed. With a
band in use a reading above the baseline but within the margin leaves it where it is.
Under ``latest`` nothing raises. A band that is stale changes nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from support.bands import GOLDEN
from support.bands import evaluating as _evaluating
from support.bands import put_a_band_in_use as _put_a_band_in_use
from support.baseline_moved import TOPIC, set_by_hand, stored_baseline
from support.bound import LoopRunner, seed_baseline_policy
from support.vault import run_git

from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

BASELINE = 0.60
# One run on each side: the standard error is SPREAD * sqrt(2), about 0.0283, and the default
# alarm multiple of three puts the margin at about 0.0849 above the baseline.
WITHIN_THE_MARGIN = BASELINE + 0.05
BEYOND_THE_MARGIN = BASELINE + 0.12

Policy = Literal["latest", "best"]


def _observe(vault: Path, reading: float) -> None:
    runner = LoopRunner(vault, TOPIC, evaluate=_evaluating(reading), arena_enabled=False)
    vcs = VaultVcs(vault)
    vcs.checkout_branch(vcs.default_branch())
    (vault / TOPIC / "high-water-note.md").write_text("# note\n\nnew content\n")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: content the pass observes")
    runner.observe_default()


def _baseline_after_observing(
    vault: Path, reading: float, *, policy: Policy, banded: bool = False, golden: str = GOLDEN
) -> float | None:
    set_by_hand(vault, BASELINE)
    seed_baseline_policy(LocalFSStore(vault), vault, TOPIC, policy)
    if banded:
        _put_a_band_in_use(vault, golden_in_force=golden)
    _observe(vault, reading)
    return stored_baseline(vault)[0]


# --- with no band, at equality -------------------------------------------------------


def test_a_reading_equal_to_a_best_baseline_does_not_raise_it(template_vault: Path) -> None:
    assert _baseline_after_observing(template_vault, BASELINE, policy="best") == BASELINE


def test_a_reading_above_a_best_baseline_raises_it(template_vault: Path) -> None:
    raised = _baseline_after_observing(template_vault, BASELINE + 0.001, policy="best")

    assert raised == pytest.approx(BASELINE + 0.001)


def test_a_reading_above_a_latest_baseline_does_not_raise_it(template_vault: Path) -> None:
    assert _baseline_after_observing(template_vault, BEYOND_THE_MARGIN, policy="latest") == BASELINE


# --- under a band ------------------------------------------------------------------


def test_a_reading_above_a_best_baseline_but_within_the_band_does_not_raise_it(
    template_vault: Path,
) -> None:
    kept = _baseline_after_observing(template_vault, WITHIN_THE_MARGIN, policy="best", banded=True)

    assert kept == BASELINE


def test_a_reading_above_a_best_baseline_beyond_the_band_raises_it(template_vault: Path) -> None:
    raised = _baseline_after_observing(
        template_vault, BEYOND_THE_MARGIN, policy="best", banded=True
    )

    assert raised == pytest.approx(BEYOND_THE_MARGIN)


def test_a_band_measured_on_another_golden_set_applies_no_margin(template_vault: Path) -> None:
    raised = _baseline_after_observing(
        template_vault, WITHIN_THE_MARGIN, policy="best", banded=True, golden="b" * 64
    )

    assert raised == pytest.approx(WITHIN_THE_MARGIN)
