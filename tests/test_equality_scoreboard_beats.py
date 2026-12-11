"""Whether a scoreboard row beats the baseline, at equality and beyond it.

A row beats the baseline when its scalar is better than it: one strictly above does, one equal
to it or below it does not, and a row with no scalar or a topic with no baseline gives none. A
compile's row is promotable only when it beats the baseline. Where a band is in use on the topic
(the baseline's instrument, the golden set in force), a row other than a compile's must be
better by more than the band's margin; a compile's row compares word-overlap scores, which the
band was not measured on, so it never takes the band.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.bands import GOLDEN, put_a_band_in_use
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import (
    ArenaStage,
    ArenaState,
    ArenaVariant,
    CompileStage,
    CompileState,
    VaultVcs,
    write_arena_state,
    write_compile_state,
)
from support.vault import run_git

from knotica.core.branch_scoreboard import gather_branch_scoreboard
from knotica.store import LocalFSStore

BASELINE = 0.50
#: Well inside the margin a band of the shared spread sets, and well beyond it.
INSIDE_THE_NOISE = 0.01
BEYOND_THE_NOISE = 0.20
_COMPILE_BRANCH = f"compile/{TOPIC}/scoreboard0001"


def _rows(vault: Path, kind: str) -> list[dict[str, Any]]:
    payload = gather_branch_scoreboard(LocalFSStore(vault), vault, TOPIC)
    return [row for row in payload["entries"] if row["kind"] == kind]


def _variant_row(
    vault: Path, scalar: float | None, *, raced_against: float | None
) -> dict[str, Any]:
    """The row of an arena variant that scored ``scalar`` in a race against ``raced_against``."""
    write_arena_state(
        LocalFSStore(vault),
        vault,
        ArenaState(
            topic=TOPIC,
            race_id="race-beats",
            stage=ArenaStage.completed,
            baseline_scalar=raced_against,
            variants=[ArenaVariant(id="v1", label="variant-1", scalar=scalar, status="scored")],
        ),
        title="arena test",
    )
    (row,) = _rows(vault, "arena_variant")
    return row


def _compile_row(vault: Path, scalar: float) -> dict[str, Any]:
    """The scoreboard's row of an open compile branch that scored ``scalar`` (from 0.40)."""
    vcs = VaultVcs(vault)
    default = vcs.default_branch()
    vcs.create_branch(_COMPILE_BRANCH, default)
    vcs.checkout_branch(_COMPILE_BRANCH)
    marker = vault / TOPIC / ".knotica" / "compile-scoreboard-beats.txt"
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
            scalar_before=0.40,
            scalar_after=scalar,
            updated_at="2026-07-17T12:00:00Z",
        ),
        title="compile done",
    )
    (row,) = _rows(vault, "compile")
    return row


# --- with no band in use: at equality, below and above ------------------------------------


def test_a_row_above_the_baseline_beats_it_however_small_the_gain(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    row = _variant_row(template_vault, BASELINE + 0.001, raced_against=BASELINE)

    assert row["beats_baseline"] is True


def test_a_row_equal_to_the_baseline_does_not_beat_it(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    row = _variant_row(template_vault, BASELINE, raced_against=BASELINE)

    assert row["beats_baseline"] is False


def test_a_row_below_the_baseline_does_not_beat_it(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    row = _variant_row(template_vault, BASELINE - 0.001, raced_against=BASELINE)

    assert row["beats_baseline"] is False


def test_a_row_with_no_scalar_gives_no_answer(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)

    row = _variant_row(template_vault, None, raced_against=BASELINE)

    assert row["beats_baseline"] is None


def test_a_topic_with_no_baseline_gives_no_answer(template_vault: Path) -> None:
    row = _variant_row(template_vault, BASELINE, raced_against=None)

    assert row["baseline"] is None
    assert row["beats_baseline"] is None


def test_a_compile_row_above_the_baseline_beats_it_and_is_promotable(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)

    row = _compile_row(template_vault, BASELINE + 0.001)

    assert row["beats_baseline"] is True
    assert row["promotable"] is True


def test_a_compile_row_equal_to_the_baseline_neither_beats_it_nor_is_promotable(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)

    row = _compile_row(template_vault, BASELINE)

    assert row["beats_baseline"] is False
    assert row["promotable"] is False


# --- with a band in use on the topic -------------------------------------------------------


def test_a_gain_inside_the_band_does_not_beat_the_baseline(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    row = _variant_row(template_vault, BASELINE + INSIDE_THE_NOISE, raced_against=BASELINE)

    assert row["beats_baseline"] is False


def test_a_gain_beyond_the_band_beats_the_baseline(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    row = _variant_row(template_vault, BASELINE + BEYOND_THE_NOISE, raced_against=BASELINE)

    assert row["beats_baseline"] is True


def test_a_band_measured_on_another_golden_set_is_not_in_use(template_vault: Path) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault, golden_in_force="b" * len(GOLDEN))

    row = _variant_row(template_vault, BASELINE + INSIDE_THE_NOISE, raced_against=BASELINE)

    assert row["beats_baseline"] is True


def test_a_row_raced_against_another_reference_is_judged_against_it_under_the_band(
    template_vault: Path,
) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    row = _variant_row(template_vault, BASELINE, raced_against=BASELINE - INSIDE_THE_NOISE)

    assert row["baseline"] == BASELINE - INSIDE_THE_NOISE
    assert row["beats_baseline"] is False


@pytest.mark.parametrize("gain", [INSIDE_THE_NOISE, BEYOND_THE_NOISE], ids=["inside", "beyond"])
def test_a_compile_row_never_takes_the_band(template_vault: Path, gain: float) -> None:
    set_by_hand(template_vault, BASELINE)
    put_a_band_in_use(template_vault)

    row = _compile_row(template_vault, BASELINE + gain)

    assert row["beats_baseline"] is True
    assert row["promotable"] is True
