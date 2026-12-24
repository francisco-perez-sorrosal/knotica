"""The cover share and the close threshold: each number declared once, and the levels they give.

An entry covers a question when its share is at or above the cover share, which its own record
fixes. One that does not is close when its score is at or above the close threshold, which is the
falsifier record's cover threshold times the fraction that record fixes; below it the entry has no
level at all and is not listed.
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
    COVER_SHARE,
    THRESHOLDS,
    Level,
    Thresholds,
)

REPOSITORY = Path(__file__).resolve().parents[3]
RECORD = REPOSITORY / ".ai-state" / "measurements" / "CATALOG_FALSIFIER.md"
SHARE_RECORD = REPOSITORY / ".ai-state" / "measurements" / "CATALOG_COVER_SHARE.md"


def test_the_close_threshold_is_half_of_the_falsifiers_cover_threshold() -> None:
    assert THRESHOLDS.close == COVER * 0.5
    assert CLOSE_FRACTION == 0.5


@pytest.mark.parametrize("cover_share", [0.0, -1.0, 1.0001, math.nan])
def test_a_cover_share_that_is_not_above_zero_and_at_most_one_is_refused(
    cover_share: float,
) -> None:
    with pytest.raises(ValueError, match="cover share must be above zero and at most one"):
        Thresholds(cover_share, 1.0)


@pytest.mark.parametrize("close", [0.0, -1.0, math.nan])
def test_a_close_threshold_that_is_not_above_zero_is_refused(close: float) -> None:
    with pytest.raises(ValueError, match="close threshold must be above zero"):
        Thresholds(0.6, close)


@pytest.mark.parametrize(
    ("share", "score", "level"),
    [
        (0.6, 1.0, Level.COVERS),
        (0.6001, 0.0, Level.COVERS),
        (1.0, 1000.0, Level.COVERS),
        (0.5999, 1000.0, Level.CLOSE),
        (0.0, 1.0, Level.CLOSE),
        (0.5999, 1.0001, Level.CLOSE),
        (0.5999, 0.9999, None),
        (0.0, 0.0, None),
    ],
)
def test_a_share_at_the_cut_covers_else_a_score_at_close_is_close_and_nothing_below(
    share: float, score: float, level: Level | None
) -> None:
    assert Thresholds(0.6, 1.0).level_of(share, score) is level


def test_the_two_levels_are_spelled_as_the_answer_spells_them() -> None:
    assert [str(level) for level in Level] == ["covers", "close"]


def test_the_check_applies_the_declared_cover_share_and_the_declared_fraction_of_cover() -> None:
    assert THRESHOLDS == Thresholds(COVER_SHARE, COVER * CLOSE_FRACTION)
    assert THRESHOLDS.cover_share == COVER_SHARE
    assert THRESHOLDS.close == COVER * CLOSE_FRACTION


def test_the_declared_cover_share_is_the_one_its_record_fixes() -> None:
    found = re.search(r"\| Cover share \| (\d+\.\d+) \|", SHARE_RECORD.read_text(encoding="utf-8"))

    assert found, "the record's parameters state no cover share as a number"
    assert COVER_SHARE == float(found.group(1))


def test_the_close_fraction_is_the_one_the_falsifiers_record_fixes() -> None:
    record = RECORD.read_text(encoding="utf-8")

    assert "| Close fraction | one half:" in record
    assert CLOSE_FRACTION == 1 / 2


def test_the_declared_cover_is_the_first_decimal_the_record_gives_after_cover_threshold() -> None:
    record = RECORD.read_text(encoding="utf-8")

    found = re.search(r"(?i)cover threshold[^.\n]{0,60}?(\d+\.\d+)", record)

    assert found, "the record's reading states no cover threshold as a number"
    assert COVER == float(found.group(1))


def test_thresholds_are_values_that_compare_by_their_two_numbers() -> None:
    assert Thresholds(0.5, 1.5) == Thresholds(0.5, 1.5)
    assert Thresholds(0.5, 1.5) != Thresholds(0.6, 1.5)
    assert Thresholds(0.5, 1.5) != Thresholds(0.5, 2.5)
    with pytest.raises(AttributeError):
        Thresholds(0.5, 1.5).cover_share = 0.7  # type: ignore[misc]


def test_the_module_declares_each_number_once_and_reaches_no_other_knotica_module() -> None:
    source = Path(thresholds.__file__).read_text(encoding="utf-8")

    assert "import knotica" not in source and "from knotica" not in source
    declared = ("COVER = ", "CLOSE_FRACTION = ", "COVER_SHARE = ")
    assert [source.count(each) for each in declared] == [1, 1, 1]
