"""The one declaration of the cover threshold and the close fraction, with the record they come from.

The record is the catalog's falsifier, ``.ai-state/measurements/CATALOG_FALSIFIER.md``: it fixes
the close fraction before any reading, and its reading on the calibration half sets the cover
threshold the check applies. No other module states either number; every answer of the check
states both thresholds it applied.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

# The close threshold is the cover threshold times this, as the falsifier's record fixes it.
CLOSE_FRACTION = 0.5

# Provisional: the falsifier record's first reading replaces this value with the cover threshold
# it measures on the calibration half.
COVER = 1.0


class Level(StrEnum):
    """How well an entry covers a question; an entry below the close threshold has no level."""

    COVERS = "covers"
    CLOSE = "close"


@dataclass(frozen=True, slots=True)
class Thresholds:
    """The cover threshold and the close threshold it implies."""

    cover: float

    def __post_init__(self) -> None:
        # Written so that NaN, which compares false with everything, is refused as well.
        if not self.cover > 0:
            raise ValueError(f"the cover threshold must be above zero, not {self.cover!r}")

    @property
    def close(self) -> float:
        return self.cover * CLOSE_FRACTION

    def level_of(self, score: float) -> Level | None:
        """The level ``score`` reaches, or ``None`` below the close threshold."""
        if score >= self.cover:
            return Level.COVERS
        if score >= self.close:
            return Level.CLOSE
        return None


THRESHOLDS = Thresholds(COVER)
