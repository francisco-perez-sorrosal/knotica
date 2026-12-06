"""Read the human-touch metric off a status or inbox surface.

Unbound until a binding step: the spec fixes the four numbers every surface
reports (human touches, attributed changes, unattributed changes, touches per
merged change), when the metric reads as unavailable, and that the inbox says
plainly when no change is attributed yet. Where and how each surface prints
them is design, so this driver raises until it is bound to that design.
"""

from __future__ import annotations

from dataclasses import dataclass

from drivers import UnboundDriverError
from drivers.entry_points import SurfaceOutput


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
    raise UnboundDriverError(
        f"unbound: where and in what shape {surface!r} reports human touches, attributed "
        "changes, unattributed changes and touches per merged change (or reports the "
        "metric as unavailable) is not designed yet"
    )


def says_no_change_is_attributed_yet(surface: str, output: SurfaceOutput) -> bool:
    """Whether the inbox surface states plainly that no change is attributed yet."""
    raise UnboundDriverError(
        f"unbound: how {surface!r} states plainly that no change in the vault is "
        "attributed yet is not designed yet"
    )
