"""What a canary look and a canary measurement let out of their process: closed values and their JSON.

A look's or a measurement's output is one of the four values below, printed by
:func:`knotica.evals.canary.output.render` (layouts :mod:`~knotica.evals.canary.look_tables`).
Their fields are numbers, bools, closed literals, enums and the newtypes of
:data:`LOOK_IDENTIFIERS` and of ``output``; a census test fails on a bare ``str``, so no
question, answer or quote has a field to sit in, and no per-question row exists: a look prints
aggregates. A decision of ``core.records.canary`` is the one other field: its own checks close
its one string, a commit reference.

A score reaches the screen only through a committed record: ``LookRecorded`` and
``MeasurementRecorded`` have only :meth:`from_record`, which reads what the vault's writer returned.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final, Literal, NewType, Self

from knotica.core.band import CanaryBandStatus, CanaryInUse, CanaryStale
from knotica.core.records.canary import (
    AlarmDecision,
    CanaryReading,
    LookOutcome,
    ScoredReading,
    alarm_wire,
)
from knotica.core.records.canary_measurement import CanaryMeasurement, StopReason
from knotica.evals.canary.alarm_tables import VaultRef, CanaryObject, LookStanding, ReadingId
from knotica.evals.canary.refusals import LocalPath, TopicName
from knotica.evals.canary.seal import CommitSha, Digest
from knotica.evals.canary.summary import ModelName

#: The schema version every ``--json`` object of a canary act carries.
JSON_SCHEMA_VERSION = 1

#: The id of a stored record (a reading, a measurement): a time and eight hex digits.
RecordId = NewType("RecordId", str)
#: The fingerprint of the instrument a band was measured on.
InstrumentVersion = NewType("InstrumentVersion", str)
#: What a look's values may hold beyond ``output``'s identifiers: the standing after the look.
LOOK_IDENTIFIERS: frozenset[object] = frozenset(
    {RecordId, InstrumentVersion, CanaryObject, LookStanding, ReadingId, VaultRef}
)

EstimateBasis = Literal["last-canary", "last-evaluation-scaled", "ceiling"]

#: The room a preview's amount leaves above an estimate that is what a past run cost. A run
#: stops at the amount confirmed (a measurement starts no repeat that would pass it), and its
#: looks cost a hair more or less than the last ones did: confirmed at exactly the estimate, a
#: measurement ends one repeat short about half the time. A ceiling needs no room.
CONFIRM_HEADROOM: Final = 1.25
#: Why a look is at the commit it is at: the newest main reading's, ``--ref``, or the head.
LookCommitWhy = Literal["main-reading", "ref", "head"]
#: Why a measurement is at the commit it is at: the main baseline's first of all.
MeasurementCommitWhy = Literal["main-baseline", "main-reading", "ref", "head"]
#: Why a band is stale: it was measured on another canary set, or its baseline on another one.
StaleReason = Literal["canary-set", "baseline"]


# --- The canary's band, as a preview and a look show it ---------------------------------


@dataclass(frozen=True, kw_only=True)
class MultiplesView:
    better: float
    worse: float
    alarm: float


@dataclass(frozen=True, kw_only=True)
class CanaryBandView:
    """A canary band that was put into use, in use (``stale`` is None) or stale and why."""

    stale: StaleReason | None
    spread: float
    repeats: int
    questions: int
    measurements: tuple[RecordId, ...]
    harness_version: InstrumentVersion
    judge_samples: int
    canary_manifest_sha: Digest
    adopted_at: datetime
    multiples: MultiplesView

    @classmethod
    def of(cls, status: CanaryBandStatus) -> "CanaryBandView | None":
        """The band a status holds, or None when none was put into use."""
        if not isinstance(status, CanaryInUse | CanaryStale):
            return None
        band = status.band
        return cls(
            stale=status.reason if isinstance(status, CanaryStale) else None,
            spread=band.spread,
            repeats=band.repeats,
            questions=band.questions,
            measurements=tuple(RecordId(each) for each in band.measurement_ids),
            harness_version=InstrumentVersion(band.harness_version),
            judge_samples=band.judge_samples,
            canary_manifest_sha=Digest(band.canary_manifest_sha),
            adopted_at=band.adopted_at,
            multiples=MultiplesView(
                better=band.multiples.better,
                worse=band.multiples.worse,
                alarm=band.multiples.alarm,
            ),
        )


# --- The previews ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class JudgeWorker:
    """The two models a look runs on."""

    judge: ModelName
    worker: ModelName


@dataclass(frozen=True, kw_only=True)
class _Preview:
    """What both previews show: the commit, the set, the models, the ceilings and the estimate."""

    topic: TopicName
    commit: CommitSha
    questions: int
    looks: int
    models: JudgeWorker
    max_usd: float
    max_total_tokens: int
    estimated_usd: float
    estimate_basis: EstimateBasis
    vault: VaultRef | None = None

    @property
    def corpus_ref(self) -> str:
        return f"git:{self.commit}"

    @property
    def confirm_usd(self) -> float:
        """The amount the preview asks for: the estimate, with room above it unless it is a ceiling."""
        if self.estimate_basis == "ceiling":
            return self.estimated_usd
        return self.estimated_usd * CONFIRM_HEADROOM


@dataclass(frozen=True, kw_only=True)
class LookPreview(_Preview):
    """A look's free preview: its pairing, its band and how many looks went before."""

    why: LookCommitWhy
    canary_sha: Digest
    paired: int | None
    band: CanaryBandView | None


@dataclass(frozen=True, kw_only=True)
class MeasurementPreview(_Preview):
    """A measurement's free preview: the repeat run's, with the looks it would add."""

    why: MeasurementCommitWhy
    repeats_asked: int


# --- The ceiling a look met ----------------------------------------------------------------


class CeilingKind(StrEnum):
    """Which limit ended a look: the per-run amount, the amount confirmed, or the token ceiling."""

    MAX_USD = "--max-usd"
    CONFIRMED = "--confirm-usd"
    MAX_TOTAL_TOKENS = "--max-total-tokens"


@dataclass(frozen=True, kw_only=True)
class CeilingMet:
    """The limit a look ended at and its value; only a look recorded ``ceiling`` has one."""

    kind: CeilingKind
    limit: float

    @classmethod
    def of(
        cls, spent_usd: float, *, max_usd: float, confirmed_usd: float, max_total_tokens: int
    ) -> Self:
        """The limit the recorded spend reached: the per-run amount, then the amount confirmed, else the tokens."""
        if spent_usd >= max_usd:
            return cls(kind=CeilingKind.MAX_USD, limit=max_usd)
        if spent_usd >= confirmed_usd:
            return cls(kind=CeilingKind.CONFIRMED, limit=confirmed_usd)
        return cls(kind=CeilingKind.MAX_TOTAL_TOKENS, limit=max_total_tokens)


# --- The records, as a look and a measurement show them ------------------------------------


def _sealed[T](cls: type[T], **fields: object) -> T:
    """Build a value that has no public constructor: only :meth:`from_record` calls this."""
    built = object.__new__(cls)
    for name, value in fields.items():
        object.__setattr__(built, name, value)
    return built


def _commit_of(corpus_ref: str) -> CommitSha:
    return CommitSha(corpus_ref.removeprefix("git:"))


@dataclass(frozen=True, kw_only=True, init=False)
class LookRecorded:
    """A look after its record was committed: the aggregates of that record and nothing else.

    ``band`` is the band the look was decided under (the record keeps it only if the alarm was
    decided). An unscored look holds no score; the loss shown is the conservative one.
    """

    topic: TopicName
    reading_id: RecordId
    record_path: LocalPath
    commit: CommitSha
    paired_generation: int | None
    look: int
    outcome: LookOutcome
    scalar: float | None
    band: CanaryBandView | None
    alarm: AlarmDecision | None
    detectable_loss_upper: float | None
    detectable_loss_upper_questions: float | None
    cost_usd: float
    standing: LookStanding | None = None
    ceiling: CeilingMet | None = None

    @classmethod
    def from_record(cls, reading: CanaryReading, band: CanaryBandView | None) -> Self:
        scored: dict[str, object] = dict.fromkeys(
            (
                "scalar",
                "paired_generation",
                "alarm",
                "detectable_loss_upper",
                "detectable_loss_upper_questions",
            )
        )
        if isinstance(result := reading.result, ScoredReading):
            loss = result.loss
            scored = {
                "scalar": result.scalar,
                "paired_generation": result.paired_generation,
                "alarm": result.alarm,
                "detectable_loss_upper": loss and loss.detectable_loss_upper,
                "detectable_loss_upper_questions": loss and loss.detectable_loss_upper_questions,
            }
        return _sealed(
            cls,
            topic=TopicName(reading.topic),
            reading_id=RecordId(reading.reading_id),
            record_path=LocalPath(reading.record_path),
            commit=_commit_of(reading.corpus_ref),
            look=reading.look,
            outcome=reading.outcome,
            band=band,
            cost_usd=reading.cost_usd,
            **scored,
        )

    def stood(self, standing: LookStanding) -> Self:
        """This look, with where the alarm and the canary stand once its record was committed."""
        return _sealed(type(self), **{**vars(self), "standing": standing})

    def passed(self, ceiling: CeilingMet) -> Self:
        """This look, with the limit it ended at (a look recorded ``ceiling``)."""
        return _sealed(type(self), **{**vars(self), "ceiling": ceiling})

    @property
    def corpus_ref(self) -> str:
        return f"git:{self.commit}"


@dataclass(frozen=True, kw_only=True)
class LookRun:
    """One repeat that made a request: its look's number and how it ended."""

    look: int
    outcome: LookOutcome


@dataclass(frozen=True, kw_only=True, init=False)
class MeasurementRecorded:
    """A measurement after its record was committed: how many repeats were kept, and each run's outcome.

    No spread, mean or scalar is held: a measurement prints none, as the repeat mode does not.
    """

    topic: TopicName
    measurement_id: RecordId
    record_path: LocalPath
    commit: CommitSha
    repeats_asked: int
    repeats: int
    stopped_reason: StopReason | None
    runs: tuple[LookRun, ...]
    cost_usd: float
    earlier: RecordId | None = None
    vault: VaultRef | None = None

    @classmethod
    def from_record(cls, measurement: CanaryMeasurement) -> Self:
        return _sealed(
            cls,
            topic=TopicName(measurement.topic),
            measurement_id=RecordId(measurement.measurement_id),
            record_path=LocalPath(measurement.record_path),
            commit=_commit_of(measurement.corpus_ref),
            repeats_asked=measurement.repeats_asked,
            repeats=measurement.repeats,
            stopped_reason=measurement.stopped_reason,
            runs=tuple(LookRun(look=run.look, outcome=run.outcome) for run in measurement.runs),
            cost_usd=measurement.cost_usd,
            earlier=None,
        )

    def after(self, earlier: RecordId | None) -> Self:
        """This measurement, with the id of the newest measurement of this set and commit before it."""
        return _sealed(type(self), **{**vars(self), "earlier": earlier})

    def on(self, vault: VaultRef | None) -> Self:
        """This measurement, with the vault it ran on, so that the commands it suggests name it."""
        return _sealed(type(self), **{**vars(self), "vault": vault})

    @property
    def corpus_ref(self) -> str:
        return f"git:{self.commit}"

    @property
    def first_look(self) -> int:
        return self.runs[0].look

    @property
    def looks(self) -> int:
        """How many looks the canary set had taken once this run ended."""
        return self.runs[-1].look


LookOutput = LookPreview | LookRecorded | MeasurementPreview | MeasurementRecorded


# --- The JSON objects ------------------------------------------------------------------------


def document(value: LookOutput) -> dict[str, object]:
    """The one ``--json`` object of a value: the keys the contract fixes, in its order."""
    match value:
        case LookPreview():
            return _look_preview(value)
        case LookRecorded():
            return _look_run(value)
        case MeasurementPreview():
            return _measurement_preview(value)
        case MeasurementRecorded():
            return _measurement_run(value)


def _preview_fields(preview: _Preview) -> dict[str, object]:
    return {
        "judge_snapshot": preview.models.judge,
        "worker_snapshot": preview.models.worker,
        "max_usd": preview.max_usd,
        "max_total_tokens": preview.max_total_tokens,
        "estimated_usd": preview.estimated_usd,
        "estimate_basis": preview.estimate_basis,
        "confirm_usd": preview.confirm_usd,
    }


def _vault_key(vault: VaultRef | None) -> dict[str, object]:
    """The vault a preview was made on, as one additive key; none when the caller did not say."""
    if vault is None:
        return {}
    return {"vault": {"name": vault.name, "path": vault.path, "chosen_by": vault.chosen_by}}


def _look_preview(preview: LookPreview) -> dict[str, object]:
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": True,
        "topic": preview.topic,
        "corpus_ref": preview.corpus_ref,
        "paired": preview.paired,
        "questions": preview.questions,
        "looks": preview.looks,
        "band": band_object(preview.band),
        **_preview_fields(preview),
        **_vault_key(preview.vault),
    }


def _measurement_preview(preview: MeasurementPreview) -> dict[str, object]:
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": True,
        "topic": preview.topic,
        "corpus_ref": preview.corpus_ref,
        "questions": preview.questions,
        "repeats_asked": preview.repeats_asked,
        **_preview_fields(preview),
        "looks": preview.looks,
        **_vault_key(preview.vault),
    }


def _look_run(look: LookRecorded) -> dict[str, object]:
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": False,
        "topic": look.topic,
        "reading_id": look.reading_id,
        "record_path": look.record_path,
        "corpus_ref": look.corpus_ref,
        "paired_generation": look.paired_generation,
        "look": look.look,
        "outcome": look.outcome.value,
        "scalar": look.scalar,
        "detectable_loss_upper": look.detectable_loss_upper,
        "detectable_loss_upper_questions": look.detectable_loss_upper_questions,
        "cost_usd": look.cost_usd,
        "alarm": None if look.alarm is None else alarm_wire(look.alarm),
        **({} if look.standing is None else {"canary": look.standing.canary}),
    }


def _measurement_run(done: MeasurementRecorded) -> dict[str, object]:
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "preview": False,
        "topic": done.topic,
        "corpus_ref": done.corpus_ref,
        "repeats_asked": done.repeats_asked,
        "repeats": done.repeats,
        "stopped_reason": None if done.stopped_reason is None else done.stopped_reason.value,
        "cost_usd": done.cost_usd,
        "measurement_id": done.measurement_id,
        "record_path": done.record_path,
        "runs": [{"look": run.look, "outcome": run.outcome.value} for run in done.runs],
        "looks": done.looks,
    }


def band_object(band: CanaryBandView | None) -> dict[str, object]:
    """The band as every report shows it: the state alone when none was put into use."""
    if band is None:
        return {"state": "none"}
    stale = {} if band.stale is None else {"reason": band.stale}
    return {
        "state": "in_use" if band.stale is None else "stale",
        **stale,
        "spread": band.spread,
        "repeats": band.repeats,
        "questions": band.questions,
        "measurements": list(band.measurements),
        "harness_version": band.harness_version,
        "judge_samples": band.judge_samples,
        "canary_manifest_sha": band.canary_manifest_sha,
        "adopted_at": band.adopted_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "multiples": {
            "better": band.multiples.better,
            "worse": band.multiples.worse,
            "alarm": band.multiples.alarm,
        },
    }
