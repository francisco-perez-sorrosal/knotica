"""Quotations: what a page offers as a source's own words is in that source."""

from __future__ import annotations

from knotica.core.floors.change import Change
from knotica.core.floors.verdict import FloorResult

__all__ = ["check"]


def check(change: Change) -> FloorResult:
    """Judge the quotations of the topic that the change adds or alters.

    Not built yet: it raises, which the judge reads as doubtful, so it passes nothing.
    """
    raise NotImplementedError
