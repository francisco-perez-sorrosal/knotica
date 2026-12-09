"""The scoreboard's reading of a compile branch, at equality and beyond it.

A finished compile that is not yet promoted reads `ready-to-promote` only when its score is above
both the baseline and its own score before; one equal to either, or below it, reads
`under-baseline`. A compile compares word-overlap scores, which no band was measured on, so a
band in use on the topic changes none of that. A score that is not a finite number never beats
anything, whichever side holds it, so a row holding one reads `under-baseline`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from support.bands import put_a_band_in_use
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import CompileStage, CompileState, VaultVcs, write_compile_state
from support.vault import run_git

from knotica.core.branch_scoreboard import gather_branch_scoreboard
from knotica.core.loop_state import loop_state_path
from knotica.store import LocalFSStore

BASELINE = 0.50
BEFORE = 0.40
INSIDE_THE_NOISE = 0.01
BEYOND_THE_NOISE = 0.20
UNDER = "under-baseline"
READY = "ready-to-promote"
_COMPILE_BRANCH = f"compile/{TOPIC}/scoreboardrow01"


def _compile_status(vault: Path, scalar: float | None, *, before: float | None = BEFORE) -> str:
    """The status of the scoreboard's row for an open compile branch that went ``before`` to ``scalar``."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(_COMPILE_BRANCH, default)
    vcs.checkout_branch(_COMPILE_BRANCH)
    marker = vault / TOPIC / ".knotica" / "compile-scoreboard-row.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("compile\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: compile branch")
    vcs.checkout_branch(default)
    write_compile_state(
        LocalFSStore(vault),
        vault,
        CompileState(
            topic=TOPIC,
            stage=CompileStage.completed,
            branch=_COMPILE_BRANCH,
            scalar_before=before,
            scalar_after=scalar,
            updated_at="2026-07-17T12:00:00Z",
        ),
        title="compile done",
    )
    payload = gather_branch_scoreboard(LocalFSStore(vault), vault, TOPIC)
    (row,) = [r for r in payload["entries"] if r["kind"] == "compile"]
    return str(row["status"])


def _store_baseline(vault: Path, value: float) -> None:
    """Overwrite the stored baseline with ``value``, as a corrupt or hand-edited file would;
    the loop-state writer keeps a baseline no reading moved, so the file is edited and committed."""
    path = vault / loop_state_path(TOPIC)
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["baseline_scalar"] = value
    path.write_text(json.dumps(stored), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: a baseline that is not a finite number")


# --- against the baseline -----------------------------------------------------------------


def test_a_compile_score_equal_to_the_baseline_reads_under_baseline(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, BASELINE) == UNDER


def test_a_compile_score_below_the_baseline_reads_under_baseline(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, BASELINE - 0.001) == UNDER


def test_a_compile_score_above_the_baseline_and_its_score_before_is_ready_to_promote(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, BASELINE + 0.001) == READY


# --- against its score before -------------------------------------------------------------


def test_a_compile_score_equal_to_its_score_before_reads_under_baseline(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, 0.60, before=0.60) == UNDER


def test_a_compile_score_below_its_score_before_reads_under_baseline(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, 0.60, before=0.65) == UNDER


def test_a_compile_with_no_score_before_is_judged_by_the_baseline_alone(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, BASELINE + 0.001, before=None) == READY


def test_a_topic_with_no_baseline_judges_a_compile_by_its_score_before_alone(
    template_vault: Path,
) -> None:
    assert _compile_status(template_vault, BEFORE + 0.001) == READY


# --- with a band in use on the topic ------------------------------------------------------


@pytest.mark.parametrize("gain", [INSIDE_THE_NOISE, BEYOND_THE_NOISE], ids=["inside", "beyond"])
def test_a_band_in_use_does_not_change_a_compile_row_above_both(
    template_vault: Path, gain: float
) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    assert _compile_status(template_vault, BASELINE + gain) == READY


def test_a_band_in_use_does_not_lift_a_compile_row_equal_to_the_baseline(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    assert _compile_status(template_vault, BASELINE) == UNDER


# --- a score that is not a finite number --------------------------------------------------


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_a_compile_score_that_is_not_a_finite_number_reads_under_baseline(
    template_vault: Path, bad: float
) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, bad) == UNDER


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_a_score_before_that_is_not_a_finite_number_reads_under_baseline(
    template_vault: Path, bad: float
) -> None:
    set_by_hand(template_vault, BASELINE)

    assert _compile_status(template_vault, 0.60, before=bad) == UNDER


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_a_baseline_that_is_not_a_finite_number_reads_a_compile_row_under_baseline(
    template_vault: Path, bad: float
) -> None:
    set_by_hand(template_vault, BASELINE)
    _store_baseline(template_vault, bad)

    assert _compile_status(template_vault, 0.60) == UNDER
