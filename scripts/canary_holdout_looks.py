"""Every look at a canary, one line each: what the record's "every look so far" is written from.

Pure functions over parsed canary records; ``canary_holdout_numbers.py`` imports this module
and prints the section it renders. A line holds the look's number, its date, the kind of
record and of principal, the commit, the outcome and the scalar when it scored; a reading adds
its pairing, the alarm it recorded and the conservative loss figure. Never a question, an
answer, an id, a digest or a per-question result.
"""

from __future__ import annotations

from typing import Any

from knotica.core.records.canary import CanaryReading, Decided, LookOutcome, ScoredReading
from knotica.core.records.canary_measurement import CanaryMeasurement


def records_read(records: Any) -> str:
    """How many records of each kind were parsed, how many readings scored, how many were skipped."""
    scored = sum(reading.outcome is LookOutcome.SCORED for reading in records.readings)
    return (
        f"records read: {len(records.measurements)} measurements, {len(records.readings)} readings "
        f"({scored} scored); skipped {records.skipped}"
    )


def section(records: Any) -> str:
    """Every look in its number's order: a measurement's repeats and each reading.

    ``records`` is the script's ``Records``, read by attribute so that this module imports
    nothing of the script.
    """
    measurements: tuple[CanaryMeasurement, ...] = records.measurements
    readings: tuple[CanaryReading, ...] = records.readings
    looks: list[tuple[int, str]] = []
    for measurement in measurements:
        taken = _taken(measurement.recorded_at, "measurement", measurement)
        looks += [(run.look, taken + _gave(run.outcome, run.scalar)) for run in measurement.runs]
    for reading in readings:
        taken = _taken(reading.recorded_at, "reading", reading)
        looks.append((reading.look, taken + _reading_gave(reading)))
    head = (
        f"every look so far: {len(looks)} ({len(measurements)} measurements, "
        f"{len(readings)} readings)"
    )
    return "\n".join([head, *(f"look {number}: {line}" for number, line in sorted(looks))])


def _taken(recorded_at: str, kind: str, record: CanaryMeasurement | CanaryReading) -> str:
    commit = record.corpus_ref.removeprefix("git:")[:8]
    return f"{recorded_at} {kind}, {record.principal.kind}, git:{commit}, "


def _gave(outcome: LookOutcome, scalar: float | None) -> str:
    return outcome.value if scalar is None else f"{outcome.value}, scalar {scalar:.6f}"


def _reading_gave(reading: CanaryReading) -> str:
    result = reading.result
    if not isinstance(result, ScoredReading):
        return _gave(reading.outcome, None)
    paired = (
        "unpaired"
        if result.paired_generation is None
        else f"paired with main generation {result.paired_generation}"
    )
    alarm = result.alarm
    state = alarm.state.value if isinstance(alarm, Decided) else f"unarmed ({alarm.reason.value})"
    parts = [_gave(reading.outcome, result.scalar), paired, f"alarm {state}"]
    if result.loss is not None:
        parts.append(
            f"detectable loss (upper) {result.loss.detectable_loss_upper:.6f} "
            f"({result.loss.detectable_loss_upper_questions:.3f} questions)"
        )
    return ", ".join(parts)
