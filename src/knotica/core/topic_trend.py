"""A topic's trend: the newest evaluation record against the one before it.

The trend is the comparison's ``topic_trend`` member. Four reasons come first, in the order
they are checked, because each one means the two scalars are not two readings of one thing
on one instrument: no record, one record, two records that cannot be set side by side, a
band that is not in use under their harness. Only then is the comparison assembled where
every member's is (``band.comparison_for``) and decided by the one decision, so the margin
is the band's alarm multiple times its spread times the square root of two (one run each
side), and a difference exactly on it is ``level``.

The module reads nothing. Its caller reads the two records and each generation's dataset
digest (``None`` when the generation's manifest is missing, unreadable or names none) and
hands them over, so the same inputs always give the same trend.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, assert_never

from knotica.core.band import BandStatus, InUse, comparison_for
from knotica.core.comparison import Member, Verdict, decide
from knotica.core.records.metrics import MetricsRecord

__all__ = [
    "Direction",
    "Known",
    "Trend",
    "TrendInputs",
    "TrendReason",
    "Unknown",
    "decide_trend",
    "render_trend",
]

#: Reference and reading are each one evaluation.
ONE_RUN = 1


class Direction(StrEnum):
    RISING = "rising"
    FALLING = "falling"
    LEVEL = "level"
    UNKNOWN = "unknown"


class TrendReason(StrEnum):
    """Why a trend is unknown, in the order the reasons are checked."""

    NO_RECORD = "no_record"
    ONE_RECORD = "one_record"
    NOT_COMPARABLE = "not_comparable"
    NO_BAND = "no_band"


KnownDirection = Literal[Direction.RISING, Direction.FALLING, Direction.LEVEL]


@dataclass(frozen=True)
class Known:
    """A trend with a direction, and so with no reason."""

    direction: KnownDirection


@dataclass(frozen=True)
class Unknown:
    """A trend that is not told, always with the one reason it is not."""

    reason: TrendReason


Trend = Known | Unknown


@dataclass(frozen=True, kw_only=True)
class TrendInputs:
    """What the decision reads: the newest evaluation record, the one before it (each
    ``None`` when the topic has none), the dataset digest of each generation, and the
    band as the topic's loop state and golden set leave it."""

    newest: MetricsRecord | None
    previous: MetricsRecord | None
    newest_digest: str | None
    previous_digest: str | None
    band: BandStatus


def decide_trend(inputs: TrendInputs) -> Trend:
    newest, previous = inputs.newest, inputs.previous
    if newest is None:
        return Unknown(TrendReason.NO_RECORD)
    if previous is None:
        return Unknown(TrendReason.ONE_RECORD)
    if not _comparable(inputs, newest, previous):
        return Unknown(TrendReason.NOT_COMPARABLE)
    if not _in_use_under(inputs.band, newest.harness_version):
        return Unknown(TrendReason.NO_BAND)
    comparison = comparison_for(
        Member.TOPIC_TREND,
        reading=newest.scalar,
        reference=previous.scalar,
        reference_runs=ONE_RUN,
        status=inputs.band,
    )
    return Known(_direction_of(decide(comparison)))


def render_trend(trend: Trend) -> dict[str, object]:
    """The answer's ``trend``: a known direction alone, or ``unknown`` with its reason."""
    match trend:
        case Known(direction=direction):
            return {"direction": direction.value}
        case Unknown(reason=reason):
            return {"direction": Direction.UNKNOWN.value, "reason": reason.value}
        case _:
            assert_never(trend)


def _comparable(inputs: TrendInputs, newest: MetricsRecord, previous: MetricsRecord) -> bool:
    """One instrument and one golden set: the same harness version and the same dataset
    digest, both of them read."""
    return (
        newest.harness_version == previous.harness_version
        and inputs.newest_digest is not None
        and inputs.newest_digest == inputs.previous_digest
    )


def _in_use_under(band: BandStatus, harness_version: str) -> bool:
    return isinstance(band, InUse) and band.band.harness_version == harness_version


def _direction_of(verdict: Verdict) -> KnownDirection:
    match verdict:
        case Verdict.BETTER:
            return Direction.RISING
        case Verdict.WORSE:
            return Direction.FALLING
        case Verdict.WITHIN_NOISE:
            return Direction.LEVEL
        case _:
            assert_never(verdict)
