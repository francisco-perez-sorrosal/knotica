"""The canary's report: the one object every surface carries, built in one place.

``wiki_status``, ``metrics_read``, the evaluation's table and JSON, the attention view and the
acts' ``alarm now`` line say what the canary is and whether its alarm is armed, quiet or fired
with these objects, from what is stored and the closed sentences of
:mod:`knotica.core.canary_words`. They print numbers and closed words: nothing here opens a
question, imports the loader or decides the alarm (``canary_alarm.alarm_on_read`` does).

Reads: one ``exists`` of the folder stops a topic with no canary. A topic with one reads its two
files and the other sets' digests (to judge the seal), ``state.json``, the readings and
measurements, and the main band's golden digest. Only a canary whose band is in use reads the
main side's records (``metrics.jsonl`` and an evaluation's manifest, or the measurements a mean
baseline names), as every earlier reason ends the alarm first.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import assert_never

from knotica.core.band import (
    CanaryBandStatus,
    CanaryInUse,
    CanaryState,
    canary_band_status,
    parse_canary_state,
    render_canary_band,
)
from knotica.core import canary_alarm, canary_words
from knotica.core.canary_comparisons import EvaluationLine, QualityMatrix
from knotica.core.canary_looks import looks_taken, read_measurements, read_readings
from knotica.core.comparison import Verdict
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.loop_state import LoopState
from knotica.core.metrics import (
    BASELINE_PROBE_ARTIFACT_PREFIX,
    BASELINE_PROBE_HARNESS_VERSION,
    LEGACY_BASELINE_PROBE_HARNESS_VERSIONS,
    MAX_METRICS_LIMIT,
    read_metrics_window,
)
from knotica.core.records import MetricsRecord, NoiseMeasurement
from knotica.core.records.canary import (
    CanaryReading,
    Decided,
    MainWord,
    ScoredReading,
    Unarmed,
    in_look_order,
)
from knotica.core.records.canary_measurement import CanaryMeasurement
from knotica.core.status_noise import RECORDED_MEASUREMENTS_LIMIT, band_status_of
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER
from knotica.evals.canary.seal import (
    Frozen,
    Unloadable,
    canary_folder,
    canary_state_path,
    judge_canary,
    other_sets_held,
    read_canary_files,
)
from knotica.store import VaultStore

__all__ = [
    "alarm_now",
    "attention_alarm",
    "canary_report",
    "main_evaluations",
    "main_records",
    "manifest_weights",
    "metrics_canary",
    "read_state",
    "topic_alarm",
]

_NONE: Mapping[str, object] = {"state": "none"}


def canary_report(
    store: VaultStore, topic: str, loop_state: LoopState | None, *, measurements: bool = False
) -> dict[str, object]:
    """The ``canary`` object of a topic's row; ``recorded_measurements`` only when asked.

    ``{"state": "none"}`` when the topic's canary folder holds neither frozen file, whatever
    readings remain. ``loop_state`` is the topic's, as the caller already read it.
    """
    read = _read(store, topic, loop_state, with_measurements=measurements)
    if read is None:
        return dict(_NONE)
    report = _facts(read)
    if measurements:
        report["recorded_measurements"] = _recorded_measurements(read.measurements)
    return report


def metrics_canary(
    store: VaultStore, topic: str, loop_state: LoopState | None
) -> dict[str, object]:
    """The ``canary`` object of ``metrics_read``: the state, band, looks and alarm, and every
    reading on the set in force, oldest first, each with its conservative loss figure."""
    read = _read(store, topic, loop_state, with_measurements=False)
    if read is None:
        return dict(_NONE)
    report = _facts(read)
    return {
        **{
            key: report[key]
            for key in ("state", "reason", "band", "looks", "alarm")
            if key in report
        },
        "readings": [_reading_entry(reading) for reading in read.readings],
    }


def attention_alarm(report: Mapping[str, object]) -> dict[str, object] | None:
    """The attention row's ``canary_alarm``: the alarm's object when fired, else None."""
    alarm = report.get("alarm")
    if isinstance(alarm, dict) and alarm.get("state") == "fired":
        return dict(alarm)
    return None


def topic_alarm(
    store: VaultStore, topic: str, loop_state: LoopState | None
) -> canary_alarm.TopicAlarm:
    """The topic's alarm on read, typed: what a caller decides on."""
    read = _read(store, topic, loop_state, with_measurements=False)
    return canary_alarm.AlarmNone() if read is None else read.alarm


def alarm_now(store: VaultStore, topic: str, loop_state: LoopState | None) -> dict[str, object]:
    """The alarm's object, as the acts print it after they commit (``{"state": "none"}`` when
    the topic has no canary)."""
    read = _read(store, topic, loop_state, with_measurements=False)
    return dict(_NONE) if read is None else _alarm_object(read)


@dataclass(frozen=True, kw_only=True)
class _Read:
    """A topic's canary as read once: the files' judgement, the state, the looks, the alarm."""

    presence: Frozen | Unloadable
    state: CanaryState
    status: CanaryBandStatus
    readings: tuple[CanaryReading, ...]
    measurements: tuple[CanaryMeasurement, ...]
    main_commit: str | None
    alarm: canary_alarm.TopicAlarm

    @property
    def manifest_sha(self) -> str | None:
        manifest = self.presence.manifest
        return None if manifest is None else manifest.sha256


def _read(
    store: VaultStore, topic: str, loop_state: LoopState | None, *, with_measurements: bool
) -> _Read | None:
    if not store.exists(canary_folder(topic)):
        return None
    files = read_canary_files(store, topic)
    if files is None:
        return None
    presence = judge_canary(files, other_sets_held(store, topic))
    sha = None if presence.manifest is None else presence.manifest.sha256
    state = read_state(store, topic)
    status = canary_band_status(state, canary_manifest_sha=sha)
    readings = in_look_order(r for r in read_readings(store, topic) if r.canary_manifest_sha == sha)
    inputs: canary_alarm.TopicInputs = canary_alarm.UnloadableCanary()
    if isinstance(presence, Frozen):
        lines, repeats = main_records(store, topic, loop_state, status)
        stored = canary_alarm.StoredFacts(
            canary_status=status,
            canary_baseline=state.baseline,
            main_state=loop_state,
            main_status=band_status_of(loop_state, read_golden_manifest_sha(store, topic)),
            lines=lines,
            repeats=repeats,
        )
        inputs = canary_alarm.FrozenCanary(stored=stored, readings=readings)
    return _Read(
        presence=presence,
        state=state,
        status=status,
        readings=readings,
        measurements=read_measurements(store, topic) if sha or with_measurements else (),
        main_commit=None if loop_state is None else loop_state.baseline_corpus_ref,
        alarm=canary_alarm.alarm_on_read(inputs),
    )


def read_state(store: VaultStore, topic: str) -> CanaryState:
    """``state.json`` as stored; a missing, unreadable or malformed file is an empty state."""
    try:
        return parse_canary_state(store.read_text(canary_state_path(topic)), topic=topic)
    except (OSError, ValueError):
        return CanaryState(topic=topic)


def main_records(
    store: VaultStore, topic: str, state: LoopState | None, status: CanaryBandStatus
) -> tuple[tuple[EvaluationLine, ...], Mapping[str, QualityMatrix]]:
    """The evaluation lines or the measurements' grades the baseline's answer quality is
    derived from; none unless the canary's band is in use, as no earlier reason reaches them."""
    if not isinstance(status, CanaryInUse) or state is None or state.baseline_scalar is None:
        return (), {}
    if state.baseline_measurements:
        return (), _repeat_qualities(store, topic, state.baseline_measurements)
    return _baseline_lines(store, topic, state), {}


def _baseline_lines(store: VaultStore, topic: str, state: LoopState) -> tuple[EvaluationLine, ...]:
    """The evaluation lines that are the reading the baseline was taken from, each with the
    weights its generation's manifest records; none when one cannot be weighed, since the
    lines must all agree and an unweighed one cannot be told to."""
    taken = (state.baseline_corpus_ref, state.baseline_harness_version, state.baseline_scalar)
    lines: list[EvaluationLine] = []
    for record in main_evaluations(store, topic):
        if (record.corpus_ref, record.harness_version, record.scalar) != taken:
            continue
        weights = manifest_weights(store, record.artifact_ref)
        if weights is None:
            return ()
        lines.append(
            EvaluationLine(
                scalar=record.scalar,
                corpus_ref=record.corpus_ref,
                harness_version=record.harness_version,
                qa_accuracy=record.components.qa_accuracy,
                citation_validity=record.components.citation_validity,
                w_qa=weights[0],
                w_cite=weights[1],
            )
        )
    return tuple(lines)


def main_evaluations(store: VaultStore, topic: str) -> list[MetricsRecord]:
    """The topic's whole history of main evaluations, oldest first: every line of
    ``metrics.jsonl`` that is an evaluation and not a baseline probe.

    The canary's one reader of them. The pairing of a look and the baseline's answer quality
    are read from the lines that are there, not from the newest hundred that the loop and the
    gate rank on (``loop_state.eval_records``): a one-run baseline stays in force while the
    loop appends a line each pass, and a window would lose the line it was taken from.
    """
    probes = {BASELINE_PROBE_HARNESS_VERSION, *LEGACY_BASELINE_PROBE_HARNESS_VERSIONS}
    history: list[MetricsRecord] = []
    before: int | None = None
    while True:
        page = read_metrics_window(store, topic, limit=MAX_METRICS_LIMIT, before_generation=before)
        history = [*page["records"], *history]
        if not page["has_more"]:
            break
        before = page["next_before_generation"]
    return [
        record
        for record in history
        if record.harness_version not in probes and int(record.n_examples or 0) > 0
    ]


def manifest_weights(store: VaultStore, artifact_ref: str | None) -> tuple[float, float] | None:
    if artifact_ref is None or artifact_ref.startswith(BASELINE_PROBE_ARTIFACT_PREFIX):
        return None
    try:
        weights = json.loads(store.read_text(artifact_ref))["weights"]
        pair = (float(weights["w_qa"]), float(weights["w_cite"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pair if all(math.isfinite(weight) for weight in pair) else None


def _repeat_qualities(
    store: VaultStore, topic: str, measurement_ids: tuple[str, ...]
) -> dict[str, QualityMatrix]:
    """Each named measurement's grades, ``[question][repeat]``; one that is missing, unreadable
    or not its own is left out, which the baseline's answer quality reads as not derivable."""
    found: dict[str, QualityMatrix] = {}
    for measurement_id in measurement_ids:
        try:
            record = NoiseMeasurement.from_json(
                store.read_text(f"{topic}/{NOISE_RECORDS_FOLDER}/{measurement_id}.json")
            )
        except (OSError, ValueError):
            continue
        if (record.measurement_id, record.topic) == (measurement_id, topic):
            found[measurement_id] = tuple(
                tuple(score.quality for score in question.scores)
                for question in record.per_question
            )
    return found


def _facts(read: _Read) -> dict[str, object]:
    """The frozen or unloadable object, with its alarm and no measurements."""
    manifest, baseline, presence = read.presence.manifest, read.state.baseline, read.presence
    scored = [r for r in read.readings if isinstance(r.result, ScoredReading)]
    newest = max(scored, key=lambda r: r.look, default=None)
    return {
        "state": "frozen" if isinstance(presence, Frozen) else "unloadable",
        **({} if isinstance(presence, Frozen) else {"reason": presence.reason.value}),
        "size": None if manifest is None else manifest.size,
        "sha256": read.manifest_sha,
        "scalar": newest.result.scalar
        if newest and isinstance(newest.result, ScoredReading)
        else None,
        "recorded_at": None if newest is None else newest.recorded_at,
        "band": render_canary_band(read.status),
        "baseline": None if baseline is None else baseline.scalar,
        "baseline_runs": None if baseline is None else baseline.baseline_runs,
        "looks": _looks(read),
        "alarm": _alarm_object(read),
    }


def _looks(read: _Read) -> int | None:
    sha = read.manifest_sha
    return None if sha is None else looks_taken(read.readings, read.measurements, sha)


def _alarm_object(read: _Read) -> dict[str, object]:
    alarm = read.alarm
    match alarm:
        case canary_alarm.AlarmNone():
            return dict(_NONE)
        case canary_alarm.AlarmUnarmed(reason):
            word = next(w for w in canary_words.UNARMED_REASONS if w == reason.value)
            return {"state": "unarmed", "reason": word, "message": _unarmed_sentence(word, read)}
        case canary_alarm.AlarmQuiet():
            return {
                "state": "quiet",
                "rests_on": list(alarm.rests_on),
                "generation": alarm.generation,
                "message": canary_words.quiet_message(
                    alarm.generation, main_fell=_main_fell(read, alarm)
                ),
            }
        case canary_alarm.AlarmFired():
            return {
                "state": "fired",
                "rests_on": list(alarm.rests_on),
                "generation": alarm.generation,
                "word": alarm.word.value,
                "message": canary_words.fired_message(
                    alarm.standard_errors, alarm.generation, _fired_word(alarm.word)
                ),
                "fix": canary_words.fired_fix(),
            }
        case _:
            assert_never(alarm)


def _fired_word(word: MainWord) -> canary_words.FiredWord:
    return "rose" if word is MainWord.ROSE else "held"


def _unarmed_sentence(reason: canary_words.UnarmedReason, read: _Read) -> str:
    if reason == "main-baseline-commit" and read.main_commit is None:
        return canary_words.no_main_commit_message()
    baseline = read.state.baseline
    return canary_words.unarmed_message(
        reason,
        unloadable=read.presence if isinstance(read.presence, Unloadable) else None,
        canary_commit=None if baseline is None else baseline.baseline_corpus_ref,
        main_commit=read.main_commit,
    )


def _main_fell(read: _Read, alarm: canary_alarm.AlarmQuiet) -> bool:
    """Whether the newest look the quiet alarm rests on found the canary fallen with the main
    set's answers, from what that look recorded."""
    newest = max((r for r in read.readings if r.reading_id in alarm.rests_on), key=lambda r: r.look)
    decision = newest.result.alarm if isinstance(newest.result, ScoredReading) else None
    return (
        isinstance(decision, Decided)
        and decision.verdict is Verdict.WORSE
        and decision.main.word is MainWord.FELL
    )


def _reading_entry(reading: CanaryReading) -> dict[str, object]:
    scored = reading.result if isinstance(reading.result, ScoredReading) else None
    loss = None if scored is None else scored.loss
    return {
        "reading_id": reading.reading_id,
        "principal": {"kind": reading.principal.kind, "id": reading.principal.id},
        "recorded_at": reading.recorded_at,
        "corpus_ref": reading.corpus_ref,
        "outcome": reading.outcome.value,
        "scalar": None if scored is None else scored.scalar,
        "detectable_loss_upper": None if loss is None else loss.detectable_loss_upper,
        "paired_generation": None if scored is None else scored.paired_generation,
        "alarm": None if scored is None else _recorded_alarm(scored.alarm),
    }


def _recorded_alarm(decision: Decided | Unarmed) -> dict[str, object]:
    if isinstance(decision, Unarmed):
        return {"state": "unarmed", "reason": decision.reason.value}
    return {"state": decision.state.value, "reason": None}


def _recorded_measurements(
    measurements: tuple[CanaryMeasurement, ...],
) -> list[dict[str, object]]:
    """The newest recorded measurements, newest first: step 1.3's entry with the canary's set
    in place of the golden set's, and who took it. A measurement that kept fewer than two
    repeats has no spread and no mean to show."""
    newest = sorted(measurements, key=lambda m: m.measurement_id, reverse=True)
    return [_measurement_entry(m) for m in newest[:RECORDED_MEASUREMENTS_LIMIT]]


def _measurement_entry(measurement: CanaryMeasurement) -> dict[str, object]:
    summary, stopped = measurement.summary, measurement.stopped_reason
    return {
        "measurement_id": measurement.measurement_id,
        "recorded_at": measurement.recorded_at,
        "corpus_ref": measurement.corpus_ref,
        "harness_version": measurement.harness_version,
        "canary_manifest_sha": measurement.canary_manifest_sha,
        "questions": measurement.questions,
        "repeats_asked": measurement.repeats_asked,
        "repeats": measurement.repeats,
        "stopped_reason": stopped and stopped.value,
        "spread": None if summary is None else summary.spread,
        "mean_scalar": None if summary is None else summary.mean_scalar,
        "cost_usd": measurement.cost_usd,
        "principal": {"kind": measurement.principal.kind, "id": measurement.principal.id},
    }
