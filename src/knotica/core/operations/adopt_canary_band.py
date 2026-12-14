"""``adopt_canary_band`` -- a person puts canary measurements into use as the canary's band.

The only writer of the canary's ``state.json`` and the only way to arm the alarm. It pools
the kept repeats of the named canary measurements as the repeats of one measurement and sets
the band to their ``spread`` at weight 1 (the canary's scalar is the mean quality alone), with
``spread_upper``: the 95th percentile of a question-cluster bootstrap seeded from the ids, the
chi-square bound when the independence check failed, never below the spread. With ``mean`` the
baseline becomes the mean of the pooled scalars with the commit it was taken at, which is what
the alarm's comparison with the main baseline reads later; ``keep`` leaves the stored one.
Naming the single id ``none`` takes the band out of use and leaves the baseline.

Every check runs before anything is written, and a refusal writes nothing. A refusal is a
sentence of the main adoption's grammar built from closed values only: counts, field names,
commit ids and the ids the person typed. It never carries an exception's text, a path the
person did not type or anything of a question. The one write is one ``band-adopt`` commit of
the state file (and the log entry the house writes), which the vault's writer refuses to
anyone but a person. The main band, baseline, policy and loop state are never read or touched.
"""

import random
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import PurePath
from typing import assert_never

from knotica.core.band import (
    MIN_BAND_REPEATS,
    CanaryBand,
    CanaryBaseline,
    CanaryStale,
    CanaryState,
    MultipleName,
    canary_band_status,
    parse_canary_state,
)
from knotica.core.canary_band_stats import bootstrap_seed, spread_upper
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.noise_stats import (
    DEFAULT_RESAMPLES,
    RepeatScores,
    SpreadSummary,
    bootstrap_pooled_spreads,
    summarize,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.adopt_band import (
    OUT_OF_USE,
    BaselineFrom,
    merged_multiples,
    refuse,
    refuse_off_form,
)
from knotica.core.principal import Principal
from knotica.core.records.canary_measurement import MEASUREMENTS_FOLDER, CanaryMeasurement
from knotica.core.schema import validated_topic
from knotica.core.transaction import VaultTransaction, vault_mutation_span
from knotica.evals.canary.seal import (
    Frozen,
    Unloadable,
    canary_in_force,
    canary_state_path,
    other_sets_held,
)
from knotica.store import VaultStore

__all__ = ["adopt_canary_band"]

#: The canary's scalar is the mean quality of its questions, so quality carries all of it.
CANARY_WEIGHT = 1.0
#: The characters of a measurement id (``<yyyymmddThhmmssZ>-<8 hex>``) and no others: an id is
#: the person's text, and only one shaped like a file name may become part of a path.
_ID_CHARACTERS = re.compile(r"[0-9A-Za-z-]+")
_SHARED_FIELDS = ("corpus_ref", "harness_version", "judge_samples", "canary_manifest_sha")
_NONE_GIVEN: Mapping[MultipleName, float] = {}


def adopt_canary_band(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    topic: str,
    ids: Sequence[str],
    baseline_from: BaselineFrom = "keep",
    multiples: Mapping[MultipleName, float] = _NONE_GIVEN,
    principal: Principal,
    now: datetime,
) -> CanaryState:
    """Put the canary measurements ``ids`` into use as ``topic``'s band, or take it out with ``none``.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        topic: The topic whose canary band changes.
        ids: Ids of the topic's canary measurements, or the single id ``none``.
        baseline_from: ``keep`` the stored baseline, or set it to the pooled ``mean``.
        multiples: The multiples given; one absent keeps the stored band's, else the default.
        principal: Who acted; the vault's writer refuses anyone but a person.
        now: When the band is put into use.

    Returns:
        The state now stored: the band and the baseline, the band absent after ``none``.

    Raises:
        KnoticaError: ``TOPIC_NOT_FOUND`` for a topic the vault does not hold; otherwise
            ``INVALID_ARGUMENT`` naming why the act was refused, or the writer's
            ``ACCESS_DENIED`` for a principal that is not a person. Nothing was written.
    """
    cleaned = _existing_topic(store, topic)
    with vault_mutation_span(vault_root):
        stored = _stored_state(store, cleaned)
        if not ids:
            refuse("no measurement was named")
        if OUT_OF_USE in ids:
            state = _out_of_use(stored, ids, baseline_from, multiples)
        else:
            state = _into_use(store, stored, tuple(ids), baseline_from, multiples, now)
        with VaultTransaction(
            store, vault_root, TransactionOperation.BAND_ADOPT, cleaned, _title(state),
            principal=principal,
        ) as transaction:  # fmt: skip
            transaction.write(canary_state_path(cleaned), state.model_dump_json(indent=2) + "\n")
    return state


def _existing_topic(store: VaultStore, topic: str) -> str:
    try:
        cleaned = validated_topic(topic)
    except ValueError:
        refuse("the topic name is not valid")
    if not store.exists(cleaned):
        raise KnoticaError(
            ErrorCode.TOPIC_NOT_FOUND,
            f"adopt_band failed because no topic named '{cleaned}' exists.",
        )
    return cleaned


def _stored_state(store: VaultStore, topic: str) -> CanaryState:
    """The stored state; a malformed file is read as none, a file that cannot be read refuses."""
    path = canary_state_path(topic)
    if not store.exists(path):
        return CanaryState(topic=topic)
    try:
        text = store.read_text(path)
    except (OSError, UnicodeDecodeError):
        refuse("the canary's state file is unreadable")
    return parse_canary_state(text, topic=topic)


def _title(state: CanaryState) -> str:
    if state.band is None:
        return "take the canary's band out of use"
    return (
        f"put canary band {state.band.spread:.4f} into use from "
        f"{', '.join(state.band.measurement_ids)}"
    )


# --- the off form -------------------------------------------------------------------


def _out_of_use(
    stored: CanaryState,
    ids: Sequence[str],
    baseline_from: BaselineFrom,
    multiples: Mapping[MultipleName, float],
) -> CanaryState:
    """The stored state with no band and its baseline as stored."""
    refuse_off_form(stored.topic, ids, baseline_from, multiples, has_band=stored.band is not None)
    return stored.model_copy(update={"band": None})


# --- putting measurements into use --------------------------------------------------


def _into_use(
    store: VaultStore,
    stored: CanaryState,
    ids: tuple[str, ...],
    baseline_from: BaselineFrom,
    multiples: Mapping[MultipleName, float],
    now: datetime,
) -> CanaryState:
    """The stored state with the pooled band and the baseline ``baseline_from`` entitles."""
    measurements = _load(store, stored.topic, ids)
    first = _of_one_instrument_and_set(measurements)
    if first.canary_manifest_sha != _set_in_force(store, stored.topic):
        refuse(
            "the measurements were taken on a canary set that is not the one in force "
            f"for topic '{stored.topic}'"
        )
    pooled = _pooled(measurements)
    summary = summarize(pooled, weight=CANARY_WEIGHT)
    if summary.spread <= 0:
        refuse("the pooled spread is zero: the repeats show no movement to set a band by")
    band = CanaryBand(
        spread=summary.spread,
        spread_upper=_upper_bound(pooled, summary, ids),
        repeats=len(pooled.scalars),
        questions=len(pooled.qualities),
        measurement_ids=ids,
        harness_version=first.harness_version,
        judge_samples=first.judge_samples,
        canary_manifest_sha=first.canary_manifest_sha,
        adopted_at=now,
        multiples=merged_multiples(stored.band.multiples if stored.band else None, multiples),
    )
    match baseline_from:
        case "keep":
            return _keeping_the_baseline(stored, band)
        case "mean":
            baseline = _mean_baseline(summary, band, first.corpus_ref)
            return CanaryState(topic=stored.topic, band=band, baseline=baseline)
        case _:
            assert_never(baseline_from)


def _load(store: VaultStore, topic: str, ids: tuple[str, ...]) -> list[CanaryMeasurement]:
    """The named measurements, in the order of their ids, so the same set always pools alike."""
    if len(set(ids)) != len(ids):
        refuse(f"the measurements {list(ids)} name one measurement twice")
    return [_load_one(store, topic, measurement_id) for measurement_id in sorted(ids)]


def _load_one(store: VaultStore, topic: str, measurement_id: str) -> CanaryMeasurement:
    path = f"{topic}/{MEASUREMENTS_FOLDER}/{measurement_id}.json"
    record = None
    unreadable = False
    if _ID_CHARACTERS.fullmatch(measurement_id):
        try:
            record = (
                CanaryMeasurement.from_json(store.read_text(path)) if store.exists(path) else None
            )
        except (ValueError, OSError):
            unreadable = True
    if unreadable:
        refuse(f"the record of measurement '{measurement_id}' is unreadable")
    # The id is the person's text: only a record that names itself so, of this topic, is it.
    if record is None or (record.measurement_id, record.topic) != (measurement_id, topic):
        refuse(f"'{measurement_id}' names no canary measurement of topic '{topic}'")
    return record


def _of_one_instrument_and_set(measurements: list[CanaryMeasurement]) -> CanaryMeasurement:
    """The first measurement, once every other was taken at its commit, on its instrument and set."""
    first = measurements[0]
    for field in _SHARED_FIELDS:
        values = sorted({str(getattr(measurement, field)) for measurement in measurements})
        if len(values) > 1:
            refuse(
                _taken_at_different_commits(first, values)
                if field == "corpus_ref"
                else f"the measurements differ in {field}"
            )
    return first


def _taken_at_different_commits(first: CanaryMeasurement, commits: list[str]) -> str:
    """Both commits named, and the way out: the later measurement at the first's commit."""
    commit = first.corpus_ref.removeprefix("git:")
    return (
        f"the measurements differ in corpus_ref ({', '.join(commits)}): they were taken at "
        f"different commits of the vault. Take the later measurement at the first's commit "
        f"with `improve eval --canary --repeats K --ref {commit}`, then put both into use"
    )


def _set_in_force(store: VaultStore, topic: str) -> str | None:
    """The digest of the canary set in force: the manifest's, whenever the manifest is readable.

    A canary whose seal is broken still names its set, so a band can be put into use on it
    (the alarm then reads ``unarmed``); no readable manifest names none.
    """
    presence = canary_in_force(store, topic, other_sets_held(store, topic))
    if isinstance(presence, Frozen | Unloadable) and presence.manifest is not None:
        return presence.manifest.sha256
    return None


def _pooled(measurements: list[CanaryMeasurement]) -> RepeatScores:
    """The kept repeats of every measurement as one: scalars, and each question's qualities."""
    kept = sum(measurement.repeats for measurement in measurements)
    if kept < MIN_BAND_REPEATS:
        refuse(
            f"the measurements hold {kept} repeats in all, fewer than the "
            f"{MIN_BAND_REPEATS} a band rests on"
        )
    by_question = [
        {row.id: row.scores for row in measurement.per_question} for measurement in measurements
    ]
    questions = sorted(by_question[0])
    if any(sorted(rows) != questions for rows in by_question):
        refuse("the measurements do not cover the same questions")
    return RepeatScores(
        scalars=tuple(scalar for measurement in measurements for scalar in measurement.scalars),
        qualities=tuple(
            tuple(score.quality for rows in by_question for score in rows[question])
            for question in questions
        ),
    )


def _upper_bound(pooled: RepeatScores, summary: SpreadSummary, ids: tuple[str, ...]) -> float:
    draws = bootstrap_pooled_spreads(
        pooled.qualities,
        random.Random(bootstrap_seed(ids)),
        resamples=DEFAULT_RESAMPLES,
        weight=CANARY_WEIGHT,
    )
    return spread_upper(
        summary.spread,
        check=summary.independence_check,
        spread_of_runs=summary.spread_of_runs,
        repeats=len(pooled.scalars),
        draws=draws,
    )


def _mean_baseline(summary: SpreadSummary, band: CanaryBand, corpus_ref: str) -> CanaryBaseline:
    return CanaryBaseline(
        scalar=summary.mean_scalar,
        baseline_runs=band.repeats,
        harness_version=band.harness_version,
        judge_samples=band.judge_samples,
        canary_manifest_sha=band.canary_manifest_sha,
        baseline_corpus_ref=corpus_ref,
        measurement_ids=band.measurement_ids,
    )


def _keeping_the_baseline(stored: CanaryState, band: CanaryBand) -> CanaryState:
    """The stored state with ``band``, its baseline as stored, if it stands on the band's set and instrument."""
    if stored.baseline is None:
        refuse(
            f"the canary of topic '{stored.topic}' has no baseline to keep; put the measurements "
            "into use with baseline_from 'mean'"
        )
    state = CanaryState(topic=stored.topic, band=band, baseline=stored.baseline)
    if isinstance(
        canary_band_status(state, canary_manifest_sha=band.canary_manifest_sha), CanaryStale
    ):
        refuse(
            "the canary's baseline was taken on another set or instrument than the measurements "
            "and a band gates only its own: put the measurements into use with baseline_from 'mean'"
        )
    return state
