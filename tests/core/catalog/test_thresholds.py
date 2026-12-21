"""The cover threshold and the close fraction: declared once, and the level each gives a score.

An entry covers a question at or above the cover threshold and is close at or above the close
threshold, which is the cover threshold times the fraction the falsifier's record fixes; below
the close threshold it has no level at all and is not listed.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from knotica.core.catalog import thresholds
from knotica.core.catalog.thresholds import (
    CLOSE_FRACTION,
    COVER,
    THRESHOLDS,
    Level,
    Thresholds,
)

REPOSITORY = Path(__file__).resolve().parents[3]
RECORD = REPOSITORY / ".ai-state" / "measurements" / "CATALOG_FALSIFIER.md"


def test_the_close_threshold_is_half_of_the_cover_threshold() -> None:
    assert Thresholds(3.0).close == 1.5
    assert Thresholds(0.002).close == 0.001
    assert CLOSE_FRACTION == 0.5


@pytest.mark.parametrize("cover", [0.0, -1.0, math.nan])
def test_a_cover_threshold_that_is_not_above_zero_is_refused(cover: float) -> None:
    with pytest.raises(ValueError, match="above zero"):
        Thresholds(cover)


@pytest.mark.parametrize(
    ("score", "level"),
    [
        (2.0, Level.COVERS),
        (2.0001, Level.COVERS),
        (1000.0, Level.COVERS),
        (1.9999, Level.CLOSE),
        (1.0, Level.CLOSE),
        (1.0001, Level.CLOSE),
        (0.9999, None),
        (0.0, None),
    ],
)
def test_a_score_is_covers_at_or_above_cover_close_at_or_above_close_and_nothing_below(
    score: float, level: Level | None
) -> None:
    assert Thresholds(2.0).level_of(score) is level


def test_the_two_levels_are_spelled_as_the_answer_spells_them() -> None:
    assert [str(level) for level in Level] == ["covers", "close"]


def test_the_threshold_the_check_applies_is_the_declared_cover_with_the_declared_fraction() -> None:
    assert THRESHOLDS == Thresholds(COVER)
    assert THRESHOLDS.cover == COVER
    assert THRESHOLDS.close == COVER * CLOSE_FRACTION
    assert COVER > 0


def test_the_close_fraction_is_the_one_the_falsifiers_record_fixes() -> None:
    record = RECORD.read_text(encoding="utf-8")

    assert "| Close fraction | one half:" in record
    assert CLOSE_FRACTION == 1 / 2


def test_the_declared_cover_is_the_first_decimal_the_record_gives_after_cover_threshold() -> None:
    record = RECORD.read_text(encoding="utf-8")

    found = re.search(r"(?i)cover threshold[^.\n]{0,60}?(\d+\.\d+)", record)

    assert found, "the record's reading states no cover threshold as a number"
    assert COVER == float(found.group(1))
    assert THRESHOLDS.cover == COVER


def test_thresholds_are_values_that_compare_by_their_cover() -> None:
    assert Thresholds(1.5) == Thresholds(1.5)
    assert Thresholds(1.5) != Thresholds(2.5)
    with pytest.raises(AttributeError):
        Thresholds(1.5).cover = 3.0  # type: ignore[misc]


def test_the_module_declares_both_numbers_and_reaches_no_other_knotica_module() -> None:
    source = Path(thresholds.__file__).read_text(encoding="utf-8")

    assert "import knotica" not in source and "from knotica" not in source
    assert source.count("COVER = ") == 1 and source.count("CLOSE_FRACTION = ") == 1
