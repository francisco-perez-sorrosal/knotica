"""``adopt_band`` -- a person puts measurements into use as a topic's band, or takes it out.

The named noise records are treated as one measurement: their repeats pooled and the
spread recomputed from the kept scores, never read from the records' own summaries. The
band is that spread with its provenance and its multiples (each the value given, else the
topic's, else the default). With ``baseline_from`` ``mean`` the baseline becomes the mean of
the pooled repeats, averaging their number of runs; with ``keep`` it stays as stored. Naming
the single id ``none`` instead takes the band (and its multiples) out of use and leaves the
baseline and its policy as stored.

Every check runs before anything is written, and a refusal writes nothing and names its
reason. The stored state is read, judged and written inside one vault span, so a baseline a
person sets meanwhile is neither judged stale nor written over. The one write goes through
``write_loop_state`` as ``band-adopt``: the writer keeps every other field and the policy as
stored, refuses the act to anyone but a person, and takes the baseline fields from the state
handed to it as they are -- it cannot tell ``keep`` from ``mean``, so this operation hands it
the baseline each form is entitled to.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path, PurePath
from types import MappingProxyType
from typing import Literal, NoReturn, assert_never

from pydantic import ValidationError

from knotica.core.band import (
    MIN_BAND_REPEATS,
    Band,
    Multiples,
    MultipleName,
    band_status,
    render_band,
)
from knotica.core.comparison import MAX_MULTIPLE, MIN_MULTIPLE
from knotica.core.errors import ErrorCode, KnoticaError, err, ok
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.loop_state import (
    LoopState,
    empty_loop_state,
    newest_eval_scalar,
    read_loop_state,
    refuse_unreachable,
    write_loop_state,
)
from knotica.core.noise_stats import RepeatScores, SpreadSummary, pool_repeats, summarize
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.core.records import NoiseMeasurement
from knotica.core.schema import validated_topic
from knotica.core.transaction import vault_mutation_span
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER
from knotica.store import VaultStore

__all__ = [
    "OUT_OF_USE",
    "BaselineFrom",
    "adopt_band",
    "merged_multiples",
    "refuse",
    "refuse_off_form",
]

#: The single id that takes the band out of use instead of naming a measurement.
OUT_OF_USE = "none"
BaselineFrom = Literal["keep", "mean"]

_NONE_GIVEN: Mapping[MultipleName, float] = MappingProxyType({})
#: The fields every measurement pooled into one band must share.
_SHARED_FIELDS = ("corpus_ref", "harness_version", "golden_manifest_sha")


def adopt_band(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    topic: str,
    ids: Sequence[str],
    baseline_from: BaselineFrom = "keep",
    multiples: Mapping[MultipleName, float] = _NONE_GIVEN,
    principal: Principal,
    now: datetime,
) -> dict[str, object]:
    """Put the measurements ``ids`` into use as ``topic``'s band, or take it out with ``none``.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root (operations are config-agnostic).
        topic: The topic whose band changes.
        ids: Measurement ids of the topic's records, or the single id ``none``.
        baseline_from: ``keep`` the stored baseline, or set it to the pooled ``mean``.
        multiples: The multiples given (``better``, ``worse``, ``alarm``); one absent keeps
            the topic's, else takes its default.
        principal: Who acted; the vault's writer refuses anyone but a person.
        now: When the band is put into use.

    Returns:
        A success envelope ``{band}`` rendering the band now in use (``state`` ``none``
        after taking it out), a ``TOPIC_NOT_FOUND`` failure when the vault holds no such
        topic, or an ``INVALID_ARGUMENT`` one naming why the act was refused.
    """
    try:
        cleaned = validated_topic(topic)
    except ValueError as invalid:
        return err(ErrorCode.INVALID_ARGUMENT, f"adopt_band failed because {invalid}")
    if not store.exists(cleaned):
        return err(
            ErrorCode.TOPIC_NOT_FOUND,
            f"adopt_band failed because no topic named '{cleaned}' exists.",
        )
    try:
        with vault_mutation_span(vault_root):
            stored = read_loop_state(store, cleaned) or empty_loop_state(cleaned)
            golden = read_golden_manifest_sha(store, cleaned)
            if OUT_OF_USE in ids:
                state = _out_of_use(stored, ids, baseline_from, multiples)
            else:
                state = _into_use(store, stored, ids, baseline_from, multiples, golden, now)
            written = write_loop_state(
                store,
                Path(vault_root),
                state,
                title=_title(state.band),
                operation=TransactionOperation.BAND_ADOPT,
                principal=principal,
            )
    except KnoticaError as refused:
        return refused.envelope()
    status = band_status(written.band, written.baseline_harness_version, golden)
    return ok({"band": render_band(status)})


def _title(band: Band | None) -> str:
    if band is None:
        return "take the band out of use"
    return f"put band {band.spread:.4f} into use from {', '.join(band.measurement_ids)}"


# --- the off form -------------------------------------------------------------------


def _out_of_use(
    stored: LoopState,
    ids: Sequence[str],
    baseline_from: BaselineFrom,
    multiples: Mapping[MultipleName, float],
) -> LoopState:
    """The stored state with no band: its baseline, every baseline field, as stored."""
    refuse_off_form(stored.topic, ids, baseline_from, multiples, has_band=stored.band is not None)
    return stored.model_copy(update={"band": None})


def refuse_off_form(
    topic: str,
    ids: Sequence[str],
    baseline_from: BaselineFrom,
    multiples: Mapping[MultipleName, float],
    *,
    has_band: bool,
) -> None:
    """Refuse the off form (``none``) when anything is beside it or there is no band to remove.

    The checks run in this order and the first that holds speaks: another id, a ``mean``
    baseline, a multiple, then a topic with no band in use (``has_band`` false).
    """
    if len(ids) != 1:
        refuse(f"'{OUT_OF_USE}' takes the band out of use and names no measurement besides it")
    if baseline_from == "mean":
        refuse(f"'{OUT_OF_USE}' sets no baseline, so it cannot take baseline_from 'mean'")
    if multiples:
        refuse(f"'{OUT_OF_USE}' removes the band with its multiples, so it takes none")
    if not has_band:
        refuse(f"topic '{topic}' has no band to take out of use")


# --- putting measurements into use --------------------------------------------------


def _into_use(
    store: VaultStore,
    stored: LoopState,
    ids: Sequence[str],
    baseline_from: BaselineFrom,
    multiples: Mapping[MultipleName, float],
    golden_in_force: str | None,
    now: datetime,
) -> LoopState:
    """The stored state with the pooled band and the baseline ``baseline_from`` entitles."""
    measurements = _load(store, stored.topic, ids)
    first = _one_measurement_of_one_vault(measurements)
    pooled = pool_repeats([_repeat_scores(measurement) for measurement in measurements])
    if len(pooled.scalars) < MIN_BAND_REPEATS:
        refuse(
            f"the measurements hold {len(pooled.scalars)} repeats in all, fewer than the "
            f"{MIN_BAND_REPEATS} a band rests on"
        )
    summary = summarize(pooled)
    if summary.spread <= 0:
        refuse("the pooled spread is zero: the repeats show no movement to set a band by")
    if first.golden_manifest_sha != golden_in_force:
        refuse(
            f"the measurements' golden set {first.golden_manifest_sha} is not the one in force "
            f"for topic '{stored.topic}' ({golden_in_force})"
        )
    band = Band(
        spread=summary.spread,
        repeats=len(pooled.scalars),
        questions=len(pooled.qualities),
        measurement_ids=tuple(ids),
        harness_version=first.harness_version,
        golden_manifest_sha=first.golden_manifest_sha,
        adopted_at=now,
        multiples=merged_multiples(stored.band.multiples if stored.band else None, multiples),
    )
    match baseline_from:
        case "keep":
            return _keeping_the_baseline(stored, band)
        case "mean":
            return _with_the_mean(store, stored, band, first, summary)
        case _:
            assert_never(baseline_from)


def _load(store: VaultStore, topic: str, ids: Sequence[str]) -> list[NoiseMeasurement]:
    if not ids:
        refuse("no measurement was named")
    if len(set(ids)) != len(ids):
        refuse(f"the measurements {list(ids)} name one measurement twice")
    return [_load_one(store, topic, measurement_id) for measurement_id in ids]


def _load_one(store: VaultStore, topic: str, measurement_id: str) -> NoiseMeasurement:
    path = f"{topic}/{NOISE_RECORDS_FOLDER}/{measurement_id}.json"
    try:
        found = store.exists(path)
        record = NoiseMeasurement.from_json(store.read_text(path)) if found else None
    except (ValueError, OSError) as unreadable:
        refuse(f"the record of measurement '{measurement_id}' is unreadable: {unreadable}")
    # The id is the caller's text: only a record that names itself so, of this topic, is it.
    if record is None or (record.measurement_id, record.topic) != (measurement_id, topic):
        refuse(f"'{measurement_id}' names no measurement of topic '{topic}'")
    return record


def _one_measurement_of_one_vault(measurements: list[NoiseMeasurement]) -> NoiseMeasurement:
    """The first measurement, once every other was taken of the same vault the same way."""
    first = measurements[0]
    for field in _SHARED_FIELDS:
        values = sorted({getattr(measurement, field) for measurement in measurements})
        if len(values) > 1:
            refuse(
                _taken_at_different_commits(first, values)
                if field == "corpus_ref"
                else f"the measurements differ in {field} ({', '.join(values)})"
            )
    return first


def _taken_at_different_commits(first: NoiseMeasurement, commits: list[str]) -> str:
    """The refusal for measurements of a vault at two commits: both named, and the way out.

    A measurement's own record moves the vault's head, so two measurements taken one after
    the other sit at different commits unless the later one is told which commit to read.
    """
    commit = first.corpus_ref.removeprefix("git:")
    return (
        f"the measurements differ in corpus_ref ({', '.join(commits)}): they were taken at "
        f"different commits of the vault. Take the later measurement at the first's commit "
        f"with `improve eval --repeats K --ref {commit}`, then put both into use"
    )


def _repeat_scores(measurement: NoiseMeasurement) -> RepeatScores:
    return RepeatScores(
        scalars=tuple(run.scalar for run in measurement.runs),
        qualities=tuple(
            tuple(score.quality for score in question.scores)
            for question in measurement.per_question
        ),
    )


def merged_multiples(stored: Multiples | None, given: Mapping[MultipleName, float]) -> Multiples:
    """Each multiple given, else the ``stored`` one, else the default."""
    base = stored if stored is not None else Multiples()
    try:
        return Multiples.model_validate({**base.model_dump(), **given})
    except ValidationError:
        refuse(
            f"a multiple must be a number from {MIN_MULTIPLE:g} to {MAX_MULTIPLE:g}, "
            f"got {dict(given)}"
        )


def _keeping_the_baseline(stored: LoopState, band: Band) -> LoopState:
    """The stored state with ``band``; its baseline, every baseline field, as stored."""
    if stored.baseline_scalar is None:
        refuse(
            f"topic '{stored.topic}' has no baseline to keep; put the measurements into use "
            "with baseline_from 'mean', or set a baseline first"
        )
    if stored.baseline_harness_version != band.harness_version:
        refuse(
            f"the baseline was set under instrument {stored.baseline_harness_version}, the "
            f"measurements under {band.harness_version}: a band gates only its own instrument"
        )
    return stored.model_copy(update={"band": band})


def _with_the_mean(
    store: VaultStore,
    stored: LoopState,
    band: Band,
    measured: NoiseMeasurement,
    summary: SpreadSummary,
) -> LoopState:
    """The stored state with ``band`` and the mean of the pooled repeats as its baseline,
    unless the newest reading on its instrument could not reach that mean."""
    refuse_unreachable(
        summary.mean_scalar,
        newest_eval_scalar(store, stored.topic, band.harness_version),
        baseline_runs=band.repeats,
        status=band_status(band, band.harness_version, band.golden_manifest_sha),
    )
    return stored.model_copy(
        update={
            "band": band,
            "baseline_scalar": summary.mean_scalar,
            "baseline_harness_version": band.harness_version,
            "baseline_corpus_ref": measured.corpus_ref,
            "baseline_golden_manifest_sha": band.golden_manifest_sha,
            "baseline_runs": band.repeats,
            "baseline_measurements": band.measurement_ids,
        }
    )


def refuse(reason: str) -> NoReturn:
    """Refuse the act with ``reason``: nothing was written, and the person is told how to go on."""
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"adopt_band failed because {reason}.",
        fix="Nothing was written; correct the request and put the measurements into use again.",
    )
