"""The one reader of the looks a canary has taken, and what is counted from them.

A look is a canary evaluation, or one repeat of a canary measurement, that made at least
one request, whatever came of it. Looks are counted per canary set (its manifest's
digest), so a new freeze restarts the count and the readings and measurements of an older
set stay in their folders and count for nothing. The functions after the two readers are
pure over the records they are handed: the caller reads once and asks as often as it needs.

A look is counted from one of two places. A preview and a report read the working tree
(:func:`read_readings`). The writer of a look reads what a commit holds
(:func:`read_readings_at`), inside the vault's lock: a record the history holds is a look
taken however the working tree has been edited since, and one it does not hold is not.
"""

import logging
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Protocol

from knotica.core.records.canary import (
    READINGS_FOLDER,
    CanaryReading,
    LookModels,
    LookOutcome,
    ModelTokens,
)
from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER, CanaryMeasurement
from knotica.core.vcs import VaultVcs

__all__ = [
    "ScoredLook",
    "in_look_order",
    "looks_taken",
    "newest_scored_look",
    "next_look",
    "read_measurements",
    "read_measurements_at",
    "read_readings",
    "read_readings_at",
]

_LOGGER = logging.getLogger(__name__)
_RECORD_SUFFIX = ".json"


class _Tree(Protocol):
    """What the readers take of a folder of records: the working tree or a commit's tree."""

    def exists(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> Sequence[str]: ...

    def read_text(self, path: str) -> str: ...


class _CommittedTree:
    """The tree a commit holds, read through git and never through the working tree."""

    def __init__(self, vcs: VaultVcs, ref: str) -> None:
        self._vcs = vcs
        self._ref = ref

    def exists(self, path: str) -> bool:
        return self._vcs.file_exists_at(self._ref, path)

    def list_dir(self, path: str) -> list[str]:
        below = self._vcs.entry_names_under(self._ref, path)
        return sorted(name for name in below if "/" not in name)

    def read_text(self, path: str) -> str:
        text = self._vcs.read_file_at(self._ref, path)
        if text is None:
            raise FileNotFoundError(path)
        return text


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


def read_readings(store: _Tree, topic: str) -> tuple[CanaryReading, ...]:
    """The topic's readings of every set, in the order of their file names; one that cannot be
    read is skipped with a warning. The order of the looks is :func:`in_look_order`'s."""
    return _read_folder(store, topic, READINGS_FOLDER, CanaryReading.from_json)


def read_measurements(store: _Tree, topic: str) -> tuple[CanaryMeasurement, ...]:
    """The topic's canary measurements, in the order of their file names; one that cannot be read
    is skipped."""
    return _read_folder(store, topic, MEASUREMENTS_FOLDER, CanaryMeasurement.from_json)


def read_readings_at(vcs: VaultVcs, ref: str, topic: str) -> tuple[CanaryReading, ...]:
    """The readings the commit ``ref`` holds, read as :func:`read_readings` reads the working tree."""
    return read_readings(_CommittedTree(vcs, ref), topic)


def read_measurements_at(vcs: VaultVcs, ref: str, topic: str) -> tuple[CanaryMeasurement, ...]:
    """The measurements the commit ``ref`` holds, read as :func:`read_measurements` reads the tree."""
    return read_measurements(_CommittedTree(vcs, ref), topic)


def in_look_order(readings: Iterable[CanaryReading]) -> tuple[CanaryReading, ...]:
    """The readings of one canary set, oldest first: by look number, which the writer assigns
    inside the vault's lock, and never by the id or the time (two looks recorded in one second
    are ordered by a random suffix there, and an id is drawn before the lock is held)."""
    return tuple(sorted(readings, key=lambda reading: reading.look))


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

    A kept repeat stands for the mean of the repeats that were kept (see :func:`_kept_mean`);
    a measurement that kept none stands for nothing, so the estimate falls to its next basis.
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
            tokens=_kept_mean(measurement),
        )
        for measurement in measurements
        if measurement.canary_manifest_sha == manifest_sha
        and measurement.models == models
        and measurement.repeats >= 1
    ]
    return max(candidates, key=lambda look: look.look_id, default=None)


def _kept_mean(measurement: CanaryMeasurement) -> tuple[ModelTokens, ...]:
    """The tokens of one kept repeat on average, rounded up.

    The record keeps the tokens of every repeat that made a request, the failed and the cut
    ones included, and only each run's cost. The kept repeats' share of the tokens is taken
    as their share of the cost (the two models' mix is the same in every run), then divided
    over the repeats kept; a measurement that spent nothing shares the tokens by count.
    """
    kept = [run for run in measurement.runs if run.outcome is LookOutcome.SCORED]
    spent = sum(run.cost_usd for run in measurement.runs)
    kept_share = (
        Fraction(sum(run.cost_usd for run in kept)) / Fraction(spent)
        if spent > 0
        else Fraction(len(kept), len(measurement.runs))
    )
    each = kept_share / len(kept)
    return tuple(
        ModelTokens(
            model=entry.model,
            input_tokens=math.ceil(entry.input_tokens * each),
            output_tokens=math.ceil(entry.output_tokens * each),
        )
        for entry in measurement.tokens
    )


def _read_folder[R: _Stored](
    store: _Tree, topic: str, folder: str, parse: Callable[[str], R]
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


def _read_record[R](store: _Tree, path: str, parse: Callable[[str], R]) -> R | None:
    # Only the path and the kind of failure are logged: a damaged file's own words are not
    # ours to repeat, and the canary's output must carry none of them.
    try:
        return parse(store.read_text(path))
    except (ValueError, OSError) as unreadable:
        _LOGGER.warning("canary record %s is unreadable (%s)", path, type(unreadable).__name__)
        return None
