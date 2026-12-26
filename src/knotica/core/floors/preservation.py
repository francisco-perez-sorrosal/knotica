"""Source preservation: no stored source is lost from the topic's pages, or damaged."""

from __future__ import annotations

from knotica.core.floors.change import Change
from knotica.core.floors.verdict import FloorResult

__all__ = ["check"]


def check(change: Change) -> FloorResult:
    """Judge the topic's stored sources on the base against what the change leaves.

    Not built yet: it raises, which the judge reads as doubtful, so it passes nothing.
    """
    raise NotImplementedError
