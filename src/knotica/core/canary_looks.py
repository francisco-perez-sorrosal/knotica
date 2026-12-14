"""The one reader of the looks a canary has taken, and what is counted from them.

A look is a canary evaluation, or one repeat of a canary measurement, that made at least
one request, whatever came of it. Looks are counted per canary set (its manifest's
digest), so a new freeze restarts the count and the readings and measurements of an older
set stay in their folders and count for nothing. The functions after the two readers are
pure over the records they are handed: the caller reads once and asks as often as it needs.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from knotica.core.records.canary import (
    READINGS_FOLDER,
    CanaryReading,
    LookModels,
    LookOutcome,
    ModelTokens,
)
from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER, CanaryMeasurement
from knotica.store import VaultStore

__all__ = [
    "ScoredLook",
    "looks_taken",
    "newest_scored_look",
    "next_look",
    "read_measurements",
    "read_readings",
]

_LOGGER = logging.getLogger(__name__)
_RECORD_SUFFIX = ".json"


class _Stored(Protocol):
    @property
    def topic(self) -> str: ...

    @property
    def record_path(self) -> str: ...


@dataclass(frozen=True, kw_only=True)
class ScoredLook:
    """What the estimate of a look's cost is made from: one scored look's models and tokens."""

    look_id: str
    models: LookModels
    tokens: tuple[ModelTokens, ...]


def read_readings(store: VaultStore, topic: str) -> tuple[CanaryReading, ...]:
    """The topic's readings, oldest first; one that cannot be read is skipped with a warning."""
    return _read_folder(store, topic, READINGS_FOLDER, CanaryReading.from_json)


def read_measurements(store: VaultStore, topic: str) -> tuple[CanaryMeasurement, ...]:
    """The topic's canary measurements, oldest first; one that cannot be read is skipped."""
    return _read_folder(store, topic, MEASUREMENTS_FOLDER, CanaryMeasurement.from_json)


def looks_taken(
    readings: Sequence[CanaryReading],
    measurements: Sequence[CanaryMeasurement],
    manifest_sha: str,
) -> int:
    """The looks taken at one canary set: its readings and the runs of its measurements."""
    return sum(1 for reading in readings if reading.canary_manifest_sha == manifest_sha) + sum(
        len(measurement.runs)
        for measurement in measurements
        if measurement.canary_manifest_sha == manifest_sha
    )


def next_look(
    readings: Sequence[CanaryReading],
    measurements: Sequence[CanaryMeasurement],
    manifest_sha: str,
) -> int:
    """The ordinal the next look at this canary set takes, the first being 1."""
    return looks_taken(readings, measurements, manifest_sha) + 1


def newest_scored_look(
    readings: Sequence[CanaryReading],
    measurements: Sequence[CanaryMeasurement],
    manifest_sha: str,
    models: LookModels,
) -> ScoredLook | None:
    """The newest scored reading or kept repeat of this set on these two models, if any.

    A kept repeat stands for its measurement's tokens shared over the repeats that made a
    request, rounded up: the record keeps the total and not each repeat's.
    """
    candidates = [
        ScoredLook(look_id=reading.reading_id, models=reading.models, tokens=reading.tokens)
        for reading in readings
        if reading.canary_manifest_sha == manifest_sha
        and reading.models == models
        and reading.outcome is LookOutcome.SCORED
    ] + [
        ScoredLook(
            look_id=measurement.measurement_id,
            models=measurement.models,
            tokens=_share(measurement.tokens, len(measurement.runs)),
        )
        for measurement in measurements
        if measurement.canary_manifest_sha == manifest_sha
        and measurement.models == models
        and measurement.repeats >= 1
    ]
    return max(candidates, key=lambda look: look.look_id, default=None)


def _share(tokens: tuple[ModelTokens, ...], looks: int) -> tuple[ModelTokens, ...]:
    return tuple(
        ModelTokens(
            model=entry.model,
            input_tokens=-(-entry.input_tokens // looks),
            output_tokens=-(-entry.output_tokens // looks),
        )
        for entry in tokens
    )


def _read_folder[R: _Stored](
    store: VaultStore, topic: str, folder: str, parse: Callable[[str], R]
) -> tuple[R, ...]:
    """Every record in ``<topic>/<folder>`` that parses and is the one its path names."""
    where = f"{topic}/{folder}"
    if not store.exists(where):
        return ()
    found: list[R] = []
    for name in store.list_dir(where):
        if not name.endswith(_RECORD_SUFFIX):
            continue
        record = _read_record(store, f"{where}/{name}", parse)
        if record is not None and record.topic == topic and record.record_path == f"{where}/{name}":
            found.append(record)
        elif record is not None:
            _LOGGER.warning(
                "%s is not the record of a canary look of topic %s", f"{where}/{name}", topic
            )
    return tuple(found)


def _read_record[R](store: VaultStore, path: str, parse: Callable[[str], R]) -> R | None:
    # Only the path and the kind of failure are logged: a damaged file's own words are not
    # ours to repeat, and the canary's output must carry none of them.
    try:
        return parse(store.read_text(path))
    except (ValueError, OSError) as unreadable:
        _LOGGER.warning("canary record %s is unreadable (%s)", path, type(unreadable).__name__)
        return None
