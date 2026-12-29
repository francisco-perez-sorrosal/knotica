"""``knotica improve`` -- measure a topic, optimize its program, promote it.

The lane parser for Improve. It owns no behavior: the nine member modules
register their own parsers one level deeper, unchanged, and this module only
names the lane and routes to them.

Twelve commands land here, from nine modules -- ``compile`` contributes both
``compile`` and ``promote``, ``datasets`` contributes ``bootstrap-train``
and ``freeze``, ``session_layer`` contributes ``hot`` and ``progress``,
``goals`` contributes ``goals`` (with its ``check`` beneath it),
``work_session`` contributes ``session`` (with its ``claim`` and ``end``), and
``floors`` contributes ``floors`` (with its ``replay`` and ``switch``
beneath it).
The modules that bring two leaves drop their own group level on the way in:
once the lane is named, ``datasets`` and ``compile`` add nothing a reader
could not already infer, and the verbs are unique within the lane.
"""

from __future__ import annotations

from knotica.cli.common import LaneCommand

__all__ = ["configure", "run"]

_LANE = LaneCommand(
    lane="improve",
    summary="measure a topic, optimize its query program, promote the result",
    members=(
        "eval",
        "loop",
        "compile",
        "datasets",
        "diagnose",
        "session_layer",
        "goals",
        "work_session",
        "floors",
    ),
)

configure = _LANE.configure
run = _LANE.run
