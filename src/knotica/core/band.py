"""The topic's band: the run-to-run spread of one evaluation's scalar a person put into
use, the multiples stored with it, and whether it applies to a comparison now.

A band is stored beside the baseline it was measured against and is a value: putting
measurements into use again replaces it whole. Whether it is in use is derived on each
read, never stored, so a replaced golden set or another instrument under the baseline
takes it out of use at once. This module is also the one place a member's comparison
is assembled (which band, which multiples, how many runs) and the one place a band is
rendered for a report, so no surface can show a band another would not.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal, assert_never

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from knotica.core.comparison import (
    MAX_MULTIPLE,
    MEMBER_RULES,
    MIN_MULTIPLE,
    BandUse,
    Comparison,
    Member,
)

__all__ = [
    "Band",
    "BandStatus",
    "InUse",
    "Multiples",
    "NoBand",
    "READING_RUNS",
    "Stale",
    "StaleReason",
    "band_status",
    "comparison_for",
    "parse_stored_band",
    "render_band",
]

_LOGGER = logging.getLogger(__name__)

#: A spread estimated from fewer repeats is too rough to set a gate by.
MIN_BAND_REPEATS = 5
#: Every member's reading is a single evaluation.
READING_RUNS = 1
#: A threshold a member's outcome does not turn on takes any valid multiple; this one.
_UNUSED_MULTIPLE = MIN_MULTIPLE

Multiple = Annotated[float, Field(ge=MIN_MULTIPLE, le=MAX_MULTIPLE, allow_inf_nan=False)]
MultipleName = Literal["better", "worse", "alarm"]


class Multiples(BaseModel):
    """How many standard errors of the comparison each kind of threshold sits at.

    ``better`` is the margin to be better; ``worse`` the margin to be worse at a one-time
    gate; ``alarm`` the margin of the comparisons made on every pass, where false alarms
    add up. Validated when built and again whenever a stored band holding them is.
    """

    # "always" makes a band re-check multiples built with ``model_construct``.
    model_config = ConfigDict(frozen=True, revalidate_instances="always")

    better: Multiple = 2.0
    worse: Multiple = 2.0
    alarm: Multiple = 3.0

    def named(self, name: MultipleName) -> float:
        """The multiple a member's row names."""
        match name:
            case "better":
                return self.better
            case "worse":
                return self.worse
            case "alarm":
                return self.alarm
            case _:
                assert_never(name)


class Band(BaseModel):
    """The band a person put into use, as stored in the topic's loop state."""

    model_config = ConfigDict(frozen=True)

    spread: float = Field(gt=0, allow_inf_nan=False)
    repeats: int = Field(ge=MIN_BAND_REPEATS)
    questions: int = Field(ge=1)
    measurement_ids: tuple[str, ...] = Field(min_length=1)
    harness_version: str
    golden_manifest_sha: str = Field(min_length=1)
    adopted_at: datetime
    multiples: Multiples

    @field_validator("measurement_ids")
    @classmethod
    def _unique_and_sorted(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(ids)) != len(ids):
            raise ValueError(f"measurement_ids must not name a measurement twice, got {ids}")
        return tuple(sorted(ids))

    @field_validator("adopted_at")
    @classmethod
    def _in_utc(cls, adopted_at: datetime) -> datetime:
        if adopted_at.utcoffset() is None:
            raise ValueError(f"adopted_at must carry its time zone, got {adopted_at}")
        return adopted_at.astimezone(UTC)


def parse_stored_band(raw: object) -> Band | None:
    """The stored band, or None when there is none or it is malformed.

    A malformed band is read as no band, with a warning, so it never makes the rest of
    the loop state (its baseline above all) unreadable.
    """
    if raw is None:
        return None
    try:
        return Band.model_validate(raw)
    except ValidationError as error:
        _LOGGER.warning("the stored band is malformed and is read as no band: %s", error)
        return None


# --- whether the band applies -----------------------------------------------------

StaleReason = Literal["instrument", "golden set"]


@dataclass(frozen=True)
class InUse:
    band: Band


@dataclass(frozen=True)
class Stale:
    band: Band
    reason: StaleReason


@dataclass(frozen=True)
class NoBand:
    pass


BandStatus = InUse | Stale | NoBand


def band_status(
    band: Band | None, baseline_harness_version: str | None, golden_in_force: str | None
) -> BandStatus:
    """In use when the band was measured on the golden set in force and on the baseline's
    instrument; stale otherwise, naming the golden set first. An unknown side (None)
    counts as different: unknown is not sameness."""
    if band is None:
        return NoBand()
    if golden_in_force is None or golden_in_force != band.golden_manifest_sha:
        return Stale(band, "golden set")
    if baseline_harness_version is None or baseline_harness_version != band.harness_version:
        return Stale(band, "instrument")
    return InUse(band)


# --- the one assembly of a member's comparison ------------------------------------


def comparison_for(
    member: Member,
    *,
    reading: float,
    reference: float,
    reference_runs: int,
    status: BandStatus,
    compile_row: bool = False,
) -> Comparison:
    """The comparison a member decides: the spread of the band in use only when its row
    lets a band apply, the multiples its row names (the band's, else the defaults), a
    one-run reading against a reference averaging ``reference_runs``. ``compile_row``
    is read only by a row whose band applies except on a compile's row; any other member
    refuses it, since a flag no row reads would be ignored without a word."""
    rule = MEMBER_RULES[member]
    if compile_row and rule.band != "except_compile_row":
        raise ValueError(
            f"{member.value} has no compile row to tell apart (its band use is {rule.band!r})"
        )
    in_use = status.band if isinstance(status, InUse) else None
    multiples = in_use.multiples if in_use is not None else Multiples()
    applied = in_use if in_use is not None and _applies(rule.band, compile_row) else None
    return Comparison(
        reading=reading,
        reference=reference,
        reading_runs=READING_RUNS,
        reference_runs=reference_runs,
        sigma=applied.spread if applied is not None else None,
        worse_multiple=_threshold(multiples, rule.worse_multiple),
        better_multiple=_threshold(multiples, rule.better_multiple),
    )


def _applies(use: BandUse, compile_row: bool) -> bool:
    match use:
        case "applies":
            return True
        case "never":
            return False
        case "except_compile_row":
            return not compile_row
        case _:
            assert_never(use)


def _threshold(multiples: Multiples, name: MultipleName | None) -> float:
    return _UNUSED_MULTIPLE if name is None else multiples.named(name)


# --- the one rendering ------------------------------------------------------------


def render_band(status: BandStatus) -> dict[str, object]:
    """The ``band`` object every report shows: the state alone when there is none, never
    a spread of zero; the band's fields otherwise, with the reason when stale."""
    match status:
        case NoBand():
            return {"state": "none"}
        case InUse(band):
            return {"state": "in_use", **_band_fields(band)}
        case Stale(band, reason):
            return {"state": "stale", "reason": reason, **_band_fields(band)}
        case _:
            assert_never(status)


def _band_fields(band: Band) -> dict[str, object]:
    stored = band.model_dump(mode="json")
    return {
        "spread": stored["spread"],
        "repeats": stored["repeats"],
        "questions": stored["questions"],
        "measurements": stored["measurement_ids"],
        "harness_version": stored["harness_version"],
        "golden_manifest_sha": stored["golden_manifest_sha"],
        "adopted_at": stored["adopted_at"],
        "multiples": stored["multiples"],
    }
