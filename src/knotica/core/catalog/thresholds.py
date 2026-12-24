"""The one declaration of the numbers the check applies, with the two records they come from.

``.ai-state/measurements/CATALOG_COVER_SHARE.md`` fixes the cover share. The catalog's falsifier,
``.ai-state/measurements/CATALOG_FALSIFIER.md``, gives the close threshold: its reading set a cover
threshold, which the check no longer applies as such, and it fixes the fraction of it that is close.
No other module states any of these numbers; every answer of the check states the two it applied.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

# The share of a question's content words, by weight, at which an entry covers the question, as
# CATALOG_COVER_SHARE.md fixes it.
COVER_SHARE = 0.6

# The close threshold is the falsifier's cover threshold times this, as that record fixes it.
CLOSE_FRACTION = 0.5

# The cover threshold the falsifier record's first reading set on the calibration half, at 100 pages.
COVER = 2.8935


class Level(StrEnum):
    """How well an entry covers a question; one that neither covers nor is close has no level."""

    COVERS = "covers"
    CLOSE = "close"


@dataclass(frozen=True, slots=True)
class Thresholds:
    """The share at which an entry covers a question, and the score at which another is close."""

    cover_share: float
    close: float

    def __post_init__(self) -> None:
        # Written so that NaN, which compares false with everything, is refused as well.
        if not 0 < self.cover_share <= 1:
            raise ValueError(
                f"the cover share must be above zero and at most one, not {self.cover_share!r}"
            )
        if not self.close > 0:
            raise ValueError(f"the close threshold must be above zero, not {self.close!r}")

    def level_of(self, share: float, score: float) -> Level | None:
        """The level ``share`` or else ``score`` reaches, or ``None`` when neither reaches one."""
        if share >= self.cover_share:
            return Level.COVERS
        if score >= self.close:
            return Level.CLOSE
        return None


THRESHOLDS = Thresholds(COVER_SHARE, COVER * CLOSE_FRACTION)
