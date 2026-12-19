"""``adopt_canary_band`` -- a person puts canary measurements into use as the canary's band.

The only writer of the canary's ``state.json`` and the only way to arm the alarm. It pools
the kept repeats of the named canary measurements as the repeats of one measurement and sets
the band to their ``spread`` at weight 1 (the canary's scalar is the mean quality alone), with
``spread_upper``: the 95th percentile of a question-cluster bootstrap seeded from the ids, the
chi-square bound when the independence check failed, never below the spread. With ``mean`` the
baseline becomes the mean of the pooled scalars with the commit it was taken at, which is what
the alarm's comparison with the main baseline reads later; ``keep`` leaves the stored one.
Naming the single id ``none`` takes the band out of use and leaves the baseline.

Every check runs before anything is written, and a refusal writes nothing. A refusal is an
:class:`AdoptionRefused`: what was wrong and what to type, in the words of the command that
was typed (its flags as typed, its ids as given), built from closed values only: counts, commit
ids, flags and the ids the person typed. It never carries an exception's text, a path the
person did not type or anything of a question. The one write is one ``band-adopt`` commit of
the state file (and the log entry the house writes), which the vault's writer refuses to
anyone but a person. The state is rewritten whole: every field a newer build stored, in the
band and the baseline too, is kept, and a stored state this build cannot read is refused with
``RECORD_UNREADABLE`` rather than replaced. The main band, baseline, policy and loop state are
never read or touched.
"""

import random
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import PurePath
from typing import NoReturn, assert_never

from knotica.core.band import (
    MIN_BAND_REPEATS,
    CanaryBand,
    CanaryBaseline,
    CanaryStale,
    CanaryState,
    MultipleName,
    canary_band_status,
)
from knotica.core.canary_band_stats import bootstrap_seed, spread_upper
from knotica.core.canary_words import COMMIT_DIGITS
from knotica.core.comparison import MAX_MULTIPLE, MIN_MULTIPLE
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.kept_whole import (
    Absent,
    Parsed,
    Unreadable,
    document,
    read_for_rewrite,
    record_unreadable,
)
from knotica.core.noise_stats import (
    DEFAULT_RESAMPLES,
    RepeatScores,
    SpreadSummary,
    bootstrap_pooled_spreads,
    summarize,
)
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.adopt_band import OUT_OF_USE, BaselineFrom, merged_multiples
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

__all__ = ["BASELINE_FROM_FLAG", "MULTIPLE_FLAGS", "AdoptionRefused", "adopt_canary_band"]

#: The canary's scalar is the mean quality of its questions, so quality carries all of it.
CANARY_WEIGHT = 1.0
#: The characters of a measurement id (``<yyyymmddThhmmssZ>-<8 hex>``) and no others: an id is
#: the person's text, and only one shaped like a file name may become part of a path.
_ID_CHARACTERS = re.compile(r"[0-9A-Za-z-]+")
_SHARED_FIELDS = ("corpus_ref", "harness_version", "judge_samples", "canary_manifest_sha")
_NONE_GIVEN: Mapping[MultipleName, float] = {}
_FULL_COMMIT = re.compile(r"git:([0-9a-f]{40})")
_NOTHING_WRITTEN = "Nothing was written."
#: The flags the person types for what the act takes besides the ids; the command declares them.
BASELINE_FROM_FLAG = "--baseline-from"
MULTIPLE_FLAGS: Mapping[MultipleName, str] = {
    "better": "--better-multiple",
    "worse": "--worse-multiple",
    "alarm": "--alarm-multiple",
}
#: What each field two measurements may not differ in says when they do (the commit has its own).
_DIFFERENCES = {
    "harness_version": (
        "the measurements were taken on different instruments (versions of the evaluation harness)",
        "put into use only measurements taken on one instrument",
    ),
    "judge_samples": (
        "the measurements were graded with different numbers of judge samples",
        "put into use only measurements taken with one number of judge samples",
    ),
    "canary_manifest_sha": (
        "the measurements were taken on different canary sets",
        "put into use only measurements taken on the canary set in force",
    ),
}


class AdoptionRefused(KnoticaError):
    """A refusal of this act: the sentence says what was wrong, the fix what to type."""


def _refuse(message: str, fix: str, code: ErrorCode = ErrorCode.INVALID_ARGUMENT) -> NoReturn:
    raise AdoptionRefused(code, f"{message}.", f"To fix: {fix}. {_NOTHING_WRITTEN}")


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
    main_baseline_commit: Callable[[], str | None] = lambda: None,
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
        main_baseline_commit: Reads the ref the main baseline stands at for the caller, when a
            refusal for measurements at two commits steers to its commit. This act never reads
            the main side itself.

    Returns:
        The state now stored: the band and the baseline, the band absent after ``none``.

    Raises:
        AdoptionRefused: ``TOPIC_NOT_FOUND`` for a topic the vault does not hold; otherwise
            ``INVALID_ARGUMENT`` naming why the act was refused. Nothing was written.
        KnoticaError: The writer's ``ACCESS_DENIED`` for a principal that is not a person.
    """
    cleaned = _existing_topic(store, topic)
    with vault_mutation_span(vault_root):
        record = _stored_record(store, cleaned)
        stored = CanaryState(topic=cleaned) if isinstance(record, Absent) else record.value
        if not ids:
            _refuse("no measurement was named", "name the canary measurements to put into use")
        if OUT_OF_USE in ids:
            state = _out_of_use(stored, ids, baseline_from, multiples)
        else:
            state = _into_use(
                store, stored, tuple(ids), baseline_from, multiples, now, main_baseline_commit
            )
        with VaultTransaction(
            store, vault_root, TransactionOperation.BAND_ADOPT, cleaned, _title(state),
            principal=principal,
        ) as transaction:  # fmt: skip
            transaction.write(canary_state_path(cleaned), document(record, state))
    return state


def _existing_topic(store: VaultStore, topic: str) -> str:
    try:
        cleaned = validated_topic(topic)
    except ValueError:
        _refuse("the topic name given is not valid", "pass the name of a topic of the vault")
    if not store.exists(cleaned):
        _refuse(
            f"the vault has no topic named {cleaned}",
            "pass the name of a topic of the vault",
            ErrorCode.TOPIC_NOT_FOUND,
        )
    return cleaned


def _stored_record(store: VaultStore, topic: str) -> Absent | Parsed[CanaryState]:
    """The stored state as the rewrite must see it; a state it cannot read, or not this topic's, refuses."""
    path = canary_state_path(topic)
    stored = read_for_rewrite(store, path, CanaryState)
    if isinstance(stored, Unreadable):
        record_unreadable(path, stored.reason)
    if isinstance(stored, Parsed) and stored.value.topic != topic:
        record_unreadable(path, "it holds the state of another topic")
    return stored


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
    """The stored state with no band and its baseline as stored.

    The checks run in this order and the first that holds speaks: another id, a ``mean``
    baseline, a multiple, then a topic with no band in use.
    """
    if len(ids) != 1:
        _refuse(
            f"'{OUT_OF_USE}' takes the band out of use and names no measurement besides it",
            f"give '{OUT_OF_USE}' alone",
        )
    if baseline_from == "mean":
        _refuse(
            f"'{OUT_OF_USE}' takes the band out of use and sets no baseline",
            f"leave out {BASELINE_FROM_FLAG} mean",
        )
    if multiples:
        flags = ", ".join(MULTIPLE_FLAGS[name] for name in multiples)
        _refuse(
            f"'{OUT_OF_USE}' takes the band out of use with its multiples, so it takes none "
            f"({flags})",
            "leave them out",
        )
    if stored.band is None:
        _refuse(
            f"the canary of topic {stored.topic} has no band in use to take out of use",
            "give the ids of canary measurements to put a band into use, or leave it as it is",
        )
    return stored.model_copy(update={"band": None})


# --- putting measurements into use --------------------------------------------------


def _into_use(
    store: VaultStore,
    stored: CanaryState,
    ids: tuple[str, ...],
    baseline_from: BaselineFrom,
    multiples: Mapping[MultipleName, float],
    now: datetime,
    main_baseline_commit: Callable[[], str | None],
) -> CanaryState:
    """The stored state with the pooled band and the baseline ``baseline_from`` entitles."""
    measurements = _load(store, stored.topic, ids)
    first = _of_one_instrument_and_set(measurements, stored.topic, main_baseline_commit)
    if first.canary_manifest_sha != _set_in_force(store, stored.topic):
        _refuse(
            "the measurements were taken on a canary set that is not the one in force "
            f"for topic {stored.topic}",
            f"measure the canary in force again ({_measure(stored.topic)}) and put that "
            "measurement into use",
        )
    pooled = _pooled(measurements)
    summary = summarize(pooled, weight=CANARY_WEIGHT)
    if summary.spread <= 0:
        _refuse(
            "the pooled spread is zero: the repeats show no movement to set a band by",
            "measure the canary again and put a measurement whose repeats differ into use",
        )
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
        multiples=merged_multiples(
            stored.band.multiples if stored.band else None, _in_range(multiples)
        ),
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
    twice = sorted(name for name, count in Counter(ids).items() if count > 1)
    if twice:
        _refuse(
            f"the same measurement is named more than once: {', '.join(twice)}",
            "name each measurement once",
        )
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
        _refuse(
            f"the record of measurement {measurement_id} is unreadable",
            f"measure the canary again ({_measure(topic)}) and put the new measurement into use",
        )
    # The id is the person's text: only a record that names itself so, of this topic, is it.
    if record is None or (record.measurement_id, record.topic) != (measurement_id, topic):
        _refuse(
            f"no canary measurement of topic {topic} has the id {measurement_id}",
            "give the id an earlier `improve eval --canary --repeats` printed for this topic",
        )
    return record


def _of_one_instrument_and_set(
    measurements: list[CanaryMeasurement],
    topic: str,
    main_baseline_commit: Callable[[], str | None],
) -> CanaryMeasurement:
    """The first measurement, once every other was taken at its commit, on its instrument and set."""
    first = measurements[0]
    for field in _SHARED_FIELDS:
        values = sorted({str(getattr(measurement, field)) for measurement in measurements})
        if len(values) == 1:
            continue
        if field == "corpus_ref":
            _refuse_two_commits(values, topic, main_baseline_commit())
        what, fix = _DIFFERENCES[field]
        _refuse(what, f"{fix}, or measure again")
    return first


def _refuse_two_commits(
    commits: list[str], topic: str, main_baseline_commit: str | None
) -> NoReturn:
    """Name the commits, and steer to the one that arms the alarm: the main baseline's."""
    what = f"the measurements were taken at different commits of the vault ({_labels(commits)})"
    main = _FULL_COMMIT.fullmatch(main_baseline_commit or "")
    if main is None:
        _refuse(
            what,
            "only a canary baseline taken at the main baseline's commit arms the alarm, and the "
            "main baseline records no commit: set the main baseline, then measure the canary at "
            "its commit",
        )
    commit = main.group(1)
    _refuse(
        what,
        "measure the canary again at the commit the main baseline stands at, "
        f"{_labels([main_baseline_commit or ''])} ({_measure(topic, commit)}), and put the "
        "measurements taken there into use; only a canary baseline taken at that commit arms "
        "the alarm",
    )


def _measure(topic: str, commit: str | None = None) -> str:
    """The command that measures the canary of ``topic``, at ``commit`` when one is given."""
    at = "" if commit is None else f" --ref {commit}"
    return f"knotica improve eval --canary --repeats {MIN_BAND_REPEATS} --topic {topic}{at}"


def _labels(refs: list[str]) -> str:
    """Commits as a person reads them: the first eight digits; a ref of another form as it is."""
    return ", ".join(
        f"git:{found.group(1)[:COMMIT_DIGITS]}" if (found := _FULL_COMMIT.fullmatch(ref)) else ref
        for ref in refs
    )


def _in_range(multiples: Mapping[MultipleName, float]) -> Mapping[MultipleName, float]:
    """The multiples given, each a number from the least to the greatest; else a refusal."""
    wrong = [
        f"{MULTIPLE_FLAGS[name]} {value:g}"
        for name, value in multiples.items()
        if not MIN_MULTIPLE <= value <= MAX_MULTIPLE
    ]
    if wrong:
        _refuse(
            f"a multiple is out of range: {', '.join(wrong)}",
            f"give each multiple as a number from {MIN_MULTIPLE:g} to {MAX_MULTIPLE:g}",
        )
    return multiples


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
        _refuse(
            f"the measurements hold {kept} repeats in all, fewer than the "
            f"{MIN_BAND_REPEATS} a band rests on",
            f"put more measurements into use, together holding at least {MIN_BAND_REPEATS} "
            "kept repeats",
        )
    by_question = [
        {row.id: row.scores for row in measurement.per_question} for measurement in measurements
    ]
    questions = sorted(by_question[0])
    if any(sorted(rows) != questions for rows in by_question):
        _refuse(
            "the measurements do not cover the same questions",
            f"measure the canary again ({_measure(measurements[0].topic)}) and put only measurements of one "
            "canary set into use",
        )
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
        _refuse(
            f"the canary of topic {stored.topic} has no baseline to keep",
            f"add {BASELINE_FROM_FLAG} mean",
        )
    state = CanaryState(topic=stored.topic, band=band, baseline=stored.baseline)
    if isinstance(
        canary_band_status(state, canary_manifest_sha=band.canary_manifest_sha), CanaryStale
    ):
        _refuse(
            "the canary's baseline was taken on another set or instrument than the measurements "
            "and a band gates only its own",
            f"add {BASELINE_FROM_FLAG} mean",
        )
    return state
