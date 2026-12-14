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

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal, assert_never

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from knotica.core.comparison import (
    MAX_MULTIPLE,
    MEMBER_RULES,
    MIN_MULTIPLE,
    BandUse,
    Comparison,
    Member,
    MemberRule,
)
from knotica.core.noise_stats import QUALITY_WEIGHT

__all__ = [
    "Band",
    "BandStatus",
    "CanaryBand",
    "CanaryBandStatus",
    "CanaryBaseline",
    "CanaryInUse",
    "CanaryNoBand",
    "CanaryStale",
    "CanaryStaleReason",
    "CanaryState",
    "InUse",
    "Multiples",
    "NoBand",
    "READING_RUNS",
    "Stale",
    "StaleReason",
    "band_status",
    "canary_band_status",
    "comparison_for",
    "parse_canary_state",
    "parse_stored_band",
    "render_band",
    "render_canary_band",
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


def _sorted_unique(ids: tuple[str, ...]) -> tuple[str, ...]:
    if len(set(ids)) != len(ids):
        raise ValueError(f"measurement_ids must not name a measurement twice, got {ids}")
    return tuple(sorted(ids))


def _in_utc(moment: datetime) -> datetime:
    if moment.utcoffset() is None:
        raise ValueError(f"adopted_at must carry its time zone, got {moment}")
    return moment.astimezone(UTC)


#: The measurements a band or a baseline rests on: at least one, each once, sorted.
MeasurementIds = Annotated[tuple[str, ...], Field(min_length=1), AfterValidator(_sorted_unique)]
UtcDatetime = Annotated[datetime, AfterValidator(_in_utc)]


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
    measurement_ids: MeasurementIds
    harness_version: str
    golden_manifest_sha: str = Field(min_length=1)
    adopted_at: UtcDatetime
    multiples: Multiples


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
    status: BandStatus | CanaryBandStatus,
    compile_row: bool = False,
) -> Comparison:
    """The comparison a member decides: the spread of the band in use only when its row
    lets a band apply, the multiples its row names (the band's, else the defaults), a
    one-run reading against a reference averaging ``reference_runs``.

    ``status`` is the main band's or the canary's according to what the row reads; a
    status of the other kind is refused, naming the member, since a canary reading
    decided under the main band's spread (or the reverse) would pass in silence. A row
    that reads the main set's answer quality takes the main band's spread divided by the
    weight answer quality carries in the scalar, so the spread is in its own units.
    ``compile_row`` is read only by a row whose band applies except on a compile's row;
    any other member refuses it, since a flag no row reads would be ignored without a word.
    """
    rule = MEMBER_RULES[member]
    if compile_row and rule.band != "except_compile_row":
        raise ValueError(
            f"{member.value} has no compile row to tell apart (its band use is {rule.band!r})"
        )
    band = _band_in_use(member, rule, status)
    multiples = band.multiples if band is not None else Multiples()
    applied = band if band is not None and _applies(rule.band, compile_row) else None
    return Comparison(
        reading=reading,
        reference=reference,
        reading_runs=READING_RUNS,
        reference_runs=reference_runs,
        sigma=_spread_in_units_read(rule, applied) if applied is not None else None,
        worse_multiple=_threshold(multiples, rule.worse_multiple),
        better_multiple=_threshold(multiples, rule.better_multiple),
    )


def _band_in_use(
    member: Member, rule: MemberRule, status: BandStatus | CanaryBandStatus
) -> Band | CanaryBand | None:
    reads_canary = rule.reads == "canary"
    if reads_canary != isinstance(status, CanaryInUse | CanaryStale | CanaryNoBand):
        kind = "canary" if reads_canary else "main"
        raise ValueError(f"{member.value} reads the {kind} band, and was given the other's status")
    return status.band if isinstance(status, InUse | CanaryInUse) else None


def _spread_in_units_read(rule: MemberRule, band: Band | CanaryBand) -> float:
    return band.spread / QUALITY_WEIGHT if rule.reads == "main-answers" else band.spread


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


# --- the canary's band, baseline and state ----------------------------------------
#
# Beside the main band rather than in ``records``: the status reads a state, and ``core``
# may not import the seal that knows the set in force, so the caller passes that set's
# manifest sha.

CanaryStaleReason = Literal["canary-set", "baseline"]


class CanaryBand(BaseModel):
    """The canary band a person put into use: the run-to-run spread of one look's scalar
    (the mean quality of the canary's questions, so at weight 1) and its upper bound."""

    model_config = ConfigDict(frozen=True)

    spread: float = Field(gt=0, allow_inf_nan=False)
    spread_upper: float = Field(gt=0, allow_inf_nan=False)
    repeats: int = Field(ge=MIN_BAND_REPEATS)
    questions: int = Field(ge=1)
    measurement_ids: MeasurementIds
    harness_version: str
    judge_samples: int = Field(ge=1)
    canary_manifest_sha: str = Field(min_length=1)
    adopted_at: UtcDatetime
    multiples: Multiples

    @model_validator(mode="after")
    def _upper_bound_not_below_spread(self) -> CanaryBand:
        if self.spread_upper < self.spread:
            raise ValueError(
                f"spread_upper must not be below spread, got {self.spread_upper} < {self.spread}"
            )
        return self


class CanaryBaseline(BaseModel):
    """The scalar a canary look is compared with, with the set, instrument and commit it
    was taken at: one value, so a baseline without its commit or run count cannot exist."""

    model_config = ConfigDict(frozen=True)

    scalar: float = Field(allow_inf_nan=False)
    baseline_runs: int = Field(ge=1)
    harness_version: str
    judge_samples: int = Field(ge=1)
    canary_manifest_sha: str = Field(min_length=1)
    baseline_corpus_ref: str = Field(min_length=1)
    measurement_ids: MeasurementIds


class CanaryState(BaseModel):
    """What the canary's state file holds for one topic. Whether the band is in use is
    derived from it on each read (``canary_band_status``) and never stored."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    topic: str = Field(min_length=1)
    band: CanaryBand | None = None
    baseline: CanaryBaseline | None = None


def parse_canary_state(text: str, *, topic: str) -> CanaryState:
    """The state stored for ``topic``, or the empty one when the text is malformed.

    A malformed file, or one written for another topic, is read as no band and no
    baseline with a warning, so it never makes a look unreadable. Unknown fields are
    dropped.
    """
    try:
        state = CanaryState.model_validate(json.loads(text))
    except (ValueError, ValidationError) as error:
        _LOGGER.warning("the stored canary state is malformed and is read as empty: %s", error)
        return CanaryState(topic=topic)
    if state.topic != topic:
        _LOGGER.warning(
            "the stored canary state belongs to topic %r, not %r, and is read as empty",
            state.topic,
            topic,
        )
        return CanaryState(topic=topic)
    return state


@dataclass(frozen=True)
class CanaryInUse:
    band: CanaryBand


@dataclass(frozen=True)
class CanaryStale:
    band: CanaryBand
    reason: CanaryStaleReason


@dataclass(frozen=True)
class CanaryNoBand:
    pass


CanaryBandStatus = CanaryInUse | CanaryStale | CanaryNoBand


def canary_band_status(state: CanaryState, *, canary_manifest_sha: str | None) -> CanaryBandStatus:
    """In use when the band and the baseline both stand on the canary set in force and the
    baseline was taken on the band's instrument. Stale otherwise, naming the set first:
    ``canary-set`` when the band's set is not the one in force (``None``, no readable
    manifest, is no set in force), ``baseline`` when the baseline is missing or on another
    set or instrument. No band is none."""
    band, baseline = state.band, state.baseline
    if band is None:
        return CanaryNoBand()
    if canary_manifest_sha is None or band.canary_manifest_sha != canary_manifest_sha:
        return CanaryStale(band, "canary-set")
    if baseline is None or not _same_instrument_and_set(band, baseline):
        return CanaryStale(band, "baseline")
    return CanaryInUse(band)


def _same_instrument_and_set(band: CanaryBand, baseline: CanaryBaseline) -> bool:
    return (
        baseline.canary_manifest_sha == band.canary_manifest_sha
        and baseline.harness_version == band.harness_version
        and baseline.judge_samples == band.judge_samples
    )


def render_canary_band(status: CanaryBandStatus) -> dict[str, object]:
    """The canary's ``band`` object every report shows: the state alone when there is
    none; the band's fields otherwise, with the reason when stale. The upper bound is
    the decision's own and is never shown."""
    match status:
        case CanaryNoBand():
            return {"state": "none"}
        case CanaryInUse(band):
            return {"state": "in_use", **_canary_band_fields(band)}
        case CanaryStale(band, reason):
            return {"state": "stale", "reason": reason, **_canary_band_fields(band)}
        case _:
            assert_never(status)


def _canary_band_fields(band: CanaryBand) -> dict[str, object]:
    stored = band.model_dump(mode="json")
    return {
        "spread": stored["spread"],
        "repeats": stored["repeats"],
        "questions": stored["questions"],
        "measurements": stored["measurement_ids"],
        "harness_version": stored["harness_version"],
        "judge_samples": stored["judge_samples"],
        "canary_manifest_sha": stored["canary_manifest_sha"],
        "adopted_at": stored["adopted_at"],
        "multiples": stored["multiples"],
    }
