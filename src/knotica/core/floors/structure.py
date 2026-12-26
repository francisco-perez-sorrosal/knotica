"""Structure: a change brings the topic no lint finding it did not have."""

from __future__ import annotations

from knotica.core.floors.change import Change
from knotica.core.floors.verdict import FloorResult

__all__ = ["check"]


def check(change: Change) -> FloorResult:
    """Compare the topic's lint findings on the base with those after the change.

    Not built yet: it raises, which the judge reads as doubtful, so it passes nothing.
    """
    raise NotImplementedError
