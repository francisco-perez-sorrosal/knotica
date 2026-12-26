"""Traceability: every claim a change adds or alters can be followed to a stored source."""

from __future__ import annotations

from knotica.core.floors.change import Change
from knotica.core.floors.verdict import FloorResult

__all__ = ["check"]


def check(change: Change) -> FloorResult:
    """Judge the claims of the topic that the change adds or alters.

    Not built yet: it raises, which the judge reads as doubtful, so it passes nothing.
    """
    raise NotImplementedError
