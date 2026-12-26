"""The one judge: a change in, the verdict of the four floors and the sizes out.

It is pure, so whoever asks it of one change gets one answer. Every floor is asked whatever the
others answer. A floor or a measure that fails is held to itself: the floor asks for a person to
look, a failed measure leaves the sizes unknown and makes the verdict ask, and the rest stands.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace

from knotica.core.floors import preservation, quotations, sizes, structure, traceability
from knotica.core.floors.change import Change
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome, Sizes, Verdict
from knotica.core.vault_layout import topic_of

__all__ = ["FLOOR_CHECKS", "FloorCheck", "judge", "unreadable_verdict"]

FloorCheck = Callable[[Change], FloorResult]

#: The check of each floor. The judge looks it up here at every call, so a check can be stood
#: in for one floor alone.
FLOOR_CHECKS: dict[Floor, FloorCheck] = {
    Floor.TRACEABILITY: traceability.check,
    Floor.QUOTATIONS: quotations.check,
    Floor.STRUCTURE: structure.check,
    Floor.SOURCE_PRESERVATION: preservation.check,
}

_UNMEASURED = Sizes(pages=(), before=None, after=None)


def judge(change: Change) -> Verdict:
    """The verdict of one change to one topic."""
    return _verdict(
        change.topic,
        commit=change.after.commit,
        base=change.base.commit,
        results={floor: _asked(floor, change) for floor in Floor},
        measured=_measured(change),
        not_judged=_of_other_topics(change),
    )


def unreadable_verdict(topic: str, *, commit: str, base: str, reason: str) -> Verdict:
    """The verdict of a change that cannot be read at all: every floor doubtful for ``reason``."""
    doubt = _doubtful("the change", reason)
    return _verdict(
        topic,
        commit=commit,
        base=base,
        results=dict.fromkeys(Floor, doubt),
        measured=_UNMEASURED,
    )


def _verdict(
    topic: str,
    *,
    commit: str,
    base: str,
    results: Mapping[Floor, FloorResult],
    measured: Sizes,
    not_judged: tuple[str, ...] = (),
) -> Verdict:
    return Verdict(
        topic=topic,
        commit=commit,
        base=base,
        traceability=results[Floor.TRACEABILITY],
        quotations=results[Floor.QUOTATIONS],
        structure=results[Floor.STRUCTURE],
        source_preservation=results[Floor.SOURCE_PRESERVATION],
        sizes=measured,
        not_judged=not_judged,
    )


def _asked(floor: Floor, change: Change) -> FloorResult:
    try:
        return FLOOR_CHECKS[floor](change)
    except Exception as error:  # whatever one floor raises is a doubt about that floor alone
        return _doubtful(floor.value, _raised("the floor", error))


def _measured(change: Change) -> Sizes:
    try:
        return sizes.measure(change)
    except Exception as error:  # sizes fail no floor: they are unknown, never zero, and a doubt
        return replace(_UNMEASURED, fault=_raised("the size measure", error))


def _raised(what: str, error: Exception) -> str:
    """The fault by its type alone: a message may hold a path, and one change must read the
    same anywhere."""
    return f"{what} raised {type(error).__name__}"


def _doubtful(about: str, reason: str) -> FloorResult:
    """A floor that examined nothing and asks for a look."""
    return FloorResult(examined=0, findings=(Finding(Outcome.DOUBTFUL, None, about, reason),))


def _of_other_topics(change: Change) -> tuple[str, ...]:
    """The pages and stored sources of other topics that the change touches, sorted."""
    others = {topic_of(path) for path in change.touched_paths} - {"", change.topic}
    theirs = {
        path
        for snapshot in (change.base, change.after)
        for topic in others
        for path in (*snapshot.pages(topic), *snapshot.sources(topic))
    }
    return tuple(path for path in change.touched_paths if path in theirs)
