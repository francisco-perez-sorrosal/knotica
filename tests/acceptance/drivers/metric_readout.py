"""Read the human-touch metric off a status or inbox surface.

The metric is four numbers: human touches, attributed changes, unattributed
changes and touches per merged change. The JSON surfaces carry them in a
top-level ``human_touch`` block, measured or unavailable. The text surfaces
print one line, ``Human touches per merged change: 0.67 (2 touches over 3
attributed changes; 1 unattributed)``, which reads ``no change is attributed
yet (N unattributed)`` when nothing is attributed and ``unavailable (history
could not be read)`` when the history cannot be read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from drivers.entry_points import (
    STATUS_JSON,
    WIKI_STATUS_ATTENTION,
    WIKI_STATUS_SUMMARY,
    SurfaceOutput,
)

JSON_SURFACES = (STATUS_JSON, WIKI_STATUS_SUMMARY, WIKI_STATUS_ATTENTION)

METRIC_LINE = re.compile(r"Human touches per merged change: (?P<reading>.+)")
MEASURED = re.compile(
    r"(?P<ratio>\d+(?:\.\d+)?) \((?P<touches>\d+) touches? over "
    r"(?P<attributed>\d+) attributed changes?; (?P<unattributed>\d+) unattributed\)"
)
NO_CHANGE_ATTRIBUTED = re.compile(
    r"no change is attributed yet \((?P<unattributed>\d+) unattributed\)"
)
UNAVAILABLE_READING = "unavailable (history could not be read)"


@dataclass(frozen=True)
class MetricReading:
    """The four numbers; ``touches_per_merged_change`` is ``None`` when it reads empty."""

    human_touches: int
    attributed_changes: int
    unattributed_changes: int
    touches_per_merged_change: float | None


UNAVAILABLE = "unavailable"


def read_metric(surface: str, output: SurfaceOutput) -> MetricReading | str:
    """The surface's metric, or ``UNAVAILABLE`` when the surface reports it unavailable."""
    if surface in JSON_SURFACES:
        return _read_block(surface, output)
    reading = _metric_line(surface, output)
    if reading == UNAVAILABLE_READING:
        return UNAVAILABLE
    if (empty := NO_CHANGE_ATTRIBUTED.fullmatch(reading)) is not None:
        return MetricReading(0, 0, int(empty["unattributed"]), None)
    measured = MEASURED.fullmatch(reading)
    assert measured is not None, f"{surface!r} prints a metric line nobody can read: {reading!r}"
    return MetricReading(
        int(measured["touches"]),
        int(measured["attributed"]),
        int(measured["unattributed"]),
        float(measured["ratio"]),
    )


def says_no_change_is_attributed_yet(surface: str, output: SurfaceOutput) -> bool:
    """Whether the inbox surface states plainly that no change is attributed yet."""
    if surface in JSON_SURFACES:
        reading = _read_block(surface, output)
        return isinstance(reading, MetricReading) and reading.attributed_changes == 0
    return NO_CHANGE_ATTRIBUTED.fullmatch(_metric_line(surface, output)) is not None


def _read_block(surface: str, output: SurfaceOutput) -> MetricReading | str:
    block = output.body.get("human_touch")
    assert block is not None, f"{surface!r} reports no human_touch block: {sorted(output.body)}"
    if block["state"] == "unavailable":
        return UNAVAILABLE
    return MetricReading(
        block["touches"],
        block["attributed_changes"],
        block["unattributed_changes"],
        block["touches_per_change"],
    )


def _metric_line(surface: str, output: SurfaceOutput) -> str:
    found = METRIC_LINE.search(output.body)
    assert found is not None, f"{surface!r} prints no metric line:\n{output.body}"
    return found["reading"].strip()
